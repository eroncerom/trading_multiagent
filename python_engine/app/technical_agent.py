"""
Agente de Evaluación Técnica Chartista y Puerta Dual (Cuantitativo 2:1 + Técnico Chartista + Fundamental IA).

Integra los 5 pilares clásicos del Análisis Técnico para evitar entradas en tendencia bajista o techos:
1. Estructura real de tendencia por acción del precio (Teoría de Dow: Impulsos/Correcciones HH/HL vs LH/LL vs Lateral)
   combinada con medias móviles (EMA20, SMA50, SMA200) y flujo direccional (ADX/+DI/-DI).
2. Zonas clave de Soporte y Resistencia multi-toque (con detección de polaridad resistencia -> soporte y veto bajo techo).
3. Escudo contra Figuras Bajistas (Hombro-Cabeza-Hombro Bajista, Doble/Triple Techo, Triángulo Descendente).
4. Reconocimiento de Figuras Alcistas de Cambio y Continuación (HCH Invertido, Doble/Triple Suelo, Rango, Bandera, Triángulo Asc.).
5. Confirmación por Velas Japonesas (Martillo, Envolvente Alcista/Bajista, Morning/Evening Star, Estrella Fugaz, etc.) y 1H.
"""
from __future__ import annotations

from typing import Any, Optional

import pandas as pd

from chart_patterns_engine import analyze_chart_patterns

VALID_TECHNICAL_VERDICTS = ("APPROVE", "WATCHLIST", "REJECT")


def evaluate_technical_gate(
    daily_struct: Optional[dict[str, Any]],
    df_daily: Optional[pd.DataFrame],
    df_1h: Optional[pd.DataFrame] = None,
    params: Optional[dict[str, Any]] = None,
    intraday: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Evalúa si el momento técnico y chartista del activo es apto para entrar en largo.
    Devuelve veredicto estructurado: APPROVE | WATCHLIST | REJECT con desglose completo.
    """
    cfg = params or {}
    if daily_struct is None or df_daily is None or df_daily.empty:
        return {
            "status": "UNAVAILABLE",
            "verdict": "REJECT",
            "confidence": 0,
            "headline": "Datos técnicos 1D insuficientes (bloqueo fail-closed).",
            "trend_ok": False,
            "pattern_status": "NONE",
            "best_pattern": None,
            "bearish_pattern": None,
            "dow_trend": None,
            "support_resistance": None,
            "candlesticks_1d": None,
            "candlesticks_1h": None,
            "hourly_confirmation": {"available": False, "confirmed": False, "reason": "Sin datos."},
            "checks": [],
            "reasons": ["Faltan velas diarias (1D) para evaluar estructura técnica."],
        }

    price = float(daily_struct.get("price", 0.0))
    sma_200 = float(daily_struct.get("sma_200", 0.0))
    ema_20 = float(daily_struct.get("ema_20", 0.0))
    sma_50 = float(daily_struct.get("sma_50", 0.0))
    atr_14 = float(daily_struct.get("atr_14", 0.0)) or (price * 0.02)
    plus_di = float(daily_struct.get("plus_di", 0.0))
    minus_di = float(daily_struct.get("minus_di", 0.0))
    rsi_14 = float(daily_struct.get("rsi_14", 50.0))
    falling_knife = bool(daily_struct.get("falling_knife", False))
    daily_trend_ok = bool(daily_struct.get("daily_trend_ok", False))
    stoch_turn_ok = bool(daily_struct.get("stoch_oversold_turn", False))
    in_valid_pullback = bool(
        daily_struct.get("pullback_pb10_ok", False)
        or daily_struct.get("ema20_value_pullback_ok", False)
    )
    intraday_reclaiming = bool(
        intraday
        and float(intraday.get("price") or 0.0) >= float(intraday.get("vwap") or 0.0)
        and float(intraday.get("vwap") or 0.0) > 0
    )

    max_rsi = float(cfg.get("technical_max_rsi14", 72.0))
    require_confirmed_pattern = bool(cfg.get("technical_require_confirmed_pattern", False))
    require_hourly = bool(cfg.get("technical_require_hourly_confirmation", True))

    pattern_analysis = analyze_chart_patterns(
        df_daily,
        df_1h=df_1h,
        params=cfg,
        curr_price=price,
        atr_14=atr_14,
    )
    best_pattern = pattern_analysis.get("best_pattern")
    pattern_status = pattern_analysis.get("pattern_status", "NONE")
    bearish_pattern = pattern_analysis.get("bearish_pattern")
    dow_trend = pattern_analysis.get("dow_trend") or {}
    sr_zones = pattern_analysis.get("support_resistance") or {}
    candles_1d = pattern_analysis.get("candlesticks_1d") or {}
    candles_1h = pattern_analysis.get("candlesticks_1h") or {}
    hourly = pattern_analysis.get("hourly_confirmation") or {"available": False, "confirmed": False}

    dow_dir = str(dow_trend.get("trend_direction", "UNKNOWN"))
    nearest_sup = sr_zones.get("nearest_support")
    nearest_res = sr_zones.get("nearest_resistance")
    at_support = bool(sr_zones.get("at_support_zone", False))
    under_resistance_wall = bool(sr_zones.get("under_immediate_resistance", False))

    candle_bias_1d = str(candles_1d.get("bias", "NEUTRAL"))
    candle_label_1d = candles_1d.get("primary_label")
    has_bull_candle = (candle_bias_1d == "BULLISH") or (str(candles_1h.get("bias", "NEUTRAL")) == "BULLISH")

    # Comprobaciones técnicas obligatorias (visibles en la GUI)
    no_falling_knife = not falling_knife
    not_overbought = rsi_14 <= max_rsi
    dow_structure_safe = (dow_dir != "DOWNTREND") or (pattern_status == "CONFIRMED")
    no_bearish_figure = bearish_pattern is None
    # En un pullback sobre tendencia alcista, una vela 1D previa bajista no bloquea si hoy el precio ya gira sobre VWAP en intradía
    no_bearish_candle_rejection = (
        (candle_bias_1d != "BEARISH")
        or (pattern_status == "CONFIRMED")
        or (daily_trend_ok and dow_dir == "UPTREND" and intraday_reclaiming)
    )
    # En un pullback RSI(2) <= 15 es matemáticamente normal que -DI supere temporalmente a +DI:
    # permitimos -DI > +DI si la estructura Dow NO es bajista y la tendencia diaria / soporte está intacta sin hundimiento extremo
    pullback_di_tolerant = bool(
        dow_dir != "DOWNTREND"
        and (daily_trend_ok or at_support)
        and (in_valid_pullback or at_support or intraday_reclaiming)
        and ((minus_di - plus_di) <= 22.0 or has_bull_candle or intraday_reclaiming)
    )
    di_constructive = (
        (plus_di >= minus_di)
        or (pattern_status == "CONFIRMED")
        or pullback_di_tolerant
    )

    near_sma200_ceiling = (
        sma_200 > 0
        and price < sma_200
        and ((sma_200 - price) / max(0.01, price)) < 0.03
    )
    clear_of_overhead_wall = (not near_sma200_ceiling and not under_resistance_wall) or (pattern_status == "CONFIRMED")

    sup_detail = (
        f"Soporte ${nearest_sup['price']:.2f} ({nearest_sup['touches']} toques)"
        if nearest_sup
        else "Sin soporte cercano"
    )
    res_detail = (
        f"Resistencia ${nearest_res['price']:.2f} ({nearest_res['touches']} toques)"
        if nearest_res
        else "Libre de resistencias inmediatas"
    )

    checks = [
        {
            "label": "Estructura de Tendencia (Impulsos / Correcciones)",
            "passed": dow_structure_safe,
            "detail": f"{dow_trend.get('trend_label', dow_dir)} · {dow_trend.get('summary', '')}",
        },
        {
            "label": "Sin Figuras Bajistas (HCH / Doble Techo / Triángulo Desc.)",
            "passed": no_bearish_figure,
            "detail": bearish_pattern["detail"] if bearish_pattern else "Ninguna figura de techo o cambio bajista activa",
        },
        {
            "label": "Zonas de Soporte y Resistencia (Espacio Libre)",
            "passed": clear_of_overhead_wall,
            "detail": f"{sup_detail} · {res_detail}",
        },
        {
            "label": "Lectura de Velas Japonesas (1D / 1H)",
            "passed": no_bearish_candle_rejection,
            "detail": candle_label_1d or candles_1h.get("primary_label") or "Sin velas bajistas de rechazo",
        },
        {
            "label": "Flujo Direccional (+DI >= -DI o Giro en Soporte)",
            "passed": di_constructive,
            "detail": f"+DI {plus_di:.1f} vs -DI {minus_di:.1f}",
        },
        {
            "label": f"Sin caída libre ni sobrecompra (RSI14 <= {max_rsi:.0f})",
            "passed": bool(no_falling_knife and not_overbought),
            "detail": f"Ret 1D {daily_struct.get('ret_1d_pct', 0.0):+.2f}% · RSI(14)={rsi_14:.1f}",
        },
    ]

    reasons: list[str] = []
    verdict = "REJECT"
    confidence = 40

    # 1. VETOS ESTRICTOS (REJECT): Cuchillo cayendo, Figura Bajista Confirmada, Tendencia Bajista LH/LL o Vela Bajista
    if not no_falling_knife:
        verdict = "REJECT"
        confidence = 92
        reasons.append("Caída diaria severa (falling knife): entrada bloqueada.")
    elif bearish_pattern is not None and bearish_pattern.get("status") == "CONFIRMED":
        verdict = "REJECT"
        confidence = int(bearish_pattern.get("confidence", 88))
        reasons.append(f"Veto chartista por {bearish_pattern['label']}: {bearish_pattern['detail']}")
    elif not dow_structure_safe:
        verdict = "REJECT"
        confidence = 85
        reasons.append(
            f"Tendencia bajista estructural activa ({dow_trend.get('trend_label')}): {dow_trend.get('summary')} "
            "Se exige figura de cambio alcista confirmada (HCHi / Doble Suelo) antes de comprar."
        )
    elif not not_overbought:
        verdict = "REJECT"
        confidence = 80
        reasons.append(f"RSI(14)={rsi_14:.1f} en sobrecompra (> {max_rsi:.0f}): riesgo alto de corrección.")
    elif not no_bearish_candle_rejection:
        verdict = "REJECT"
        confidence = 78
        reasons.append(f"Rechazo en velas japonesas diarias ({candle_label_1d}): entrada vetada.")
    elif bearish_pattern is not None and bearish_pattern.get("status") == "FORMING" and (dow_dir != "UPTREND" or price < ema_20):
        verdict = "WATCHLIST"
        confidence = int(bearish_pattern.get("confidence", 70))
        reasons.append(f"Precaución por techo en formación ({bearish_pattern['label']}): {bearish_pattern['detail']}")
    elif not clear_of_overhead_wall:
        verdict = "WATCHLIST"
        confidence = 65
        if under_resistance_wall and nearest_res:
            reasons.append(
                f"Precio ${price:.2f} pegado bajo resistencia probada en ${nearest_res['price']:.2f} "
                f"({nearest_res['touches']} toques): esperando ruptura confirmada."
            )
        else:
            reasons.append(f"Precio ${price:.2f} frenado justo debajo de la SMA200 (${sma_200:.2f}).")
    elif not di_constructive:
        if pattern_status == "FORMING" and best_pattern is not None:
            verdict = "WATCHLIST"
            confidence = 60
            reasons.append(f"Figura {best_pattern['label']} en formación; flujo todavía vendedor (-DI > +DI).")
        else:
            verdict = "REJECT"
            confidence = 76
            reasons.append(f"Presión vendedora dominante (-DI {minus_di:.1f} > +DI {plus_di:.1f}) sin patrón de giro.")
    else:
        # 2. ESCENARIOS DE APROBACIÓN CHARTISTA (APPROVE vs WATCHLIST)
        candle_bonus = 5 if has_bull_candle else 0
        support_bonus = 4 if (at_support and nearest_sup and nearest_sup.get("touches", 1) >= 2) else 0

        # Escenario A: Figura Chartista Alcista CONFIRMADA (HCHi, Doble/Triple Suelo, Rango, Bandera, Triángulo Asc.)
        if pattern_status == "CONFIRMED" and best_pattern is not None:
            if require_hourly and hourly.get("available") and not hourly.get("confirmed"):
                verdict = "WATCHLIST"
                confidence = int(best_pattern.get("confidence", 70))
                reasons.append(f"{best_pattern['label']} roto en 1D, esperando confirmación horaria (1H).")
            else:
                verdict = "APPROVE"
                confidence = min(98, int(best_pattern.get("confidence", 82)) + candle_bonus + support_bonus)
                extra_candle = f" + {candle_label_1d}" if candle_label_1d and candle_bias_1d == "BULLISH" else ""
                reasons.append(
                    f"{best_pattern['label']} confirmado{extra_candle} (neckline ${best_pattern['neckline']:.2f}, "
                    f"objetivo ${best_pattern['projected_target']:.2f}, RVOL {best_pattern['breakout_rvol']:.2f}x)."
                )

        # Escenario B: Tendencia Alcista Sana (Impulsos y Correcciones HH/HL + Medias Alineadas)
        # Evaluado ANTES de pattern_status == FORMING para que una figura alcista en formación sume contexto sin bloquear un UPTREND
        elif dow_dir == "UPTREND" and daily_trend_ok and not require_confirmed_pattern:
            if price < sma_50 * 0.97:
                verdict = "WATCHLIST"
                confidence = 58
                reasons.append(f"Precio ${price:.2f} bajo soporte SMA50 (${sma_50:.2f}); esperando recuperación.")
            elif require_hourly and hourly.get("available") and not hourly.get("confirmed") and not intraday_reclaiming:
                verdict = "WATCHLIST"
                confidence = 64
                reasons.append("Tendencia alcista 1D confirmada, esperando giro horario (1H) o recuperación de VWAP.")
            else:
                verdict = "APPROVE"
                forming_bonus = 3 if (pattern_status == "FORMING" and best_pattern is not None) else 0
                base_conf = 80 if price >= ema_20 else 77
                confidence = min(96, base_conf + candle_bonus + support_bonus + forming_bonus)
                ctx_tags: list[str] = []
                if at_support and nearest_sup:
                    pol_txt = " (antigua resistencia ahora soporte)" if nearest_sup.get("polarity_flip") else ""
                    ctx_tags.append(f"apoyo en soporte ${nearest_sup['price']:.2f}{pol_txt}")
                if pattern_status == "FORMING" and best_pattern:
                    ctx_tags.append(f"{best_pattern['label']} en desarrollo")
                if candle_label_1d and candle_bias_1d == "BULLISH":
                    ctx_tags.append(candle_label_1d)
                extra_txt = (" · " + " + ".join(ctx_tags)) if ctx_tags else ""
                if price >= ema_20:
                    reasons.append(
                        f"Tendencia alcista HH/HL confirmada (Precio ${price:.2f} >= EMA20 ${ema_20:.2f} · SMA50 ${sma_50:.2f} > SMA200 ${sma_200:.2f}){extra_txt}."
                    )
                else:
                    reasons.append(
                        f"Corrección sana en tendencia alcista sobre soporte/SMA50 (${price:.2f} vs SMA50 ${sma_50:.2f} > SMA200 ${sma_200:.2f}){extra_txt}."
                    )

        # Escenario C: Rango Lateral apoyado en Zona de Soporte Probada o SMA50 + Giro de Velas / Estocástico / Pullback
        elif dow_dir == "SIDEWAYS" and not require_confirmed_pattern:
            strong_sup = bool(at_support and nearest_sup and nearest_sup.get("touches", 0) >= 2)
            if (
                (strong_sup and (has_bull_candle or stoch_turn_ok or in_valid_pullback))
                or (daily_trend_ok and price >= sma_50 * 0.985)
            ):
                if require_hourly and hourly.get("available") and not hourly.get("confirmed") and not intraday_reclaiming:
                    verdict = "WATCHLIST"
                    confidence = 62
                    reasons.append("Rebote en soporte lateral detectado, esperando confirmación horaria (1H).")
                else:
                    verdict = "APPROVE"
                    confidence = min(90, 75 + candle_bonus + support_bonus)
                    sup_px_txt = f"${nearest_sup['price']:.2f} ({nearest_sup['touches']} toques)" if nearest_sup else f"SMA50 ${sma_50:.2f}"
                    reasons.append(
                        f"Giro alcista sobre zona de soporte {sup_px_txt}"
                        + (f" con {candle_label_1d}." if candle_label_1d and candle_bias_1d == "BULLISH" else ".")
                    )
            elif pattern_status == "FORMING" and best_pattern is not None:
                verdict = "WATCHLIST"
                confidence = int(best_pattern.get("confidence", 62))
                reasons.append(best_pattern.get("detail") or f"{best_pattern['label']} en formación esperando ruptura.")
            else:
                verdict = "WATCHLIST"
                confidence = 55
                reasons.append(
                    "Rango lateral en zona media (sin apoyo claro en soporte multi-toque ni ruptura de resistencia)."
                )
        elif pattern_status == "FORMING" and best_pattern is not None:
            verdict = "WATCHLIST"
            confidence = int(best_pattern.get("confidence", 62))
            reasons.append(best_pattern.get("detail") or f"{best_pattern['label']} en formación esperando ruptura.")
        else:
            verdict = "WATCHLIST" if daily_trend_ok else "REJECT"
            confidence = 55
            reasons.append(
                "Esperando figura chartista confirmada con volumen."
                if require_confirmed_pattern
                else "Estructura técnica incompleta sin tendencia clara ni figura de giro confirmada."
            )

    headline = reasons[0] if reasons else f"Dictamen técnico: {verdict}."
    return {
        "status": "DONE",
        "verdict": verdict,
        "confidence": confidence,
        "headline": headline,
        "trend_ok": bool(daily_trend_ok and dow_structure_safe),
        "pattern_status": pattern_status,
        "best_pattern": best_pattern,
        "bearish_pattern": bearish_pattern,
        "dow_trend": dow_trend,
        "support_resistance": sr_zones,
        "candlesticks_1d": candles_1d,
        "candlesticks_1h": candles_1h,
        "hourly_confirmation": hourly,
        "checks": checks,
        "reasons": reasons,
    }


def evaluate_dual_gate(
    ai_advice: Optional[dict[str, Any]],
    technical_eval: Optional[dict[str, Any]],
    params: Optional[dict[str, Any]] = None,
    quant_score: Optional[int] = None,
) -> dict[str, Any]:
    """
    Puerta Dual Inteligente (Técnico Chartista + Catalizadores IA sin falsos bloqueos):
    - Exige SIEMPRE que el Agente Técnico Chartista esté en APPROVE.
    - En la capa IA:
      * APPROVE -> Pasa (APPROVED).
      * CAUTION -> Pasa como APPROVED_WITH_CAUTION siempre que no haya `hard_catalyst_risk`
        y `ai_veto_on_caution` sea False (evita vetos por comentarios macro/valoración genéricos).
      * REJECT o `hard_catalyst_risk=True` -> Bloquea (BLOCKED_FUNDAMENTAL).
      * UNAVAILABLE (timeout/red/429) -> Si `dual_gate_allow_tech_fallback_on_ai_unavailable=True`
        y la convicción cuantitativa/técnica >= `dual_gate_tech_fallback_min_score` (78), autoriza
        por respaldo técnico (APPROVED_TECH_FALLBACK) en lugar de perder la operación.
    """
    cfg = params or {}
    fail_closed = bool(cfg.get("dual_gate_fail_closed", True))
    veto_on_caution = bool(cfg.get("ai_veto_on_caution", False))
    allow_tech_fallback = bool(cfg.get("dual_gate_allow_tech_fallback_on_ai_unavailable", True))
    min_fallback_score = int(cfg.get("dual_gate_tech_fallback_min_score", 78))

    tech_status = (technical_eval or {}).get("status")
    tech_verdict = (technical_eval or {}).get("verdict")
    tech_conf = int((technical_eval or {}).get("confidence") or 0)
    tech_trend_ok = bool((technical_eval or {}).get("trend_ok", True))
    technical_ok = bool(tech_status == "DONE" and tech_verdict == "APPROVE")

    fund_status = (ai_advice or {}).get("status")
    fund_verdict = (ai_advice or {}).get("verdict")
    hard_catalyst = bool((ai_advice or {}).get("hard_catalyst_risk", False))

    caution_pass = False
    tech_fallback_pass = False
    bearish_fallback_blocked = False

    if fund_status == "DONE":
        if fund_verdict == "APPROVE" and not hard_catalyst:
            fundamental_ok = True
        elif fund_verdict == "CAUTION" and not veto_on_caution and not hard_catalyst:
            fundamental_ok = True
            caution_pass = True
        else:
            fundamental_ok = False
    elif fund_status == "UNAVAILABLE":
        eff_score = int(quant_score) if quant_score is not None else tech_conf
        if not fail_closed:
            fundamental_ok = technical_ok
            tech_fallback_pass = technical_ok
        elif allow_tech_fallback and technical_ok and max(eff_score, tech_conf) >= min_fallback_score:
            if tech_trend_ok:
                fundamental_ok = True
                tech_fallback_pass = True
            else:
                fundamental_ok = False
                bearish_fallback_blocked = True
        else:
            fundamental_ok = False
    else:
        # None o PENDING (aún no consultado)
        fundamental_ok = bool(not fail_closed and technical_ok)

    passed = bool(fundamental_ok and technical_ok)

    if passed:
        if tech_fallback_pass:
            gate_status = "APPROVED_TECH_FALLBACK"
            reason = (
                "Aprobado por Respaldo Cuantitativo + Técnico Chartista (APPROVE de alta convicción; "
                "Asesor IA temporalmente no disponible)."
            )
        elif caution_pass:
            gate_status = "APPROVED_WITH_CAUTION"
            reason = (
                "Aprobado: Cuantitativo 2:1 + Técnico Chartista (APPROVE) + IA sin catalizadores tóxicos "
                f"(nota CAUTION: {(ai_advice or {}).get('headline') or 'precaución moderada'})."
            )
        else:
            gate_status = "APPROVED"
            reason = "Círculo cerrado OK: Cuantitativo 2:1 + Agente Técnico Chartista (APPROVE) + Agente Fundamental (APPROVE)."
    elif not fundamental_ok and not technical_ok:
        gate_status = "BLOCKED_BOTH"
        reason = (
            f"Bloqueado por ambos agentes (Fundamental={fund_verdict or fund_status or 'MISSING'}, "
            f"Técnico={tech_verdict or tech_status or 'MISSING'})."
        )
    elif bearish_fallback_blocked:
        gate_status = "AI_UNAVAILABLE_BEARISH_REGIME"
        reason = (
            "Asesor IA no disponible en activo bajo SMA200 (BEARISH_TREND): "
            "respaldo técnico automático desactivado contra tendencia primaria."
        )
    elif not fundamental_ok:
        gate_status = "BLOCKED_FUNDAMENTAL"
        reason = (
            f"Bloqueado por Agente Fundamental ({fund_verdict or fund_status or 'UNAVAILABLE'}): "
            f"{(ai_advice or {}).get('headline') or (ai_advice or {}).get('reason') or 'riesgo de catalizador detectado'}."
        )
    else:
        gate_status = "WATCHLIST_TECHNICAL" if tech_verdict == "WATCHLIST" else "BLOCKED_TECHNICAL"
        reason = (
            f"Bloqueado por Agente Técnico ({tech_verdict or tech_status or 'UNAVAILABLE'}): "
            f"{(technical_eval or {}).get('headline') or 'esperando confirmación técnica'}."
        )

    return {
        "passed": passed,
        "status": gate_status,
        "fail_closed": fail_closed,
        "fundamental_ok": fundamental_ok,
        "fundamental_verdict": fund_verdict or fund_status or "PENDING",
        "hard_catalyst_risk": hard_catalyst,
        "technical_ok": technical_ok,
        "technical_verdict": tech_verdict or tech_status or "UNAVAILABLE",
        "reason": reason,
    }
