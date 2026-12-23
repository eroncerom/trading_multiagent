"""
Agente Revisor / Guardián Activo de Posiciones en Vivo (V52 · Escudo Progresivo 3 Escalones 24/7).

Misiones (100% automático en segundo plano, incluso con el escáner de compras detenido):
1. Escalón 1 (50% del recorrido al TP): Candado Breakeven+ (sube SL a Entrada + comisiones + colchón neto).
2. Escalón 2 (70% del recorrido al TP): Trailing Profit 50% (asegura el 50% de la ganancia máxima alcanzada MFE).
3. Escalón 3 (85% del recorrido al TP · "Casi-TP"): Escudo Anti-Rebote 75% (asegura el 75% del MFE para no devolver la operación).
4. Red de Seguridad Anti-Rebote Brusco: si el activo ya desbloqueó un escalón pero retrocede por debajo del nuevo SL antes de que
   el bróker reemplace la orden, ejecuta cierre inmediato a mercado (PROFIT_LOCK_MARKET_CLOSE) protegiendo la ganancia.
5. Salidas por Sobrecompra RSI(2)_1D y Horizonte Temporal (12 días) operativas durante toda la sesión regular NY (no solo 15 min).
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd

from three_tricks_engine import compute_ema, compute_session_vwap

NY_TZ = ZoneInfo("America/New_York")


def extract_intraday_guardian_signals(
    df_5m: Optional[pd.DataFrame],
    df_15m: Optional[pd.DataFrame],
) -> dict[str, Any]:
    """Calcula métricas intradía frescas para el Guardián (VWAP, EMA9_5m, última vela 5m, RVOL)."""
    d_base = df_5m if (df_5m is not None and not df_5m.empty and len(df_5m) >= 10) else df_15m
    if d_base is None or d_base.empty or len(d_base) < 5:
        return {
            "has_intraday": False,
            "vwap": None,
            "ema9_5m": None,
            "last_close": None,
            "last_open": None,
            "last_low": None,
            "prev_low": None,
            "upper_wick_ratio": 0.0,
            "rvol_intraday": 1.0,
            "below_vwap": False,
            "below_ema9": False,
        }

    close = d_base["Close"]
    open_s = d_base["Open"] if "Open" in d_base.columns else close
    high = d_base["High"]
    low = d_base["Low"]
    vol = d_base["Volume"] if "Volume" in d_base.columns else pd.Series(0.0, index=d_base.index)

    vwap_src = df_15m if (df_15m is not None and not df_15m.empty) else d_base
    vwap = compute_session_vwap(vwap_src)
    ema9 = compute_ema(close, 9)

    c = float(close.iloc[-1])
    o = float(open_s.iloc[-1])
    h = float(high.iloc[-1])
    l = float(low.iloc[-1])
    prev_l = float(low.iloc[-2]) if len(low) >= 2 else l
    c_ema9 = float(ema9.iloc[-1])

    rng = max(0.0001, h - l)
    upper_wick = h - max(o, c)
    upper_wick_ratio = upper_wick / rng

    avg_vol = float(vol.iloc[-21:-1].mean()) if len(vol) >= 6 else float(vol.mean())
    curr_vol = float(vol.iloc[-1])
    rvol = (curr_vol / avg_vol) if avg_vol > 0 else 1.0

    return {
        "has_intraday": True,
        "vwap": round(vwap, 2),
        "ema9_5m": round(c_ema9, 2),
        "last_close": round(c, 2),
        "last_open": round(o, 2),
        "last_low": round(l, 2),
        "prev_low": round(prev_l, 2),
        "upper_wick_ratio": round(upper_wick_ratio, 2),
        "rvol_intraday": round(rvol, 2),
        "below_vwap": bool(vwap > 0 and c < vwap),
        "below_ema9": bool(c < c_ema9),
    }


def evaluate_position_guardian(
    *,
    symbol: str,
    qty: float,
    entry_price: float,
    current_price: float,
    current_sl: Optional[float],
    current_tp: Optional[float],
    peak_price: float,
    initial_risk_per_share: float,
    unrealized_pl: float,
    clv_daily: float,
    intraday_sig: dict[str, Any],
    params: dict[str, Any],
    now_utc: Optional[datetime] = None,
    rsi2_daily: Optional[float] = None,
    days_held: float = 0.0,
    has_live_broker_sl: bool = True,
    fallback_sl: Optional[float] = None,
) -> dict[str, Any]:
    """
    Evalúa una posición abierta bajo el Escudo Progresivo de 3 Escalones (50% / 70% / 85% hacia el TP):
    - action_type: "NONE" | "ADJUST_SL" | "CLOSE_IMMEDIATELY"
    """
    qty_eff = max(1.0, float(qty))
    risk_ps = max(0.01, float(initial_risk_per_share))
    best_price = max(float(current_price), float(peak_price))

    curr_r = round((current_price - entry_price) / risk_ps, 2)
    mfe_ps = max(0.0, best_price - entry_price)
    mfe_r = round(mfe_ps / risk_ps, 2)
    mfe_usd = round(mfe_ps * qty_eff, 2)

    default_rr = float(params.get("take_profit_reward_risk_ratio", 2.0))
    if current_tp is not None and float(current_tp) > entry_price + 0.01:
        tp_distance = float(current_tp) - entry_price
        effective_tp = float(current_tp)
    else:
        tp_distance = max(0.01, risk_ps * default_rr)
        effective_tp = round(entry_price + tp_distance, 2)

    tp_progress = mfe_ps / max(0.01, tp_distance)
    tp_progress_pct = round(tp_progress * 100.0, 1)

    commission_per_order = float(params.get("commission_per_order", 1.0))
    round_trip_comm = commission_per_order * 2.0
    be_cushion_usd = float(params.get("breakeven_net_cushion_usd", 3.0))

    stage1_tp_pct = float(params.get("tp_progress_stage1_be_pct", 0.50))
    stage2_tp_pct = float(params.get("tp_progress_stage2_trail_pct", 0.70))
    stage3_tp_pct = float(params.get("tp_progress_stage3_lock_pct", 0.85))
    stage2_lock_pct = float(params.get("trailing_stage2_lock_mfe_pct", 0.50))
    stage3_lock_pct = float(params.get("trailing_stage3_lock_mfe_pct", 0.75))

    # Respaldo por múltiplo R para objetivos muy amplios (> 2.2R)
    be_trigger_r = float(params.get("breakeven_trigger_r", 1.00))
    stage2_trigger_r = float(params.get("trailing_stage2_trigger_r", 1.40))
    stage3_trigger_r = float(params.get("trailing_stage3_trigger_r", 1.70))

    rsi2_exit_thresh = float(params.get("rsi2_exit_overbought", 75.0))
    swing_min_net_usd = float(params.get("swing_rsi2_min_net_profit_usd", 4.0))
    swing_rsi2_min_r = float(params.get("swing_rsi2_min_r", 0.80))
    max_hold_days = float(params.get("max_hold_days", 12))
    eod_window_mins = int(params.get("eod_close_window_minutes", 30))

    # Precio de Breakeven real (cero pérdida tras comisiones) y Breakeven+ (con colchón neto)
    true_be_sl = round(entry_price + (round_trip_comm / qty_eff), 2)
    raw_be_plus_sl = round(entry_price + ((round_trip_comm + be_cushion_usd) / qty_eff), 2)
    if mfe_ps > 0 and raw_be_plus_sl > entry_price + (0.65 * mfe_ps):
        be_plus_sl = round(max(true_be_sl, min(raw_be_plus_sl, entry_price + (0.55 * mfe_ps))), 2)
    else:
        be_plus_sl = raw_be_plus_sl

    # -----------------------------------------------------------------
    # 1. HORARIO REGULAR NY (09:35 - 16:00 ET): SALIDA POR TIEMPO 12D Y SOBRECOMPRA RSI(2)
    # -----------------------------------------------------------------
    dt_utc = now_utc or datetime.now(timezone.utc)
    dt_ny = dt_utc.astimezone(NY_TZ)
    mins_ny = dt_ny.hour * 60 + dt_ny.minute
    open_mins = 9 * 60 + 35
    close_mins = 16 * 60
    is_weekday = dt_ny.weekday() < 5
    in_regular_session = is_weekday and (open_mins <= mins_ny < close_mins)
    in_eod_window = is_weekday and ((close_mins - max(15, eod_window_mins)) <= mins_ny < close_mins)

    net_unrealized = unrealized_pl - round_trip_comm

    if in_regular_session:
        # A) Salida Swing por sobrecompra RSI(2): en ventana EOD (>= 75) o en plena sesión si RSI(2) >= 85 y pierde momentum intradía
        rsi2_eod_hit = in_eod_window and (rsi2_daily is not None and rsi2_daily >= rsi2_exit_thresh)
        rsi2_intraday_exhaustion = (
            rsi2_daily is not None
            and rsi2_daily >= 85.0
            and bool(intraday_sig.get("below_vwap") or intraday_sig.get("below_ema9"))
        )
        if (
            (rsi2_eod_hit or rsi2_intraday_exhaustion)
            and net_unrealized > swing_min_net_usd
            and curr_r >= swing_rsi2_min_r
        ):
            return {
                "action_type": "CLOSE_IMMEDIATELY",
                "action_required": True,
                "regime_code": "RSI2_OVERBOUGHT_EXIT",
                "urgency": "HIGH",
                "recommended_sl": current_sl,
                "recommended_tp": current_tp,
                "headline": f"Salida Swing RSI(2)={rsi2_daily:.1f} en {symbol} (Neto est. ${net_unrealized:+.2f})",
                "why_proposed": (
                    f"{symbol} alcanzó sobrecompra diaria RSI(2)={rsi2_daily:.1f} con beneficio neto estimado "
                    f"de ${net_unrealized:+.2f} ({curr_r:+.2f}R >= {swing_rsi2_min_r:.2f}R). Se embolsa el rebote antes de corrección."
                ),
                "action_summary": f"Cerrar {symbol} a mercado cancelando OCO para asegurar ganancia Swing.",
                "quantitative_evidence": [
                    f"Hora NY: {dt_ny.strftime('%H:%M')} ET · RSI(2)_1D: {rsi2_daily:.1f}",
                    f"PnL bruto: ${unrealized_pl:+.2f} · PnL neto est.: ${net_unrealized:+.2f} ({curr_r:+.2f}R >= {swing_rsi2_min_r:.2f}R)",
                ],
            }

        # B) Salida por horizonte temporal máximo (12 días) durante toda la sesión regular NY (no solo 15 min finales)
        if days_held >= max_hold_days:
            return {
                "action_type": "CLOSE_IMMEDIATELY",
                "action_required": True,
                "regime_code": "TIME_EXIT_12D",
                "urgency": "MEDIUM",
                "recommended_sl": current_sl,
                "recommended_tp": current_tp,
                "headline": f"Salida por Tiempo ({days_held:.0f}d) en {symbol} ({curr_r:+.2f}R / ${unrealized_pl:+.2f})",
                "why_proposed": (
                    f"{symbol} lleva {days_held:.0f} días abierto (>= {max_hold_days:.0f}d) sin resolver hacia TP. "
                    f"Se cierra en sesión regular cancelando patas OCO para rotar capital."
                ),
                "action_summary": f"Cerrar {symbol} por cumplimiento de horizonte temporal ({max_hold_days:.0f} días).",
                "quantitative_evidence": [
                    f"Días en cartera: {days_held:.0f}d (límite {max_hold_days:.0f}d)",
                    f"Avance máx. a TP: {tp_progress_pct:.1f}% · PnL actual: ${unrealized_pl:+.2f}",
                ],
            }

    # -----------------------------------------------------------------
    # 2. ESCUDO PROGRESIVO DE 3 ESCALONES (50% BE+ / 70% TRAIL 50% / 85% CASI-TP 75%)
    # -----------------------------------------------------------------
    protection_enabled = bool(params.get("enable_breakeven_protection", True))
    best_r = max(curr_r, mfe_r)

    stage3_hit = protection_enabled and ((tp_progress >= stage3_tp_pct) or (best_r >= stage3_trigger_r))
    stage2_hit = protection_enabled and ((tp_progress >= stage2_tp_pct) or (best_r >= stage2_trigger_r))
    stage1_hit = protection_enabled and ((tp_progress >= stage1_tp_pct) or (best_r >= be_trigger_r))
    rsi2_lock_hit = (
        protection_enabled
        and rsi2_daily is not None
        and rsi2_daily >= rsi2_exit_thresh
        and net_unrealized > swing_min_net_usd
    )

    target_sl: Optional[float] = None
    regime_code = "HOLD_STEADY"
    headline = f"Posición {symbol} en vigilancia ({tp_progress_pct:.0f}% hacia TP · {curr_r:+.2f}R / ${unrealized_pl:+.2f})"
    why_proposed = (
        f"{symbol} evoluciona dentro de márgenes (Avance máx. {tp_progress_pct:.1f}% hacia TP ${effective_tp:.2f}; "
        f"Escalones activos al 50%, 70% y 85%)."
    )
    evidence: list[str] = [
        f"Actual: ${current_price:.2f} ({curr_r:+.2f}R) | Pico MFE: ${best_price:.2f} ({tp_progress_pct:.1f}% de TP / +${mfe_usd:.2f})",
        f"Escalones SL -> 50% BE+: ${be_plus_sl:.2f} | 70% Trail: ${round(entry_price + 0.50 * mfe_ps, 2):.2f} | 85% Casi-TP: ${round(entry_price + 0.75 * mfe_ps, 2):.2f}"
        + (f" | RSI(2)_1D: {rsi2_daily:.1f}" if rsi2_daily is not None else ""),
    ]

    if stage3_hit:
        target_sl = round(max(be_plus_sl, entry_price + (stage3_lock_pct * mfe_ps)), 2)
        regime_code = "NEAR_TP_PROFIT_LOCK_75"
        headline = f"Escudo Casi-TP ({tp_progress_pct:.0f}% del objetivo) en {symbol}: SL blindado en ${target_sl:.2f}"
        why_proposed = (
            f"{symbol} alcanzó el {tp_progress_pct:.1f}% del recorrido hacia el Take Profit (Pico ${best_price:.2f}, +${mfe_usd:.2f}). "
            f"Se ciñe el Stop Loss a ${target_sl:.2f} asegurando el {stage3_lock_pct*100:.0f}% de la ganancia para impedir comerse un rebote."
        )
    elif stage2_hit:
        target_sl = round(max(be_plus_sl, entry_price + (stage2_lock_pct * mfe_ps)), 2)
        regime_code = "TRAILING_PROFIT_LOCK_50"
        headline = f"Trailing 50% Activo ({tp_progress_pct:.0f}% del TP) en {symbol}: SL en ${target_sl:.2f}"
        why_proposed = (
            f"{symbol} superó el {stage2_tp_pct*100:.0f}% del camino al Take Profit (Pico ${best_price:.2f}, +${mfe_usd:.2f}). "
            f"El Stop Loss sube a ${target_sl:.2f} asegurando el {stage2_lock_pct*100:.0f}% del beneficio máximo alcanzado."
        )
    elif stage1_hit:
        target_sl = be_plus_sl
        if rsi2_lock_hit:
            live_gain_ps = max(0.0, current_price - entry_price)
            breathing_buf = max(0.05, round(0.30 * live_gain_ps, 2))
            desired_rsi_sl = round(entry_price + (stage2_lock_pct * live_gain_ps), 2)
            safe_rsi_sl = round(min(desired_rsi_sl, current_price - breathing_buf), 2)
            if safe_rsi_sl > target_sl and safe_rsi_sl <= round(current_price - 0.04, 2):
                target_sl = safe_rsi_sl
        regime_code = "BREAKEVEN_LOCK"
        headline = f"Candado Breakeven+ Activo ({tp_progress_pct:.0f}% del TP) en {symbol}: SL en ${target_sl:.2f}"
        why_proposed = (
            f"{symbol} superó el {stage1_tp_pct*100:.0f}% del recorrido hacia el Take Profit (Pico ${best_price:.2f}, +${mfe_usd:.2f}). "
            f"El Stop Loss sube a ${target_sl:.2f} (Entrada + comisiones + colchón neto): imposible pasar a pérdidas."
        )
    elif rsi2_lock_hit:
        live_gain_ps = max(0.0, current_price - entry_price)
        breathing_buf = max(0.05, round(0.30 * live_gain_ps, 2))
        desired_rsi_sl = max(be_plus_sl, round(entry_price + (stage2_lock_pct * live_gain_ps), 2))
        capped_rsi_sl = round(max(true_be_sl, min(desired_rsi_sl, current_price - breathing_buf)), 2)
        if capped_rsi_sl <= round(current_price - 0.04, 2):
            target_sl = capped_rsi_sl
        elif true_be_sl <= round(current_price - 0.04, 2):
            target_sl = true_be_sl
        else:
            target_sl = None
        if target_sl is not None:
            regime_code = "RSI2_PROFIT_SHIELD"
            headline = (
                f"Escudo RSI(2)={rsi2_daily:.1f} Activo ({curr_r:+.2f}R < {swing_rsi2_min_r:.2f}R) "
                f"en {symbol}: SL protegido en ${target_sl:.2f}"
            )
            why_proposed = (
                f"{symbol} entró en sobrecompra RSI(2)={rsi2_daily:.1f} con ganancia temprana ({curr_r:+.2f}R, "
                f"neto est. ${net_unrealized:+.2f}), por debajo del mínimo de salida directa ({swing_rsi2_min_r:.2f}R). "
                f"En lugar de cerrar a mercado, se sube el Stop Loss a ${target_sl:.2f} para eliminar riesgo y dejar correr hacia el TP."
            )

    if not has_live_broker_sl and target_sl is None:
        base_rearm_sl = (
            round(float(fallback_sl), 2)
            if (fallback_sl is not None and 0 < float(fallback_sl) < entry_price)
            else round(max(0.01, entry_price - risk_ps), 2)
        )
        if current_price <= base_rearm_sl + 0.01 and in_regular_session:
            return {
                "action_type": "CLOSE_IMMEDIATELY",
                "action_required": True,
                "regime_code": "ORPHAN_SL_BREACH_CLOSE",
                "urgency": "HIGH",
                "recommended_sl": None,
                "recommended_tp": current_tp or effective_tp,
                "headline": f"Cierre de Emergencia en {symbol}: posición sin Stop Loss en Alpaca bajo nivel ${base_rearm_sl:.2f}",
                "why_proposed": (
                    f"{symbol} carece de orden Stop Loss viva en Alpaca y el precio actual (${current_price:.2f}) "
                    f"ya perforó el nivel de protección (${base_rearm_sl:.2f}). Se cierra a mercado de inmediato."
                ),
                "action_summary": f"Cerrar {symbol} a mercado por posición huérfana bajo Stop Loss.",
                "quantitative_evidence": evidence,
            }
        safe_rearm_sl = round(min(base_rearm_sl, current_price - 0.04), 2) if current_price > 0.10 else base_rearm_sl
        return {
            "action_type": "ADJUST_SL",
            "action_required": True,
            "regime_code": "ORPHAN_POSITION_REARM_OCO",
            "urgency": "HIGH",
            "recommended_sl": safe_rearm_sl,
            "recommended_tp": current_tp or effective_tp,
            "headline": f"Rearmado OCO Urgente en {symbol}: posición sin Stop Loss activo en Alpaca (SL ${safe_rearm_sl:.2f})",
            "why_proposed": (
                f"{symbol} está abierta en Alpaca sin ninguna orden Stop Loss viva en el servidor del bróker. "
                f"Se rearma de inmediato el par OCO con SL ${safe_rearm_sl:.2f} y TP ${(current_tp or effective_tp):.2f}."
            ),
            "action_summary": f"Rearmar Stop Loss/TP OCO en Alpaca para {symbol} (SL ${safe_rearm_sl:.2f}).",
            "quantitative_evidence": evidence,
        }

    if target_sl is not None:
        final_sl = round(max(current_sl or 0.0, target_sl), 2)
        sl_needs_upgrade = (not has_live_broker_sl) or (current_sl is None) or ((final_sl - current_sl) >= 0.05)

        if sl_needs_upgrade:
            # Red de seguridad anti-rebote: si el precio ya cayó por debajo del nuevo SL antes de actualizarse en Alpaca
            if current_price <= final_sl + 0.02:
                if in_regular_session and (stage1_hit or stage2_hit or stage3_hit) and (current_price >= true_be_sl or stage2_hit or stage3_hit):
                    return {
                        "action_type": "CLOSE_IMMEDIATELY",
                        "action_required": True,
                        "regime_code": "PROFIT_LOCK_MARKET_CLOSE",
                        "urgency": "HIGH",
                        "recommended_sl": current_sl,
                        "recommended_tp": current_tp,
                        "headline": f"Cierre Anti-Rebote en {symbol}: retroceso tras alcanzar {tp_progress_pct:.0f}% del TP",
                        "why_proposed": (
                            f"{symbol} había alcanzado ${best_price:.2f} ({tp_progress_pct:.1f}% del TP, candado ${final_sl:.2f}) "
                            f"y retrocedió rápidamente a ${current_price:.2f}. Se cierra al instante para blindar el capital."
                        ),
                        "action_summary": f"Cerrar {symbol} de inmediato para evitar que el rebote devuelva la operación a pérdidas.",
                        "quantitative_evidence": evidence,
                    }
                # Si aún está por encima de Breakeven real pero muy pegado al precio actual, ajustar justo debajo del precio vivo
                if current_price > true_be_sl + 0.05:
                    adjusted_below_live = round(current_price - 0.04, 2)
                    if current_sl is None or (adjusted_below_live - current_sl) >= 0.05:
                        return {
                            "action_type": "ADJUST_SL",
                            "action_required": True,
                            "regime_code": regime_code,
                            "urgency": "HIGH",
                            "recommended_sl": adjusted_below_live,
                            "recommended_tp": current_tp,
                            "headline": headline,
                            "why_proposed": why_proposed,
                            "action_summary": f"Subir Stop Loss en Alpaca a ${adjusted_below_live:.2f} bajo cotización actual.",
                            "quantitative_evidence": evidence,
                        }
            else:
                return {
                    "action_type": "ADJUST_SL",
                    "action_required": True,
                    "regime_code": regime_code,
                    "urgency": "HIGH" if (stage2_hit or stage3_hit) else "MEDIUM",
                    "recommended_sl": final_sl,
                    "recommended_tp": current_tp,
                    "headline": headline,
                    "why_proposed": why_proposed,
                    "action_summary": f"Subir Stop Loss en Alpaca a ${final_sl:.2f} ({regime_code}).",
                    "quantitative_evidence": evidence,
                }

    return {
        "action_type": "NONE",
        "action_required": False,
        "regime_code": regime_code,
        "urgency": "LOW",
        "recommended_sl": current_sl,
        "recommended_tp": current_tp,
        "headline": headline,
        "why_proposed": why_proposed,
        "action_summary": "Mantener niveles OCO actuales sin cambios.",
        "quantitative_evidence": evidence,
    }


class PositionAdjustmentGuardrailError(ValueError):
    """Excepción lanzada cuando un ajuste manual o automático rompería el guardarraíl 2:1 con riesgo abierto."""


def cancel_all_open_orders_for_symbol_sync(client: Any, symbol: str, only_sells: bool = False) -> list[str]:
    """
    Cancela todas las órdenes abiertas (y patas hijas retenidas) de un símbolo en Alpaca y espera
    confirmación de liberación de acciones para evitar el error 403 'insufficient qty available'.
    """
    from alpaca.trading.enums import QueryOrderStatus
    from alpaca.trading.requests import GetOrdersRequest

    cancelled_ids: list[str] = []
    seen_ids: set[str] = set()

    for nested_flag in (True, False):
        try:
            open_ords = client.get_orders(
                filter=GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], limit=50, nested=nested_flag)
            )
        except Exception:
            open_ords = []

        for o in open_ords or []:
            side_str = str(getattr(o.side, "value", o.side)).lower()
            if only_sells and "sell" not in side_str:
                continue
            oid = str(o.id)
            if oid not in seen_ids:
                seen_ids.add(oid)
                try:
                    client.cancel_order_by_id(o.id)
                    cancelled_ids.append(oid)
                except Exception:
                    pass
            for leg in (getattr(o, "legs", None) or []):
                leg_id = str(leg.id)
                leg_status = str(getattr(leg.status, "value", leg.status)).lower()
                if leg_id not in seen_ids and leg_status in ("new", "held", "open", "accepted", "pending_new", "partially_filled"):
                    seen_ids.add(leg_id)
                    try:
                        client.cancel_order_by_id(leg.id)
                        cancelled_ids.append(leg_id)
                    except Exception:
                        pass

    if cancelled_ids:
        for _ in range(20):
            time.sleep(0.10)
            try:
                rem = client.get_orders(
                    filter=GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], limit=20, nested=False)
                )
                if only_sells:
                    rem = [r for r in rem if "sell" in str(getattr(r.side, "value", r.side)).lower()]
                if not rem:
                    break
            except Exception:
                break

    return cancelled_ids


def execute_alpaca_close_position_sync(client: Any, symbol: str) -> dict[str, Any]:
    """Cancela órdenes OCO/Bracket abiertas para liberar las acciones y cierra el 100% de la posición a mercado."""
    from alpaca.trading.requests import ClosePositionRequest

    cancelled_ids = cancel_all_open_orders_for_symbol_sync(client, symbol, only_sells=False)
    try:
        closed = client.close_position(
            symbol, close_options=ClosePositionRequest(percentage="100")
        )
    except Exception:
        time.sleep(0.35)
        closed = client.close_position(
            symbol, close_options=ClosePositionRequest(percentage="100")
        )
    return {
        "status": "LIVE_POSITION_CLOSING",
        "symbol": symbol,
        "cancelled_oco_orders": cancelled_ids,
        "closing_order_id": str(closed.id),
    }


def execute_alpaca_adjust_levels_sync(
    client: Any,
    symbol: str,
    take_profit_price: Optional[float] = None,
    stop_loss_price: Optional[float] = None,
    scale_out_plan: Optional[dict[str, Any]] = None,
    allow_rr_override: bool = False,
    on_levels_synced: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Ajusta de forma atómica el Take Profit y/o Stop Loss de una posición viva en Alpaca:
    - Guardarraíl 2:1: impide recortar el TP dejando la posición ~1:1 mientras el SL siga bajo el precio de entrada.
    - Re-armado OCO automático: si Alpaca rechaza replace_order_by_id sobre una pata Stop 'held', cancela las patas
      de venta abiertas y envía un nuevo par OCO (o Stop directo / cierre de emergencia si el precio cruzó el SL).
    """
    from alpaca.trading.enums import OrderClass, OrderSide, QueryOrderStatus, TimeInForce
    from alpaca.trading.requests import (
        ClosePositionRequest,
        GetOrdersRequest,
        LimitOrderRequest,
        ReplaceOrderRequest,
        StopLossRequest,
        StopOrderRequest,
        TakeProfitRequest,
    )

    pos = client.get_open_position(symbol)
    entry_px = float(pos.avg_entry_price)

    plan = scale_out_plan
    if plan and plan.get("enabled") and int(plan.get("defensive_qty", 0)) >= 1 and int(plan.get("runner_qty", 0)) >= 1:
        cancelled_ids = cancel_all_open_orders_for_symbol_sync(client, symbol, only_sells=True)

        qty_def = int(plan["defensive_qty"])
        qty_run = int(plan["runner_qty"])
        tp_def = round(float(plan["defensive_tp_price"]), 2)
        tp_run = round(float(plan["runner_tp_price"]), 2)
        sl_px = round(float(plan.get("stop_loss_price") or stop_loss_price), 2)

        oco_def = LimitOrderRequest(
            symbol=symbol,
            qty=qty_def,
            side=OrderSide.SELL,
            time_in_force=TimeInForce.GTC,
            limit_price=tp_def,
            order_class=OrderClass.OCO,
            take_profit=TakeProfitRequest(limit_price=tp_def),
            stop_loss=StopLossRequest(stop_price=sl_px),
        )
        res_def = client.submit_order(order_data=oco_def)

        oco_run = LimitOrderRequest(
            symbol=symbol,
            qty=qty_run,
            side=OrderSide.SELL,
            time_in_force=TimeInForce.GTC,
            limit_price=tp_run,
            order_class=OrderClass.OCO,
            take_profit=TakeProfitRequest(limit_price=tp_run),
            stop_loss=StopLossRequest(stop_price=sl_px),
        )
        res_run = client.submit_order(order_data=oco_run)
        if on_levels_synced:
            on_levels_synced(symbol, sl_px, tp_run)

        return {
            "symbol": symbol,
            "status": "SCALE_OUT_40_60_APPLIED",
            "cancelled_previous_ids": cancelled_ids,
            "adjusted": {
                "tranche_40pct_defensive": {
                    "order_id": str(res_def.id),
                    "qty": qty_def,
                    "take_profit_price": tp_def,
                    "stop_loss_price": sl_px,
                },
                "tranche_60pct_realistic": {
                    "order_id": str(res_run.id),
                    "qty": qty_run,
                    "take_profit_price": tp_run,
                    "stop_loss_price": sl_px,
                },
            },
        }

    open_nested = client.get_orders(
        filter=GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], limit=50, nested=True)
    )
    all_nested = client.get_orders(
        filter=GetOrdersRequest(status=QueryOrderStatus.ALL, symbols=[symbol], limit=50, nested=True)
    )
    candidate_sell_orders: list[Any] = []
    seen_cand_ids: set[str] = set()

    for src_list in (open_nested, all_nested):
        for o in src_list or []:
            o_side = str(getattr(o.side, "value", o.side)).lower()
            o_status = str(getattr(o.status, "value", o.status)).lower()
            oid = str(o.id)
            if "sell" in o_side and o_status in ("new", "open", "held", "accepted", "pending_new", "partially_filled"):
                if oid not in seen_cand_ids:
                    seen_cand_ids.add(oid)
                    candidate_sell_orders.append(o)
            for leg in (getattr(o, "legs", None) or []):
                l_side = str(getattr(leg.side, "value", leg.side)).lower()
                l_status = str(getattr(leg.status, "value", leg.status)).lower()
                lid = str(leg.id)
                if "sell" in l_side and l_status in ("new", "open", "held", "accepted", "pending_new", "partially_filled"):
                    if lid not in seen_cand_ids:
                        seen_cand_ids.add(lid)
                        candidate_sell_orders.append(leg)

    tp_order = None
    sl_order = None
    for so in candidate_sell_orders:
        t_val = str(getattr(so.type, "value", so.type)).lower()
        if "limit" in t_val and "stop" not in t_val and tp_order is None:
            tp_order = so
        elif "stop" in t_val and sl_order is None:
            sl_order = so

    curr_tp = float(tp_order.limit_price) if (tp_order is not None and tp_order.limit_price is not None) else None
    curr_sl = float(sl_order.stop_price) if (sl_order is not None and sl_order.stop_price is not None) else None

    target_tp = round(float(take_profit_price), 2) if take_profit_price is not None else curr_tp
    target_sl = round(float(stop_loss_price), 2) if stop_loss_price is not None else curr_sl

    if not allow_rr_override and curr_sl is not None and target_sl is not None and target_sl < curr_sl - 0.01:
        target_sl = round(curr_sl, 2)

    if not allow_rr_override and take_profit_price is not None and target_tp is not None and target_sl is not None:
        if target_sl < entry_px - 0.01:
            live_risk = entry_px - target_sl
            live_reward = target_tp - entry_px
            live_rr = live_reward / max(0.01, live_risk)
            if live_rr < 1.75:
                raise PositionAdjustmentGuardrailError(
                    f"Guardarraíl 2:1: recortar TP a ${target_tp:.2f} con SL en ${target_sl:.2f} "
                    f"(Entrada ${entry_px:.2f}) degradaría el ratio a {live_rr:.2f}:1 (< 1.75:1)."
                )

    results: dict[str, Any] = {}
    tp_updated_ok = take_profit_price is None
    sl_updated_ok = stop_loss_price is None

    if take_profit_price is not None and tp_order is not None and target_tp is not None:
        if curr_tp is not None and abs(curr_tp - target_tp) < 0.01:
            results["take_profit"] = {
                "old_id": str(tp_order.id),
                "new_id": str(tp_order.id),
                "new_limit": target_tp,
                "note": "UNCHANGED_ALREADY_AT_PRICE",
            }
            tp_updated_ok = True
        else:
            try:
                res_tp = client.replace_order_by_id(tp_order.id, ReplaceOrderRequest(limit_price=target_tp))
                results["take_profit"] = {
                    "old_id": str(tp_order.id),
                    "new_id": str(res_tp.id),
                    "new_limit": target_tp,
                }
                tp_updated_ok = True
            except Exception:
                tp_updated_ok = False

    if stop_loss_price is not None and sl_order is not None and target_sl is not None:
        if curr_sl is not None and abs(curr_sl - target_sl) < 0.01:
            results["stop_loss"] = {
                "old_id": str(sl_order.id),
                "new_id": str(sl_order.id),
                "new_stop": target_sl,
                "note": "UNCHANGED_ALREADY_AT_PRICE",
            }
            sl_updated_ok = True
        else:
            try:
                res_sl = client.replace_order_by_id(sl_order.id, ReplaceOrderRequest(stop_price=target_sl))
                results["stop_loss"] = {
                    "old_id": str(sl_order.id),
                    "new_id": str(res_sl.id),
                    "new_stop": target_sl,
                }
                sl_updated_ok = True
            except Exception:
                sl_updated_ok = False

    if not sl_updated_ok or not tp_updated_ok:
        cancelled_ids = cancel_all_open_orders_for_symbol_sync(client, symbol, only_sells=True)
        pos_fresh = client.get_open_position(symbol)
        live_px = float(pos_fresh.current_price)
        eff_qty = int(float(pos_fresh.qty))

        if target_sl is not None and live_px <= target_sl + 0.01:
            closed = client.close_position(
                symbol, close_options=ClosePositionRequest(percentage="100")
            )
            return {
                "symbol": symbol,
                "status": "EMERGENCY_MARKET_CLOSE_ON_SL_BREACH",
                "cancelled_previous_ids": cancelled_ids,
                "closing_order_id": str(closed.id),
                "live_price": live_px,
                "breached_stop_loss": target_sl,
            }

        safe_sl = round(min(target_sl, live_px - 0.02), 2) if target_sl is not None else None
        safe_tp = round(max(target_tp, live_px + 0.02), 2) if target_tp is not None else None

        if safe_sl is not None and safe_tp is not None:
            try:
                new_oco = LimitOrderRequest(
                    symbol=symbol,
                    qty=eff_qty,
                    side=OrderSide.SELL,
                    time_in_force=TimeInForce.GTC,
                    limit_price=safe_tp,
                    order_class=OrderClass.OCO,
                    take_profit=TakeProfitRequest(limit_price=safe_tp),
                    stop_loss=StopLossRequest(stop_price=safe_sl),
                )
                res_oco = client.submit_order(order_data=new_oco)
                results["rearmed_oco"] = {
                    "cancelled_previous_ids": cancelled_ids,
                    "new_oco_order_id": str(res_oco.id),
                    "new_limit_tp": safe_tp,
                    "new_stop_sl": safe_sl,
                }
                results["take_profit"] = {"new_id": str(res_oco.id), "new_limit": safe_tp, "mode": "OCO_REARMED"}
                results["stop_loss"] = {"new_id": str(res_oco.id), "new_stop": safe_sl, "mode": "OCO_REARMED"}
                target_sl, target_tp = safe_sl, safe_tp
            except Exception:
                res_stop = client.submit_order(
                    order_data=StopOrderRequest(
                        symbol=symbol,
                        qty=eff_qty,
                        side=OrderSide.SELL,
                        time_in_force=TimeInForce.GTC,
                        stop_price=safe_sl,
                    )
                )
                results["stop_loss"] = {
                    "new_id": str(res_stop.id),
                    "new_stop": safe_sl,
                    "mode": "STANDALONE_STOP_FALLBACK",
                }
                target_sl = safe_sl
        elif safe_sl is not None:
            res_stop = client.submit_order(
                order_data=StopOrderRequest(
                    symbol=symbol,
                    qty=eff_qty,
                    side=OrderSide.SELL,
                    time_in_force=TimeInForce.GTC,
                    stop_price=safe_sl,
                )
            )
            results["stop_loss"] = {"new_id": str(res_stop.id), "new_stop": safe_sl, "mode": "STANDALONE_STOP"}
            target_sl = safe_sl

    if on_levels_synced:
        on_levels_synced(symbol, target_sl, target_tp)
    return {"symbol": symbol, "status": "LEVELS_ADJUSTED", "adjusted": results}
