"""
Tests unitarios para el Motor de Figuras Chartistas (chart_patterns_engine.py)
y el Agente Técnico Defensivo + Puerta Dual fail-closed (technical_agent.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from chart_patterns_engine import (
    analyze_chart_patterns,
    analyze_dow_trend_structure,
    confirm_hourly_entry,
    detect_bull_flag_or_ascending_triangle,
    detect_candlestick_patterns,
    detect_consolidation_breakout,
    detect_double_or_triple_bottom,
    detect_double_or_triple_top,
    detect_head_and_shoulders_top,
    detect_inverse_head_and_shoulders,
    detect_support_resistance_zones,
)
from technical_agent import evaluate_dual_gate, evaluate_technical_gate


def _make_ohlcv(closes: list[float], volumes: list[float] | None = None, freq: str = "1D") -> pd.DataFrame:
    n = len(closes)
    idx = pd.date_range("2026-01-01", periods=n, freq=freq)
    c = np.array(closes, dtype=float)
    o = np.roll(c, 1)
    o[0] = c[0]
    h = np.maximum(o, c) * 1.005
    l = np.minimum(o, c) * 0.995
    v = np.array(volumes if volumes is not None else [1_000_000.0] * n, dtype=float)
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v}, index=idx)


def _interpolate_waypoints(waypoints: list[tuple[int, float]]) -> list[float]:
    total_len = waypoints[-1][0] + 1
    out = np.zeros(total_len, dtype=float)
    for (i0, p0), (i1, p1) in zip(waypoints[:-1], waypoints[1:]):
        seg = np.linspace(p0, p1, i1 - i0 + 1)
        out[i0 : i1 + 1] = seg
    return out.tolist()


def test_inverse_head_and_shoulders_confirmed():
    # Bajada previa -> Hombro Izq (95) -> Pico1 (105) -> Cabeza (86) -> Pico2 (106) -> Hombro Der (96) -> Ruptura (108.5)
    closes = _interpolate_waypoints([
        (0, 118.0),
        (10, 108.0),
        (18, 95.0),   # Left shoulder
        (26, 105.0),  # Neckline P1
        (36, 86.0),   # Head (>9% debajo de hombros)
        (46, 106.0),  # Neckline P2
        (54, 96.0),   # Right shoulder (~1.05% diff vs LS)
        (60, 105.5),
        (61, 109.0),  # Breakout confirmado > +1% sobre neckline
    ])
    vols = [1_000_000.0] * len(closes)
    vols[-1] = 2_000_000.0  # RVOL = 2.0x
    df = _make_ohlcv(closes, vols)

    res = detect_inverse_head_and_shoulders(df)
    assert res is not None, "Debería detectar HCH invertido"
    assert res["pattern"] == "INVERSE_HEAD_AND_SHOULDERS"
    assert res["status"] == "CONFIRMED"
    assert res["projected_target"] > res["neckline"]
    assert res["invalidation_price"] < res["pivots"]["right_shoulder"]
    assert res["breakout_rvol"] >= 1.3


def test_double_bottom_confirmed_and_fakeout_rejected_without_volume():
    # Doble suelo en ~90 con neckline en ~102 y ruptura final en 104.5
    closes = _interpolate_waypoints([
        (0, 112.0),
        (15, 90.0),   # Bottom 1
        (28, 102.0),  # Neckline peak (+13.3%)
        (42, 91.0),   # Bottom 2 (1.1% diff <= 2.5%)
        (51, 101.5),
        (52, 104.5),  # Breakout > 102 * 1.01
    ])
    vols_strong = [1_000_000.0] * len(closes)
    vols_strong[-1] = 1_800_000.0
    df_strong = _make_ohlcv(closes, vols_strong)

    res_strong = detect_double_or_triple_bottom(df_strong)
    assert res_strong is not None, "Debería detectar Doble Suelo"
    assert res_strong["pattern"] == "DOUBLE_BOTTOM"
    assert res_strong["status"] == "CONFIRMED"
    assert res_strong["projected_target"] > 112.0

    # Sin volumen suficiente -> debe bajar a FORMING (defensivo)
    vols_weak = [1_000_000.0] * len(closes)
    vols_weak[-1] = 900_000.0
    df_weak = _make_ohlcv(closes, vols_weak)
    res_weak = detect_double_or_triple_bottom(df_weak)
    assert res_weak is not None
    assert res_weak["status"] == "FORMING", "Sin volumen >= 1.3x no debe confirmar ruptura"


def test_consolidation_breakout_confirmed():
    # Caja estrecha de 25 días entre 100 y 106 (6% altura) y ruptura final a 108.5 con volumen
    rng = np.random.default_rng(42)
    base = list(103.0 + np.sin(np.linspace(0, 6 * np.pi, 35)) * 2.5 + rng.normal(0, 0.1, 35))
    closes = base + [105.0, 108.5]
    vols = [1_000_000.0] * len(closes)
    vols[-1] = 1_900_000.0
    df = _make_ohlcv(closes, vols)

    res = detect_consolidation_breakout(df)
    assert res is not None, "Debería detectar ruptura de rango"
    assert res["pattern"] == "CONSOLIDATION_BREAKOUT"
    assert res["status"] == "CONFIRMED"
    assert res["projected_target"] > res["neckline"]


def test_hourly_confirmation_pass_and_fail():
    # Tendencia horaria alcista limpia cerrando sobre EMA20 y neckline 105
    closes_ok = list(np.linspace(101.0, 107.0, 30))
    df_1h_ok = _make_ohlcv(closes_ok, freq="1h")
    conf_ok = confirm_hourly_entry(df_1h_ok, neckline=105.0)
    assert conf_ok["available"] is True
    assert conf_ok["confirmed"] is True

    # Cierre horario por debajo de neckline
    closes_bad = list(np.linspace(106.0, 102.0, 30))
    df_1h_bad = _make_ohlcv(closes_bad, freq="1h")
    conf_bad = confirm_hourly_entry(df_1h_bad, neckline=105.0)
    assert conf_bad["available"] is True
    assert conf_bad["confirmed"] is False


def test_technical_agent_and_fail_closed_dual_gate():
    closes = _interpolate_waypoints([
        (0, 112.0),
        (15, 90.0),
        (28, 102.0),
        (42, 91.0),
        (51, 101.5),
        (52, 104.5),
    ])
    vols = [1_000_000.0] * len(closes)
    vols[-1] = 1_800_000.0
    df_daily = _make_ohlcv(closes, vols)
    df_1h_ok = _make_ohlcv(list(np.linspace(100.0, 105.0, 30)), freq="1h")

    daily_struct = {
        "price": 104.5,
        "ema_20": 98.0,
        "sma_50": 97.0,
        "sma_200": 95.0,
        "plus_di": 28.0,
        "minus_di": 16.0,
        "rsi_14": 58.0,
        "ret_1d_pct": 2.95,
        "falling_knife": False,
        "daily_trend_ok": True,
    }

    tech_ok = evaluate_technical_gate(daily_struct, df_daily, df_1h=df_1h_ok)
    assert tech_ok["verdict"] == "APPROVE"
    assert tech_ok["pattern_status"] == "CONFIRMED"

    # Falling knife -> REJECT inmediato
    knife_struct = {**daily_struct, "falling_knife": True, "ret_1d_pct": -5.2}
    tech_knife = evaluate_technical_gate(knife_struct, df_daily, df_1h=df_1h_ok)
    assert tech_knife["verdict"] == "REJECT"

    # Puerta Dual inteligente:
    # - APPROVE -> APPROVED
    # - CAUTION informativo (hard_catalyst_risk=False) -> APPROVED_WITH_CAUTION (NO bloquea!)
    # - CAUTION tóxico (hard_catalyst_risk=True, p.ej. Earnings <48h) o REJECT -> BLOCKED_FUNDAMENTAL
    # - UNAVAILABLE con respaldo técnico fuerte -> APPROVED_TECH_FALLBACK (salvo que se desactive el fallback)
    ai_approve = {"status": "DONE", "verdict": "APPROVE", "hard_catalyst_risk": False, "headline": "Sin catalizadores tóxicos."}
    ai_caution_soft = {
        "status": "DONE",
        "verdict": "CAUTION",
        "hard_catalyst_risk": False,
        "headline": "Valoración exigente y ruido macro sectorial, sin eventos negativos.",
    }
    ai_caution_toxic = {
        "status": "DONE",
        "verdict": "CAUTION",
        "hard_catalyst_risk": True,
        "headline": "Earnings en 48h.",
    }
    ai_reject = {
        "status": "DONE",
        "verdict": "REJECT",
        "hard_catalyst_risk": True,
        "headline": "Profit warning severo anunciado hoy.",
    }
    ai_unavailable = {"status": "UNAVAILABLE", "verdict": None, "reason": "Timeout"}

    g_pass = evaluate_dual_gate(ai_approve, tech_ok, {"dual_gate_fail_closed": True})
    assert g_pass["passed"] is True
    assert g_pass["status"] == "APPROVED"

    g_caution_soft = evaluate_dual_gate(ai_caution_soft, tech_ok, {"dual_gate_fail_closed": True, "ai_veto_on_caution": False})
    assert g_caution_soft["passed"] is True, "CAUTION genérico sin evento tóxico NO debe bloquear entradas"
    assert g_caution_soft["status"] == "APPROVED_WITH_CAUTION"

    g_caution_toxic = evaluate_dual_gate(ai_caution_toxic, tech_ok, {"dual_gate_fail_closed": True, "ai_veto_on_caution": False})
    assert g_caution_toxic["passed"] is False, "Evento tóxico (earnings <48h) SÍ debe bloquear"
    assert g_caution_toxic["status"] == "BLOCKED_FUNDAMENTAL"

    g_reject = evaluate_dual_gate(ai_reject, tech_ok, {"dual_gate_fail_closed": True})
    assert g_reject["passed"] is False
    assert g_reject["status"] == "BLOCKED_FUNDAMENTAL"

    g_unavail_fb = evaluate_dual_gate(
        ai_unavailable,
        tech_ok,
        {"dual_gate_fail_closed": True, "dual_gate_allow_tech_fallback_on_ai_unavailable": True},
        quant_score=85,
    )
    assert g_unavail_fb["passed"] is True, "Timeout de IA con Técnico APPROVE y Score >= 78 debe pasar por fallback"
    assert g_unavail_fb["status"] == "APPROVED_TECH_FALLBACK"

    g_unavail_strict = evaluate_dual_gate(
        ai_unavailable,
        tech_ok,
        {"dual_gate_fail_closed": True, "dual_gate_allow_tech_fallback_on_ai_unavailable": False},
    )
    assert g_unavail_strict["passed"] is False
    assert g_unavail_strict["status"] == "BLOCKED_FUNDAMENTAL"

    g_tech_rej = evaluate_dual_gate(ai_approve, tech_knife, {"dual_gate_fail_closed": True})
    assert g_tech_rej["passed"] is False
    assert g_tech_rej["status"] == "BLOCKED_TECHNICAL"

    # Verificar resolución de contradicción -DI > +DI durante pullback válido en tendencia alcista + giro 1H temprano
    up_pb_closes = _interpolate_waypoints([
        (0, 100.0),
        (12, 114.0),
        (20, 107.0),
        (34, 122.0),
        (42, 114.0),
        (54, 128.0),
        (60, 121.5),  # Pullback sano sobre SMA50 con HH/HL intacto
    ])
    df_up_pb = _make_ohlcv(up_pb_closes)
    # 1H girando al alza sobre EMA9_1H aunque todavía debajo de EMA20_1H de 3 días
    h1_pullback_turn = _make_ohlcv(
        list(np.linspace(126.0, 120.2, 24)) + [120.4, 120.9, 121.5],
        freq="1h",
    )
    conf_turn = confirm_hourly_entry(h1_pullback_turn)
    assert conf_turn["confirmed"] is True, f"Giro temprano 1H sobre EMA9 debía confirmar: {conf_turn}"

    pb_daily_struct = {
        "price": 121.5,
        "ema_20": 122.8,
        "sma_50": 117.0,
        "sma_200": 104.0,
        "atr_14": 2.4,
        "plus_di": 18.5,
        "minus_di": 25.0,  # -DI > +DI normal tras 4 días de pullback RSI(2) <= 15
        "rsi_14": 46.0,
        "ret_1d_pct": 0.4,
        "falling_knife": False,
        "daily_trend_ok": True,
        "pullback_pb10_ok": True,
    }
    tech_pb_ok = evaluate_technical_gate(pb_daily_struct, df_up_pb, df_1h=h1_pullback_turn)
    assert tech_pb_ok["verdict"] == "APPROVE", f"Pullback alcista con -DI>+DI y giro 1H debía aprobar: {tech_pb_ok}"


def test_dow_trend_structure_blocks_downtrend_even_above_sma200():
    # Impulsos y correcciones alcistas (HH + HL: 100 -> 112 -> 105 -> 120 -> 111 -> 126 -> 118)
    up_closes = _interpolate_waypoints([
        (0, 100.0),
        (12, 112.0),
        (20, 105.0),
        (32, 120.0),
        (40, 111.0),
        (52, 126.0),
        (60, 119.0),
    ])
    df_up = _make_ohlcv(up_closes)
    dow_up = analyze_dow_trend_structure(df_up)
    assert dow_up["trend_direction"] == "UPTREND", f"Se esperaba UPTREND, obtuvo {dow_up}"

    # Secuencia bajista secundaria LH + LL (140 -> 126 -> 133 -> 119 -> 125 -> 112) aunque SMA200 siga abajo en 95
    down_closes = _interpolate_waypoints([
        (0, 140.0),
        (12, 126.0),
        (20, 133.0),
        (32, 119.0),
        (40, 125.0),
        (52, 112.0),
    ])
    df_down = _make_ohlcv(down_closes)
    dow_down = analyze_dow_trend_structure(df_down)
    assert dow_down["trend_direction"] == "DOWNTREND", f"Se esperaba DOWNTREND, obtuvo {dow_down}"

    # Aunque las medias lentas digan daily_trend_ok=True (Precio 112 > SMA200 95), el Agente Técnico DEBE VETAR (REJECT)
    lagging_bull_math = {
        "price": 112.0,
        "ema_20": 116.0,
        "sma_50": 111.0,
        "sma_200": 95.0,
        "atr_14": 2.5,
        "plus_di": 22.0,
        "minus_di": 20.0,
        "rsi_14": 38.0,
        "ret_1d_pct": -1.2,
        "falling_knife": False,
        "daily_trend_ok": True,
    }
    tech_veto = evaluate_technical_gate(lagging_bull_math, df_down)
    assert tech_veto["verdict"] == "REJECT", f"Debió vetar tendencia bajista LH/LL, obtuvo {tech_veto}"


def test_bearish_hch_top_and_double_top_veto_entries():
    # Hombro-Cabeza-Hombro BAJISTA (Slides 9 y 10): subida -> H.Izq (115) -> Valle1 (105) -> Cabeza (128) -> Valle2 (106) -> H.Der (116) -> Rotura (103)
    hch_closes = _interpolate_waypoints([
        (0, 92.0),
        (15, 115.0),  # Left shoulder
        (23, 105.0),  # Neckline V1
        (33, 128.0),  # Head
        (43, 106.0),  # Neckline V2
        (51, 116.0),  # Right shoulder
        (59, 102.5),  # Breakdown bajo neckline
    ])
    df_hch = _make_ohlcv(hch_closes)
    hch_top = detect_head_and_shoulders_top(df_hch)
    assert hch_top is not None and hch_top["status"] == "CONFIRMED", f"Debió detectar HCH Bajista: {hch_top}"

    daily_ctx = {
        "price": 102.5,
        "ema_20": 108.0,
        "sma_50": 102.0,
        "sma_200": 90.0,  # Aún sobre SMA200 (como Slide 10 Acciona)
        "atr_14": 2.2,
        "plus_di": 21.0,
        "minus_di": 19.0,
        "rsi_14": 41.0,
        "ret_1d_pct": -1.4,
        "falling_knife": False,
        "daily_trend_ok": True,
    }
    tech_hch = evaluate_technical_gate(daily_ctx, df_hch)
    assert tech_hch["verdict"] == "REJECT", f"HCH Bajista confirmado debe vetar compra: {tech_hch}"

    # Doble Techo BAJISTA (Slides 9 y 11): Techo1 (122) -> Valle (110) -> Techo2 (121.5) -> Rotura (107.5)
    dt_closes = _interpolate_waypoints([
        (0, 96.0),
        (16, 122.0),  # Top 1
        (28, 110.0),  # Neckline valley
        (42, 121.5),  # Top 2
        (53, 107.5),  # Breakdown bajo 110
    ])
    df_dt = _make_ohlcv(dt_closes)
    dtop = detect_double_or_triple_top(df_dt)
    assert dtop is not None and dtop["status"] == "CONFIRMED", f"Debió detectar Doble Techo: {dtop}"
    tech_dt = evaluate_technical_gate({**daily_ctx, "price": 107.5}, df_dt)
    assert tech_dt["verdict"] == "REJECT", f"Doble Techo confirmado debe vetar compra: {tech_dt}"


def test_support_resistance_zones_and_candlestick_patterns():
    # Rango con múltiples toques entre soporte ~100 y resistencia ~112 (Slide 8)
    sr_closes = _interpolate_waypoints([
        (0, 106.0),
        (8, 100.0),
        (16, 112.0),
        (24, 100.2),
        (32, 111.8),
        (40, 100.4),
        (48, 111.9),
        (54, 111.0),  # Pegado justo debajo de la resistencia multi-toque (~112)
    ])
    df_sr = _make_ohlcv(sr_closes)
    zones = detect_support_resistance_zones(df_sr, curr_price=111.0, atr_14=1.8)
    assert zones["nearest_support"] is not None and zones["nearest_support"]["touches"] >= 2
    assert zones["nearest_resistance"] is not None and zones["nearest_resistance"]["touches"] >= 2
    assert zones["under_immediate_resistance"] is True

    # Velas japonesas (Slide 16): Envolvente Alcista vs Envolvente Bajista y Martillo
    df_eng_bull = pd.DataFrame(
        {
            "Open": [105.0, 104.0, 103.5, 103.0, 100.8],
            "High": [105.5, 104.3, 103.8, 103.2, 104.2],
            "Low": [103.8, 103.2, 102.5, 101.0, 100.6],
            "Close": [104.0, 103.5, 102.8, 101.2, 103.9],
            "Volume": [1e6] * 5,
        },
        index=pd.date_range("2026-03-01", periods=5, freq="1D"),
    )
    c_bull = detect_candlestick_patterns(df_eng_bull)
    assert c_bull["bias"] == "BULLISH"
    assert c_bull["primary_pattern"] == "BULLISH_ENGULFING"

    df_hammer = pd.DataFrame(
        {
            "Open": [106.0, 105.0, 104.0, 102.5, 101.0],
            "High": [106.2, 105.2, 104.2, 102.7, 101.4],
            "Low": [104.8, 103.8, 102.3, 100.8, 98.5],   # Sombra inferior larga (2.5 pts vs cuerpo 0.3)
            "Close": [105.0, 104.0, 102.5, 101.1, 101.3],
            "Volume": [1e6] * 5,
        },
        index=pd.date_range("2026-03-01", periods=5, freq="1D"),
    )
    c_ham = detect_candlestick_patterns(df_hammer)
    assert c_ham["bias"] == "BULLISH"
    assert c_ham["primary_pattern"] == "HAMMER"

    df_eng_bear = pd.DataFrame(
        {
            "Open": [100.0, 101.0, 102.0, 103.0, 105.5],
            "High": [101.2, 102.2, 103.3, 105.2, 105.7],
            "Low": [99.8, 100.8, 101.8, 102.9, 102.2],
            "Close": [101.0, 102.0, 103.0, 105.0, 102.4],
            "Volume": [1e6] * 5,
        },
        index=pd.date_range("2026-03-01", periods=5, freq="1D"),
    )
    c_bear = detect_candlestick_patterns(df_eng_bear)
    assert c_bear["bias"] == "BEARISH"
    assert c_bear["primary_pattern"] == "BEARISH_ENGULFING"

    # Triángulo Ascendente (Slide 15): techo plano en 110 + mínimos crecientes (98 -> 103) + ruptura a 112.5
    tri_closes = _interpolate_waypoints([
        (0, 96.0),
        (10, 110.0),  # Techo 1
        (18, 99.0),   # Suelo 1
        (28, 109.8),  # Techo 2 (~110)
        (36, 104.0),  # Suelo 2 creciente (> 99)
        (43, 109.5),
        (44, 112.5),  # Ruptura con volumen
    ])
    tri_vols = [1_000_000.0] * len(tri_closes)
    tri_vols[-1] = 1_900_000.0
    df_tri = _make_ohlcv(tri_closes, tri_vols)
    tri_pat = detect_bull_flag_or_ascending_triangle(df_tri)
    assert tri_pat is not None and tri_pat["pattern"] == "ASCENDING_TRIANGLE" and tri_pat["status"] == "CONFIRMED"


def test_inverse_hs_rejects_steep_downward_neckline_below_shoulders():
    # Simula un descenso pronunciado con dos picos intermedios cercanos (pendiente negativa fuerte)
    # donde extrapolar la recta hacia la derecha hundiría la neckline por debajo de los hombros (caso DKNG).
    closes = _interpolate_waypoints([
        (0, 24.0),
        (10, 20.5),
        (18, 16.55),  # Left shoulder
        (22, 18.80),  # Peak 1 alto
        (27, 15.43),  # Head
        (31, 17.10),  # Peak 2 más bajo (pendiente pronunciada -9% en 9 barras -> >0.4%/barra)
        (38, 16.85),  # Right shoulder
        (52, 17.05),  # Lateral/bajista debajo de picos reales
    ])
    vols = [1_000_000.0] * len(closes)
    vols[-1] = 2_000_000.0
    df = _make_ohlcv(closes, vols)
    res = detect_inverse_head_and_shoulders(df)
    if res is not None:
        assert res["neckline"] >= min(res["pivots"]["left_shoulder"], res["pivots"]["right_shoulder"]), (
            f"La neckline ({res['neckline']}) jamás puede quedar por debajo de los hombros ({res['pivots']})"
        )


def test_dual_gate_blocks_ai_unavailable_fallback_in_bearish_trend():
    tech_bearish_ok = {
        "status": "DONE",
        "verdict": "APPROVE",
        "confidence": 86,
        "trend_ok": False,  # Precio < SMA200 (BEARISH_TREND)
        "headline": "Figura de vuelta confirmada bajo SMA200.",
    }
    ai_429 = {"status": "UNAVAILABLE", "verdict": None, "reason": "HTTP 429"}
    gate_bear = evaluate_dual_gate(
        ai_429,
        tech_bearish_ok,
        {"dual_gate_fail_closed": True, "dual_gate_allow_tech_fallback_on_ai_unavailable": True},
        quant_score=88,
    )
    assert gate_bear["passed"] is False, f"No debe permitir fallback ciego con HTTP 429 bajo SMA200: {gate_bear}"
    assert gate_bear["status"] == "AI_UNAVAILABLE_BEARISH_REGIME"

    tech_bullish_ok = {**tech_bearish_ok, "trend_ok": True}
    gate_bull = evaluate_dual_gate(
        ai_429,
        tech_bullish_ok,
        {"dual_gate_fail_closed": True, "dual_gate_allow_tech_fallback_on_ai_unavailable": True},
        quant_score=88,
    )
    assert gate_bull["passed"] is True
    assert gate_bull["status"] == "APPROVED_TECH_FALLBACK"


if __name__ == "__main__":
    test_inverse_head_and_shoulders_confirmed()
    test_double_bottom_confirmed_and_fakeout_rejected_without_volume()
    test_consolidation_breakout_confirmed()
    test_hourly_confirmation_pass_and_fail()
    test_technical_agent_and_fail_closed_dual_gate()
    test_dow_trend_structure_blocks_downtrend_even_above_sma200()
    test_bearish_hch_top_and_double_top_veto_entries()
    test_support_resistance_zones_and_candlestick_patterns()
    test_inverse_hs_rejects_steep_downward_neckline_below_shoulders()
    test_dual_gate_blocks_ai_unavailable_fallback_in_bearish_trend()
    print("ALL CHART PATTERN, DOW TREND, BEARISH VETO, S/R & CANDLESTICK TESTS PASSED!")
