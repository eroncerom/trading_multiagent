import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import ai_advisor
from audit_agent import DEFAULT_STRATEGY_PARAMS
from position_guardian import evaluate_position_guardian, extract_intraday_guardian_signals
from three_tricks_engine import (
    _fetch_alpaca_intraday_batch,
    evaluate_daily_structure,
    evaluate_three_tricks,
    extract_intraday_features,
)
from trigger_agent import TriggerExecutionAgent, ZeroLossSignalBus

NY_TZ = ZoneInfo("America/New_York")


def _make_daily_df(n: int = 230, bullish: bool = True, falling_knife: bool = False) -> pd.DataFrame:
    dates = pd.date_range("2025-11-01", periods=n, freq="B", tz="UTC")
    base = 100.0 + np.linspace(0.0, 45.0 if bullish else -35.0, n)
    opens = base - (0.3 if bullish else -0.3)
    closes = base + (0.6 if bullish else -0.6)
    highs = np.maximum(opens, closes) + 0.8
    lows = np.minimum(opens, closes) - 0.6
    vols = np.full(n, 2_000_000.0)
    if falling_knife:
        opens[-1] = closes[-2]
        closes[-1] = opens[-1] - 5.5
        highs[-1] = opens[-1] + 0.1
        lows[-1] = closes[-1] - 0.2
        vols[-1] = 4_500_000.0
    return pd.DataFrame(
        {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols},
        index=dates,
    )


def _make_intraday_15m_pullback_ignition(
    overextended: bool = False,
    red_volume_heavy: bool = False,
    high_rsi: bool = False,
) -> pd.DataFrame:
    # 2 sesiones previas + sesión actual (30 barras totales de 15m)
    idx_prev = pd.date_range("2026-04-08 09:30", periods=18, freq="15min", tz=NY_TZ)
    idx_curr = pd.date_range("2026-04-09 09:30", periods=16, freq="15min", tz=NY_TZ)
    idx = idx_prev.append(idx_curr).tz_convert("UTC")

    n = len(idx)
    prices = np.full(n, 144.5)
    for i in range(n):
        if i < 18:
            prices[i] = 143.6 + i * 0.06
        elif i < 25:
            prices[i] = 144.7 + (i - 18) * 0.14
        elif i < 32:
            # Pullback controlado directo hacia EMA20_15m (~144.5)
            prices[i] = 145.2 - (i - 25) * 0.12
        else:
            prices[i] = 144.45 + (i - 32) * 0.12

    opens = prices - 0.14
    closes = prices.copy()
    highs = np.maximum(opens, closes) + 0.24
    lows = np.minimum(opens, closes) - 0.22
    vols = np.full(n, 100_000.0)

    # Velas de impulso iniciales verdes
    for i in range(18, 25):
        opens[i] = closes[i] - 0.30
        highs[i] = closes[i] + 0.18
        lows[i] = opens[i] - 0.18
        vols[i] = 160_000.0

    # Velas rojas de pullback en zona de valor
    for i in range(25, n - 1):
        opens[i] = closes[i] + 0.14
        closes[i] = 144.60 + max(0, (31 - i)) * 0.05
        highs[i] = opens[i] + 0.14
        lows[i] = closes[i] - 0.06
        vols[i] = 280_000.0 if red_volume_heavy else 70_000.0

    # Barra previa (n-2): test suave en la zona de valor con techo definido cerca de EMA20_15m
    opens[-2] = 144.65
    closes[-2] = 144.52
    lows[-2] = 144.46
    highs[-2] = 144.70

    if high_rsi:
        # Subida sostenida previa para empujar RSI > 75 y luego micro-pausa en última barra
        for i in range(n - 15, n):
            prices[i] = 144.0 + (i - (n - 15)) * 0.70
            opens[i] = prices[i] - 0.35
            closes[i] = prices[i]
            highs[i] = closes[i] + 0.10
            lows[i] = opens[i] - 0.10
        lows[-2] = lows[-3] - 0.10

    if overextended:
        # 3 velas verdes verticales alejadas de EMA20_15m
        for k in (-3, -2, -1):
            base_v = 148.0 + (k + 3) * 2.2
            opens[k] = base_v
            closes[k] = base_v + 2.0
            highs[k] = closes[k] + 0.15
            lows[k] = opens[k] - 0.05
            vols[k] = 210_000.0
    else:
        # Vela actual de ignición rompiendo prev_high pegada a EMA20_15m con RVOL >= 1.25x
        prev_hi = float(highs[-2])
        opens[-1] = prev_hi - 0.16
        lows[-1] = opens[-1] - 0.03
        closes[-1] = prev_hi + 0.12
        highs[-1] = closes[-1] + 0.03
        vols[-1] = 360_000.0 if red_volume_heavy else 240_000.0

    return pd.DataFrame(
        {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols},
        index=idx,
    )


class TestThreeTricksMotor(unittest.TestCase):
    def setUp(self):
        self.trigger = TriggerExecutionAgent(ZeroLossSignalBus())
        self.params = dict(DEFAULT_STRATEGY_PARAMS)

    def test_1_bracket_levels_and_065pct_risk_h4(self):
        brackets = self.trigger.calculate_bracket_levels(
            entry_price=150.00,
            atr_14=3.00,  # 1.5 * 3.00 = 4.50
            strategy_params=self.params,
        )
        self.assertEqual(brackets["risk_per_share"], 4.50)
        self.assertEqual(brackets["stop_loss_price"], 145.50)
        self.assertEqual(brackets["take_profit_price"], 159.00)  # +2.0R fallback sin techo previo
        self.assertEqual(brackets["breakeven_trigger_price"], 154.50)  # Escalón 1: 50% de recorrido a TP
        self.assertEqual(brackets["trailing_trigger_price"], 156.30)   # Escalón 2: 70% de recorrido a TP
        self.assertEqual(brackets["near_tp_trigger_price"], 157.65)    # Escalón 3: 85% de recorrido a TP

        # Con resistencia Swing High 6M cercana: RECORTA el TP bajo la resistencia y CIÑE el SL para mantener 2:1
        capped = self.trigger.calculate_bracket_levels(
            entry_price=150.00,
            atr_14=3.00,
            strategy_params=self.params,
            recent_swing_high=158.00,
        )
        self.assertTrue(capped["tp_trimmed_by_resistance"])
        self.assertEqual(capped["take_profit_price"], 157.40)  # 158.00 - 0.20*3.00 (+7.40)
        self.assertEqual(capped["risk_per_share"], 3.70)       # Ajustado a 7.40 / 2.0 (>= 0.85*3.00=2.55)
        self.assertEqual(capped["stop_loss_price"], 146.30)
        self.assertAlmostEqual(capped["reward_risk_ratio"], 2.00, places=2)

        # Si la resistencia está pegada a la entrada y obligaría a operar ~1:1, sizing lo rechaza
        glued = self.trigger.calculate_bracket_levels(
            entry_price=150.00,
            atr_14=3.00,
            strategy_params=self.params,
            recent_swing_high=153.50,  # TP recortado = 152.90 (+2.90) vs suelo SL 2.55 -> 1.14:1
        )
        glued_sizing = self.trigger.calculate_position_sizing(
            portfolio_value=5000.0,
            entry_price=150.00,
            stop_loss_price=glued["stop_loss_price"],
            take_profit_price=glued["take_profit_price"],
            strategy_params=self.params,
        )
        self.assertFalse(glued_sizing["viable"])
        self.assertIn("r:r", glued_sizing["rejection_reason"].lower())

        sizing = self.trigger.calculate_position_sizing(
            portfolio_value=5000.0,
            entry_price=150.00,
            stop_loss_price=brackets["stop_loss_price"],
            take_profit_price=brackets["take_profit_price"],
            strategy_params=self.params,
        )
        self.assertTrue(sizing["viable"], msg=sizing.get("rejection_reason"))
        # Riesgo 1.0% de 5000 = $50.00 máx y tope 25% = $1,250
        self.assertLessEqual(sizing["max_risk_eur"], 50.00)
        self.assertLessEqual(sizing["invested_capital"], 1250.0)
        self.assertGreaterEqual(sizing["expected_profit_eur"], 4.0)

        # Acción líder de precio alto ($460, ATR $14 -> SL $21) ahora SÍ puede comprar >= 1 acción con presupuesto 1.0%
        high_px_sizing = self.trigger.calculate_position_sizing(
            portfolio_value=5000.0,
            entry_price=460.00,
            stop_loss_price=439.00,
            take_profit_price=502.00,
            strategy_params=self.params,
        )
        self.assertTrue(high_px_sizing["viable"], msg=high_px_sizing.get("rejection_reason"))
        self.assertGreaterEqual(high_px_sizing["shares_to_buy"], 1)

    def test_2_commission_and_min_net_profit_gate(self):
        # Si el potencial neto es < $4.00, debe rechazar
        bad_sizing = self.trigger.calculate_position_sizing(
            portfolio_value=5000.0,
            entry_price=200.00,
            stop_loss_price=197.50,
            take_profit_price=205.00,  # 2.0R; con 1 acción -> $5 bruto - $2 comm = $3.00 neto < $4.00
            strategy_params={**self.params, "max_portfolio_risk_per_trade_pct": 0.0010},
        )
        self.assertFalse(bad_sizing["viable"])
        self.assertIn("neto", bad_sizing["rejection_reason"].lower())

        # Ratio R:R < 1.80R debe rechazarse
        low_rr = self.trigger.calculate_position_sizing(
            portfolio_value=5000.0,
            entry_price=100.00,
            stop_loss_price=97.00,
            take_profit_price=104.00,  # 1.33R < 1.80R
            strategy_params=self.params,
        )
        self.assertFalse(low_rr["viable"])
        self.assertIn("r:r", low_rr["rejection_reason"].lower())

    def test_3_three_tricks_blocks_downtrend_and_falling_knife(self):
        df_down = _make_daily_df(bullish=False)
        d_down = evaluate_daily_structure(df_down)
        self.assertIsNotNone(d_down)
        self.assertFalse(d_down["daily_trend_ok"])

        df_knife = _make_daily_df(bullish=True, falling_knife=True)
        d_knife = evaluate_daily_structure(df_knife)
        self.assertIsNotNone(d_knife)
        self.assertTrue(d_knife["falling_knife"])
        self.assertFalse(d_knife["daily_trend_ok"])

    def test_4_h4_three_rules_pullback_and_15m_turn(self):
        df_d = _make_daily_df(bullish=True)
        # Caso A: tendencia alcista pero SIN pullback (RSI2 alto) -> NO dispara
        daily_no_pb = evaluate_daily_structure(df_d)
        self.assertTrue(daily_no_pb["daily_trend_ok"])
        self.assertFalse(daily_no_pb["pullback_pb10_ok"])

        df_15m_ok = _make_intraday_15m_pullback_ignition()
        intra_ok = extract_intraday_features(df_15m_ok)
        self.assertIsNotNone(intra_ok)
        res_no_pb = evaluate_three_tricks(daily_no_pb, intra_ok, self.params)
        self.assertFalse(res_no_pb["signal_triggered"])
        self.assertIn("Regla 2", res_no_pb["block_reason"])

        # Caso B: tendencia alcista + pullback profundo PB10 (RSI2 <= 10) + giro 15m >= VWAP -> DISPARA
        df_pb = df_d.copy()
        df_pb.iloc[-2, df_pb.columns.get_loc("Close")] = df_pb["Close"].iloc[-3] * 0.985
        df_pb.iloc[-1, df_pb.columns.get_loc("Close")] = df_pb["Close"].iloc[-2] * 0.982
        daily_pb = evaluate_daily_structure(df_pb)
        self.assertTrue(daily_pb["daily_trend_ok"])
        self.assertTrue(daily_pb["pullback_pb10_ok"])

        intra_above = {**intra_ok, "price": round(intra_ok["vwap"] + 0.10, 2)}
        res_ok = evaluate_three_tricks(daily_pb, intra_above, self.params)
        self.assertTrue(res_ok["signal_triggered"], msg=res_ok.get("block_reason"))
        self.assertEqual(res_ok["setup_archetype"], "SWING_PULLBACK_H4")
        self.assertGreaterEqual(res_ok["quant_score"], 75)

        # Caso C: precio bajo VWAP en 15m -> BLOQUEA
        intra_below_vwap = {**intra_ok, "price": intra_ok["vwap"] - 0.50}
        res_vwap = evaluate_three_tricks(daily_pb, intra_below_vwap, self.params)
        self.assertFalse(res_vwap["signal_triggered"])
        self.assertIn("VWAP", res_vwap["block_reason"])

        # Caso D: vela intradía AÚN EN FORMACIÓN (a mitad de los 15m) cuando la vela previa cerrada fue roja -> BLOQUEA
        last_bar_start = df_15m_ok.index[-1].to_pydatetime()
        mid_bar_now = last_bar_start + pd.Timedelta(minutes=6)
        intra_forming = extract_intraday_features(df_15m_ok, now_utc=mid_bar_now)
        self.assertTrue(intra_forming["last_bar_forming"])
        self.assertFalse(intra_forming["candle_green"])  # iloc[-2] era la vela roja de pullback
        res_forming = evaluate_three_tricks(daily_pb, intra_forming, self.params)
        self.assertFalse(res_forming["signal_triggered"])

        # Caso E: gap bajista no recuperado (como SPGI el 17/11) o volumen fantasma (como ALL 0.11x) -> BLOQUEA
        daily_gap_trap = {**daily_pb, "gap_1d_pct": -1.45, "open_1d": 148.50}
        res_gap = evaluate_three_tricks(daily_gap_trap, intra_above, self.params)
        self.assertFalse(res_gap["signal_triggered"])
        self.assertIn("Gap Bajista", res_gap["block_reason"])

        intra_low_vol = {**intra_above, "rvol_intraday": 0.11, "curr_vol": 5000.0, "avg_red_pb_vol": 40000.0}
        res_low_vol = evaluate_three_tricks(daily_pb, intra_low_vol, self.params)
        self.assertFalse(res_low_vol["signal_triggered"])
        self.assertIn("Volumen", res_low_vol["block_reason"])

    def test_5_ai_advisor_committee_3_prompt_contract(self):
        self.assertIn("48", ai_advisor.SYSTEM_PROMPT)
        self.assertIn("hard_catalyst_risk", ai_advisor.SYSTEM_PROMPT)
        self.assertIn("NO vuelvas a vetar", ai_advisor.SYSTEM_PROMPT)
        prompt = ai_advisor.build_user_prompt(
            {
                "ticker": "NVDA",
                "entry_price": 140.0,
                "vwap": 139.2,
                "ema20_15m": 139.4,
                "atr_15m": 0.9,
                "rvol_intraday": 1.6,
                "dist_from_ema20_atr": 0.67,
                "avg_red_pb_vol": 65000,
                "avg_green_imp_vol": 140000,
                "order_sizing": {"stop_loss_price": 138.8, "take_profit_price": 142.3, "shares_to_buy": 10},
                "financial_metrics": {"expected_net_profit": 21.0, "portfolio_risk_pct": 0.28},
            },
            portfolio_value=5000.0,
        )
        parsed = json.loads(prompt.split("JSON):\n", 1)[1])
        self.assertEqual(parsed["motor"], "LOS_3_TRUCOS_INTRADIA")
        self.assertEqual(parsed["vwap_sesion"], 139.2)
        self.assertEqual(parsed["rvol_intradia"], 1.6)

        # Persistencia intradía 15m de 3 velas: si la vela previa rompió con volumen y la actual consolida sobre VWAP, sigue activa
        df_15m_brk = _make_intraday_15m_pullback_ignition()
        next_ts = df_15m_brk.index[-1] + pd.Timedelta(minutes=15)
        last_c = float(df_15m_brk["Close"].iloc[-1])
        pause_row = pd.DataFrame(
            {
                "Open": [last_c],
                "High": [last_c + 0.03],
                "Low": [last_c - 0.04],
                "Close": [last_c - 0.01],  # Pequeña vela pausa roja sin perder apertura de ignición ni VWAP
                "Volume": [85_000.0],
            },
            index=pd.DatetimeIndex([next_ts]),
        )
        df_15m_persisted = pd.concat([df_15m_brk, pause_row])
        intra_persisted = extract_intraday_features(df_15m_persisted)
        self.assertTrue(intra_persisted["recent_ignition_active"])
        self.assertEqual(intra_persisted["ignition_bars_ago"], 1)

        df_d = _make_daily_df(bullish=True)
        df_pb = df_d.copy()
        df_pb.iloc[-2, df_pb.columns.get_loc("Close")] = df_pb["Close"].iloc[-3] * 0.985
        df_pb.iloc[-1, df_pb.columns.get_loc("Close")] = df_pb["Close"].iloc[-2] * 0.982
        daily_pb = evaluate_daily_structure(df_pb)
        res_persisted = evaluate_three_tricks(
            daily_pb,
            {**intra_persisted, "price": round(intra_persisted["vwap"] + 0.15, 2)},
            self.params,
        )
        self.assertTrue(res_persisted["signal_triggered"], msg=res_persisted.get("block_reason"))

    def test_6_position_guardian_h4_be_plus_rsi2_and_time_exit(self):
        midday_utc = datetime(2026, 4, 9, 17, 0, tzinfo=timezone.utc)  # 13:00 ET
        eod_utc = datetime(2026, 4, 9, 19, 50, tzinfo=timezone.utc)    # 15:50 ET (ventana EOD 15m)

        # A) Sin aborto prematuro bajo VWAP: el SL estructural 1.8x ATR_1D trabaja libremente
        hold_res = evaluate_position_guardian(
            symbol="MSFT",
            qty=5,
            entry_price=150.0,
            current_price=149.20,
            current_sl=144.60,
            current_tp=160.80,
            peak_price=150.10,
            initial_risk_per_share=5.40,
            unrealized_pl=-4.0,
            clv_daily=0.35,
            intraday_sig={"has_intraday": True, "vwap": 149.90, "below_vwap": True, "rvol_intraday": 1.45},
            params=self.params,
            now_utc=midday_utc,
            rsi2_daily=35.0,
            days_held=1.0,
        )
        self.assertEqual(hold_res["action_type"], "NONE")
        self.assertEqual(hold_res["regime_code"], "HOLD_STEADY")

        # B) En 30% del recorrido al TP (+0.60R) aún NO activa Escalón 1 (espera al 50% del TP)
        no_early_be = evaluate_position_guardian(
            symbol="NVDA",
            qty=5,
            entry_price=150.0,
            current_price=153.24,  # 30% de TP
            current_sl=144.60,
            current_tp=160.80,
            peak_price=153.24,
            initial_risk_per_share=5.40,
            unrealized_pl=16.20,
            clv_daily=0.75,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
        )
        self.assertEqual(no_early_be["action_type"], "NONE")

        # C) Escalón 1 (50% del recorrido al TP = $155.40): activa Candado Breakeven+ ($151.00)
        be_res = evaluate_position_guardian(
            symbol="NVDA",
            qty=5,
            entry_price=150.0,
            current_price=155.50,  # 50.9% del TP
            current_sl=144.60,
            current_tp=160.80,
            peak_price=155.50,
            initial_risk_per_share=5.40,
            unrealized_pl=27.50,
            clv_daily=0.80,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
        )
        self.assertEqual(be_res["action_type"], "ADJUST_SL")
        self.assertEqual(be_res["regime_code"], "BREAKEVEN_LOCK")
        self.assertEqual(be_res["recommended_sl"], 151.00)

        # C2) Escalón 2 (70% del TP = $157.56): activa Trailing 50% MFE
        st2_res = evaluate_position_guardian(
            symbol="NVDA",
            qty=5,
            entry_price=150.0,
            current_price=157.80,  # 72.2% del TP (MFE = +7.80 -> 50% = $153.90)
            current_sl=151.00,
            current_tp=160.80,
            peak_price=157.80,
            initial_risk_per_share=5.40,
            unrealized_pl=39.00,
            clv_daily=0.82,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
        )
        self.assertEqual(st2_res["action_type"], "ADJUST_SL")
        self.assertEqual(st2_res["regime_code"], "TRAILING_PROFIT_LOCK_50")
        self.assertEqual(st2_res["recommended_sl"], 153.90)

        # C3) REPLAY FORENSE EXACTO DE SPGI (Entrada $460.65, SL $437.42, TP $483.90, Pico $481.19 = 88.3% del TP)
        spgi_stage3 = evaluate_position_guardian(
            symbol="SPGI",
            qty=1,
            entry_price=460.65,
            current_price=480.80,
            current_sl=437.42,
            current_tp=483.90,
            peak_price=481.19,  # 88.3% hacia el TP (Escalón 3 >= 85% -> blinda 75% de +20.54 = $476.05)
            initial_risk_per_share=22.97,
            unrealized_pl=20.15,
            clv_daily=0.70,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
        )
        self.assertEqual(spgi_stage3["action_type"], "ADJUST_SL")
        self.assertEqual(spgi_stage3["regime_code"], "NEAR_TP_PROFIT_LOCK_75")
        self.assertAlmostEqual(spgi_stage3["recommended_sl"], 476.05, places=1)

        # C4) Si SPGI ya rebotó rápido a $474.50 antes de actualizarse el SL en Alpaca -> CIERRE INMEDIATO ANTI-REBOTE
        spgi_fast_bounce = evaluate_position_guardian(
            symbol="SPGI",
            qty=1,
            entry_price=460.65,
            current_price=474.50,
            current_sl=437.42,
            current_tp=483.90,
            peak_price=481.19,
            initial_risk_per_share=22.97,
            unrealized_pl=13.85,
            clv_daily=0.30,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
        )
        self.assertEqual(spgi_fast_bounce["action_type"], "CLOSE_IMMEDIATELY")
        self.assertEqual(spgi_fast_bounce["regime_code"], "PROFIT_LOCK_MARKET_CLOSE")

        # D1) Sobrecompra RSI(2) con R bajo (< 0.80R): NO cierra a mercado, activa escudo SL (RSI2_PROFIT_SHIELD)
        rsi_shield_eod = evaluate_position_guardian(
            symbol="AAPL",
            qty=5,
            entry_price=150.0,
            current_price=151.90,
            current_sl=144.60,
            current_tp=160.80,
            peak_price=152.00,
            initial_risk_per_share=5.40,
            unrealized_pl=9.50,
            clv_daily=0.85,
            intraday_sig={},
            params=self.params,
            now_utc=eod_utc,
            rsi2_daily=78.5,
            days_held=2.0,
        )
        self.assertEqual(rsi_shield_eod["action_type"], "ADJUST_SL")
        self.assertEqual(rsi_shield_eod["regime_code"], "RSI2_PROFIT_SHIELD")
        self.assertGreaterEqual(rsi_shield_eod["recommended_sl"], 150.40)
        self.assertLess(rsi_shield_eod["recommended_sl"], 151.90)

        rsi_shield_intraday = evaluate_position_guardian(
            symbol="AAPL",
            qty=5,
            entry_price=150.0,
            current_price=151.90,
            current_sl=144.60,
            current_tp=160.80,
            peak_price=152.00,
            initial_risk_per_share=5.40,
            unrealized_pl=9.50,
            clv_daily=0.60,
            intraday_sig={"below_vwap": True},
            params=self.params,
            now_utc=midday_utc,
            rsi2_daily=88.0,
            days_held=2.0,
        )
        self.assertEqual(rsi_shield_intraday["action_type"], "ADJUST_SL")
        self.assertEqual(rsi_shield_intraday["regime_code"], "RSI2_PROFIT_SHIELD")

        # D2) Ventana EOD NY (15:50 ET): RSI(2)_1D >= 75, neto > $4 y R >= 0.80R -> RSI2_OVERBOUGHT_EXIT
        rsi_exit = evaluate_position_guardian(
            symbol="AAPL",
            qty=5,
            entry_price=150.0,
            current_price=154.60,
            current_sl=144.60,
            current_tp=160.80,
            peak_price=154.80,
            initial_risk_per_share=5.40,
            unrealized_pl=23.0,
            clv_daily=0.85,
            intraday_sig={},
            params=self.params,
            now_utc=eod_utc,
            rsi2_daily=78.5,
            days_held=4.0,
        )
        self.assertEqual(rsi_exit["action_type"], "CLOSE_IMMEDIATELY")
        self.assertEqual(rsi_exit["regime_code"], "RSI2_OVERBOUGHT_EXIT")

        # E) Salida por Tiempo (>= 12 días) funciona A MEDIODÍA (13:00 ET), no solo en los últimos 15 min
        time_exit = evaluate_position_guardian(
            symbol="AAPL",
            qty=5,
            entry_price=150.0,
            current_price=150.50,
            current_sl=144.60,
            current_tp=160.80,
            peak_price=152.00,
            initial_risk_per_share=5.40,
            unrealized_pl=2.50,
            clv_daily=0.55,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
            rsi2_daily=45.0,
            days_held=12.0,
        )
        self.assertEqual(time_exit["action_type"], "CLOSE_IMMEDIATELY")
        self.assertEqual(time_exit["regime_code"], "TIME_EXIT_12D")

    def test_7_extract_intraday_guardian_signals_handles_df(self):
        idx5 = pd.date_range("2026-04-09 14:00", periods=15, freq="5min", tz="UTC")
        df5 = pd.DataFrame(
            {
                "Open": np.linspace(100, 102, 15),
                "High": np.linspace(100.3, 102.3, 15),
                "Low": np.linspace(99.8, 101.8, 15),
                "Close": np.linspace(100.1, 102.1, 15),
                "Volume": np.full(15, 50_000.0),
            },
            index=idx5,
        )
        sig = extract_intraday_guardian_signals(df5, None)
        self.assertGreater(sig["vwap"], 0.0)
        self.assertGreater(sig["ema9_5m"], 0.0)
        self.assertFalse(sig["below_vwap"])

    def test_8_strategy_params_json_valid_and_clusters_intact(self):
        params_path = Path(__file__).parent / "audit_data" / "strategy_params.json"
        data = json.loads(params_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(data["version"], 51)
        self.assertEqual(data["engine_mode"], "SWING_PULLBACK_H4")
        self.assertTrue(data["cap_tp_at_swing_high_in_uptrend"])
        self.assertFalse(data["ai_gate_fail_open"])
        self.assertEqual(data["max_portfolio_risk_per_trade_pct"], 0.01)
        self.assertEqual(data["max_position_allocation_pct"], 0.25)
        self.assertFalse(data["ai_veto_on_caution"])
        self.assertTrue(data["dual_gate_allow_tech_fallback_on_ai_unavailable"])
        self.assertEqual(data["max_concurrent_positions"], 6)
        self.assertEqual(data["commission_per_order"], 1.0)
        self.assertEqual(data["min_net_profit_usd"], 4.0)
        self.assertEqual(data["atr_stop_loss_multiplier"], 1.5)
        self.assertGreaterEqual(data["min_reward_risk_ratio"], 1.8)
        self.assertEqual(data["tp_progress_stage1_be_pct"], 0.5)
        self.assertEqual(data["tp_progress_stage2_trail_pct"], 0.7)
        self.assertEqual(data["tp_progress_stage3_lock_pct"], 0.85)
        self.assertTrue(data["auto_adapt_positions"])
        self.assertEqual(data["swing_rsi2_min_r"], 0.8)
        self.assertEqual(data["closed_trades_epoch_start"], "2026-12-21T00:00:00+00:00")
        self.assertEqual(len(data["clusters"]), 17)

    def test_9_alpaca_intraday_batch_uses_iex_and_fallback(self):
        import os
        import sys
        import types
        from unittest.mock import patch

        recorded_reqs = []
        idx = pd.MultiIndex.from_product(
            [["AAPL", "BRK.B"], pd.date_range("2026-04-09 14:00", periods=3, freq="15min", tz="UTC")],
            names=["symbol", "timestamp"],
        )
        fake_df = pd.DataFrame(
            {
                "open": [100.0, 100.5, 101.0, 400.0, 401.0, 402.0],
                "high": [100.8, 101.2, 101.6, 401.5, 402.5, 403.5],
                "low": [99.9, 100.3, 100.8, 399.5, 400.5, 401.5],
                "close": [100.6, 101.0, 101.4, 401.0, 402.0, 403.0],
                "volume": [10000.0, 12000.0, 15000.0, 5000.0, 6000.0, 7000.0],
            },
            index=idx,
        )

        class _EnumVal(str):
            pass

        fake_enums = types.ModuleType("alpaca.data.enums")
        fake_enums.DataFeed = types.SimpleNamespace(IEX=_EnumVal("iex"), SIP=_EnumVal("sip"))
        fake_enums.Adjustment = types.SimpleNamespace(SPLIT=_EnumVal("split"))

        fake_tf = types.ModuleType("alpaca.data.timeframe")
        fake_tf.TimeFrame = lambda amount, unit: (amount, unit)
        fake_tf.TimeFrameUnit = types.SimpleNamespace(Minute="Minute", Hour="Hour")

        fake_reqs = types.ModuleType("alpaca.data.requests")
        fake_reqs.StockBarsRequest = lambda **kwargs: dict(kwargs)

        class _FakeClient:
            def __init__(self, key, sec):
                pass

            def get_stock_bars(self, req):
                recorded_reqs.append(req)
                if req.get("feed") == "sip":
                    raise RuntimeError("403 subscription does not permit querying recent SIP data")
                return types.SimpleNamespace(df=fake_df)

        fake_hist = types.ModuleType("alpaca.data.historical")
        fake_hist.StockHistoricalDataClient = _FakeClient

        fake_alpaca = types.ModuleType("alpaca")
        fake_alpaca_data = types.ModuleType("alpaca.data")

        stub_mods = {
            "alpaca": fake_alpaca,
            "alpaca.data": fake_alpaca_data,
            "alpaca.data.enums": fake_enums,
            "alpaca.data.timeframe": fake_tf,
            "alpaca.data.requests": fake_reqs,
            "alpaca.data.historical": fake_hist,
        }

        with patch.dict(sys.modules, stub_mods), patch.dict(
            os.environ, {"ALPACA_API_KEY": "pk_test", "ALPACA_SECRET_KEY": "sk_test", "ALPACA_DATA_FEED": ""}
        ):
            res = _fetch_alpaca_intraday_batch(["AAPL", "BRK-B"], "15m", 5)
            self.assertIn("AAPL", res)
            self.assertIn("BRK-B", res)
            self.assertEqual(recorded_reqs[-1]["symbol_or_symbols"], ["AAPL", "BRK.B"])
            self.assertEqual(recorded_reqs[-1]["feed"], "iex")
            self.assertEqual(recorded_reqs[-1]["adjustment"], "split")

        recorded_reqs.clear()
        with patch.dict(sys.modules, stub_mods), patch.dict(
            os.environ, {"ALPACA_API_KEY": "pk_test", "ALPACA_SECRET_KEY": "sk_test", "ALPACA_DATA_FEED": "sip"}
        ):
            res_fb = _fetch_alpaca_intraday_batch(["AAPL"], "15m", 5)
            self.assertIn("AAPL", res_fb)
            self.assertEqual([r["feed"] for r in recorded_reqs], ["sip", "iex"])

        # Verificar que timeframe "1h" solicita realmente barras de 1 Hora (1, "Hour") y no de 5 minutos
        recorded_reqs.clear()
        with patch.dict(sys.modules, stub_mods), patch.dict(
            os.environ, {"ALPACA_API_KEY": "pk_test", "ALPACA_SECRET_KEY": "sk_test", "ALPACA_DATA_FEED": "iex"}
        ):
            _fetch_alpaca_intraday_batch(["AAPL"], "1h", 20)
            self.assertEqual(recorded_reqs[-1]["timeframe"], (1, "Hour"))

    def test_10_auditor_does_not_auto_inflate_sl_on_empty_sessions(self):
        from unittest.mock import patch
        from audit_agent import IndependentAuditAgent

        with patch.object(IndependentAuditAgent, "_save_json_list", return_value=None):
            ag = IndependentAuditAgent()
            initial_mult = ag.strategy_params["atr_stop_loss_multiplier"]
            self.assertLessEqual(initial_mult, 1.65)
            rep = ag.generate_critical_audit_report(
                session_id="sess-empty-no-trades",
                stop_reason="SERVER_SHUTDOWN",
                market_watch_snapshot=[],
                auto_apply_fixes=True,
            )
            self.assertFalse(rep["auto_applied"])
            self.assertEqual(ag.strategy_params["atr_stop_loss_multiplier"], initial_mult)

    def test_11_alpaca_oco_rearm_on_held_stop_and_close_unlock_and_2to1_guardrail(self):
        import asyncio
        import sys
        import types
        from unittest.mock import patch

        # Stub ligero de módulos alpaca.trading y fastapi/main si faltan en entorno local sin Docker
        fake_enums = types.ModuleType("alpaca.trading.enums")
        fake_enums.OrderClass = types.SimpleNamespace(OCO="oco", BRACKET="bracket")
        fake_enums.OrderSide = types.SimpleNamespace(SELL="sell", BUY="buy")
        fake_enums.QueryOrderStatus = types.SimpleNamespace(OPEN="open", ALL="all", CLOSED="closed")
        fake_enums.TimeInForce = types.SimpleNamespace(GTC="gtc", DAY="day")

        fake_reqs = types.ModuleType("alpaca.trading.requests")
        fake_reqs.ClosePositionRequest = lambda **kw: dict(kw)
        fake_reqs.GetOrdersRequest = lambda **kw: dict(kw)
        fake_reqs.LimitOrderRequest = lambda **kw: dict(kw)
        fake_reqs.ReplaceOrderRequest = lambda **kw: dict(kw)
        fake_reqs.StopLossRequest = lambda **kw: dict(kw)
        fake_reqs.StopOrderRequest = lambda **kw: dict(kw)
        fake_reqs.TakeProfitRequest = lambda **kw: dict(kw)

        stub_mods = {
            "alpaca": types.ModuleType("alpaca"),
            "alpaca.trading": types.ModuleType("alpaca.trading"),
            "alpaca.trading.enums": fake_enums,
            "alpaca.trading.requests": fake_reqs,
        }

        actions_log: list[tuple[str, Any]] = []
        tp_leg = types.SimpleNamespace(
            id="leg-tp-1", side="sell", type="limit", status="new", limit_price=483.90, stop_price=None, legs=[]
        )
        sl_leg = types.SimpleNamespace(
            id="leg-sl-1", side="sell", type="stop", status="held", limit_price=None, stop_price=437.42, legs=[]
        )
        parent_ord = types.SimpleNamespace(
            id="ord-buy-1", side="buy", type="limit", status="filled", limit_price=461.08, stop_price=None, legs=[tp_leg, sl_leg]
        )

        class _FakeTradingClient:
            def __init__(self):
                self.open_cleared = False

            def get_open_position(self, sym):
                return types.SimpleNamespace(symbol=sym, qty="1", avg_entry_price="460.65", current_price="480.80")

            def get_orders(self, filter=None):
                st = (filter or {}).get("status")
                if st == "open":
                    return [] if self.open_cleared else [tp_leg]
                return [parent_ord]

            def replace_order_by_id(self, oid, req):
                actions_log.append(("replace", oid, req))
                if oid == "leg-sl-1":
                    raise RuntimeError("422 cannot replace order in held status")
                return types.SimpleNamespace(id="leg-tp-2", limit_price=req.get("limit_price"), stop_price=None, status="new")

            def cancel_order_by_id(self, oid):
                actions_log.append(("cancel", oid))
                self.open_cleared = True

            def submit_order(self, order_data=None):
                actions_log.append(("submit_oco", order_data))
                return types.SimpleNamespace(id="new-oco-99")

            def close_position(self, sym, close_options=None):
                if not self.open_cleared:
                    raise RuntimeError("40310000 insufficient qty available for order")
                actions_log.append(("close_position", sym))
                return types.SimpleNamespace(id="close-mkt-1")

        from position_guardian import (
            PositionAdjustmentGuardrailError,
            execute_alpaca_adjust_levels_sync,
            execute_alpaca_close_position_sync,
        )

        fake_client = _FakeTradingClient()
        synced_levels: list[tuple[str, Any, Any]] = []
        with patch.dict(sys.modules, stub_mods):
            # 1) Guardarraíl 2:1: rechaza recortar TP a $475 (1:0.62) mientras SL siga en pérdida ($437.42)
            with self.assertRaises(PositionAdjustmentGuardrailError) as ctx:
                execute_alpaca_adjust_levels_sync(
                    client=fake_client,
                    symbol="SPGI",
                    take_profit_price=475.00,
                    stop_loss_price=437.42,
                )
            self.assertIn("2:1", str(ctx.exception))

            # 2) Subida de SL del Escalón 3 ($476.05) cuando la pata Stop está 'held':
            #    replace falla -> cancela patas abiertas y re-arma un nuevo par OCO con SL $476.05
            actions_log.clear()
            fake_client.open_cleared = False
            res_adj = execute_alpaca_adjust_levels_sync(
                client=fake_client,
                symbol="SPGI",
                stop_loss_price=476.05,
                on_levels_synced=lambda s, sl, tp: synced_levels.append((s, sl, tp)),
            )
            self.assertEqual(res_adj["status"], "LEVELS_ADJUSTED")
            self.assertEqual(res_adj["adjusted"]["stop_loss"]["new_stop"], 476.05)
            self.assertEqual(res_adj["adjusted"]["stop_loss"]["mode"], "OCO_REARMED")
            self.assertTrue(any(a[0] == "cancel" for a in actions_log))
            self.assertTrue(any(a[0] == "submit_oco" for a in actions_log))
            self.assertEqual(synced_levels[-1], ("SPGI", 476.05, 483.90))

            # 3) execute_alpaca_close_position_sync cancela primero órdenes abiertas (evita error 403) y luego cierra
            actions_log.clear()
            fake_client.open_cleared = False
            res_close = execute_alpaca_close_position_sync(fake_client, "SPGI")
            self.assertEqual(res_close["status"], "LIVE_POSITION_CLOSING")
            self.assertEqual([a[0] for a in actions_log], ["cancel", "close_position"])

    def test_12_reconcile_prevents_stale_sell_closing_new_trade_and_atomic_concurrency(self):
        import tempfile
        import threading
        from unittest.mock import patch
        import audit_agent as aa_mod

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_ledger = Path(tmpdir) / "trades_ledger.jsonl"
            with patch.object(aa_mod, "TRADES_LEDGER_FILE", tmp_ledger), patch.object(
                aa_mod, "SESSIONS_FILE", Path(tmpdir) / "sessions.json"
            ), patch.object(
                aa_mod, "REPORTS_FILE", Path(tmpdir) / "reports.json"
            ), patch.object(
                aa_mod, "POSITION_EXCURSIONS_FILE", Path(tmpdir) / "excursions.json"
            ), patch.object(
                aa_mod, "DYNAMIC_ADJUSTMENTS_LOG_FILE", Path(tmpdir) / "adj.json"
            ):
                ag = aa_mod.IndependentAuditAgent()
                ag.trades_cache = [
                    {
                        "trade_id": "trd-new-today",
                        "session_id": "sess-2",
                        "alpaca_order_id": "buy-today-2",
                        "opened_at": "2026-12-19T16:00:00+00:00",
                        "closed_at": None,
                        "ticker": "NVDA",
                        "technical_context_at_entry": {"entry_reference_price": 140.0},
                        "risk_and_sizing": {"shares": 3, "risk_per_share": 4.0},
                        "lifecycle": {
                            "state": "OPEN_OR_PENDING",
                            "filled_avg_price": 140.0,
                            "exit_price": None,
                            "exit_reason": None,
                            "exit_order_id": None,
                            "realized_pnl_usd": None,
                            "realized_pnl_pct": None,
                            "r_multiple_achieved": None,
                            "exit_notified": False,
                        },
                    },
                    {
                        "trade_id": "trd-old-yesterday",
                        "session_id": "sess-1",
                        "alpaca_order_id": "buy-yesterday-1",
                        "opened_at": "2026-12-18T15:00:00+00:00",
                        "closed_at": "2026-12-18T18:30:00+00:00",
                        "ticker": "NVDA",
                        "technical_context_at_entry": {"entry_reference_price": 135.0},
                        "risk_and_sizing": {"shares": 5, "risk_per_share": 4.0},
                        "lifecycle": {
                            "state": "CLOSED",
                            "filled_avg_price": 135.0,
                            "exit_price": 142.0,
                            "exit_reason": "TAKE_PROFIT_LIMIT_FILLED",
                            "exit_order_id": "sell-yesterday-1",
                            "realized_pnl_usd": 35.0,
                            "realized_pnl_pct": 5.19,
                            "r_multiple_achieved": 1.75,
                            "exit_notified": True,
                        },
                    },
                ]
                # Orden de venta de AYER presente en las últimas 100 órdenes de Alpaca
                alpaca_orders = [
                    {
                        "id": "sell-yesterday-1",
                        "symbol": "NVDA",
                        "side": "sell",
                        "status": "filled",
                        "filled_qty": 5.0,
                        "filled_avg_price": 142.0,
                        "created_at": "2026-12-18T18:30:00+00:00",
                        "filled_at": "2026-12-18T18:30:00+00:00",
                        "legs": [],
                    },
                    {
                        "id": "sell-yesterday-unlinked",
                        "symbol": "NVDA",
                        "side": "sell",
                        "status": "filled",
                        "filled_qty": 4.0,
                        "filled_avg_price": 141.0,
                        "created_at": "2026-12-18T19:00:00+00:00",
                        "filled_at": "2026-12-18T19:00:00+00:00",
                        "legs": [],
                    },
                ]
                ag.reconcile_with_alpaca_orders(alpaca_orders)
                new_trade = next(t for t in ag.get_trades_snapshot() if t["trade_id"] == "trd-new-today")
                self.assertEqual(
                    new_trade["lifecycle"]["state"],
                    "OPEN_OR_PENDING",
                    "Una venta de ayer jamás debe cerrar falsamente una compra abierta hoy en el mismo ticker",
                )

                # Prueba de concurrencia: escrituras atómicas + lecturas simultáneas sin JSONDecodeError
                errors: list[Exception] = []

                def _writer(i: int):
                    try:
                        ag.record_trade_execution(
                            {"ticker": f"T{i}", "entry_price": 100.0, "order_sizing": {"shares_to_buy": 1, "stop_loss_price": 95.0, "take_profit_price": 110.0}},
                            {"order_id": f"ord-{i}", "status": "LIVE_PAPER_BRACKET_SENT", "broker_order_structure": {}},
                            "FULL_AUTO",
                            "marketable_limit",
                            5000.0,
                        )
                        ag.update_open_trade_levels(f"T{i}", 96.0, 111.0)
                    except Exception as e:
                        errors.append(e)

                def _reader():
                    try:
                        for _ in range(15):
                            snap = ag.get_trades_snapshot()
                            if tmp_ledger.exists():
                                for line in tmp_ledger.read_text(encoding="utf-8").splitlines():
                                    if line.strip():
                                        json.loads(line)
                            self.assertIsInstance(snap, list)
                    except Exception as e:
                        errors.append(e)

                threads = [threading.Thread(target=_writer, args=(i,)) for i in range(12)] + [
                    threading.Thread(target=_reader) for _ in range(4)
                ]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join()

                self.assertEqual(errors, [], f"Errores de concurrencia en ledger atómico: {errors}")
                self.assertEqual(len(ag.get_trades_snapshot()), 14)

    def test_13_orphan_position_without_broker_sl_triggers_immediate_rearm(self):
        midday_utc = datetime(2026, 4, 9, 17, 0, tzinfo=timezone.utc)  # 13:00 ET
        # Posición en fase inicial (+0.15R < 50% TP) pero SIN orden SL activa en Alpaca -> debe rearmar al instante
        rearm_res = evaluate_position_guardian(
            symbol="MSFT",
            qty=4,
            entry_price=150.00,
            current_price=150.75,
            current_sl=None,
            current_tp=160.00,
            peak_price=150.75,
            initial_risk_per_share=5.00,
            unrealized_pl=3.00,
            clv_daily=0.60,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
            has_live_broker_sl=False,
            fallback_sl=145.00,
        )
        self.assertEqual(rearm_res["action_type"], "ADJUST_SL")
        self.assertEqual(rearm_res["regime_code"], "ORPHAN_POSITION_REARM_OCO")
        self.assertEqual(rearm_res["recommended_sl"], 145.00)

        # Si además el precio ya perforó el SL de respaldo -> cierre de emergencia inmediato
        breach_res = evaluate_position_guardian(
            symbol="MSFT",
            qty=4,
            entry_price=150.00,
            current_price=144.80,
            current_sl=None,
            current_tp=160.00,
            peak_price=150.20,
            initial_risk_per_share=5.00,
            unrealized_pl=-20.80,
            clv_daily=0.20,
            intraday_sig={},
            params=self.params,
            now_utc=midday_utc,
            has_live_broker_sl=False,
            fallback_sl=145.00,
        )
        self.assertEqual(breach_res["action_type"], "CLOSE_IMMEDIATELY")
        self.assertEqual(breach_res["regime_code"], "ORPHAN_SL_BREACH_CLOSE")

    def test_14_signal_bus_bounded_and_preserves_pattern_locked_levels(self):
        import asyncio
        import tempfile
        from unittest.mock import patch
        import trigger_agent as ta_mod

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_inbox = Path(tmpdir) / "signals_inbox.json"
            with patch.object(ta_mod, "SIGNALS_INBOX_FILE", tmp_inbox):
                bus = ZeroLossSignalBus(ttl_seconds=60)
                self.assertFalse(hasattr(bus, "_queue"), "ZeroLossSignalBus no debe mantener PriorityQueue sin consumidor")
                for i in range(25):
                    asyncio.run(bus.emit_signal({"ticker": "NVDA", "quant_score": 80 + (i % 5)}))
                self.assertEqual(bus.queue_size, 1, "Re-emitir el mismo ticker 25 veces no debe acumular duplicados en RAM")

                # Preservar niveles estructurales bloqueados por figura chartista en enrich_opportunity
                trig = TriggerExecutionAgent(bus)
                opp = {
                    "ticker": "AAPL",
                    "entry_price": 100.00,
                    "atr_14": 4.00,  # 1.5x ATR habría fijado SL=94.00 y TP=112.00
                    "stop_loss_price": 96.50,
                    "take_profit_price": 109.50,
                    "pattern_locked_levels": True,
                }
                enriched = trig.enrich_opportunity(opp, portfolio_value=5000.0, strategy_params=self.params)
                self.assertEqual(enriched["stop_loss_price"], 96.50)
                self.assertEqual(enriched["take_profit_price"], 109.50)
                self.assertTrue(enriched["sizing_viable"])

    def test_15_full_auto_market_hours_slot_cap_cash_cap_and_copilot_safety(self):
        import asyncio
        import importlib
        import sys
        import types
        from unittest.mock import AsyncMock, patch

        stub_mods: dict[str, Any] = {}
        if "fastapi" not in sys.modules:
            try:
                import fastapi  # noqa: F401
            except ImportError:
                fake_fa = types.ModuleType("fastapi")

                class _FakeFastAPI:
                    def __init__(self, *a, **kw):
                        pass

                    def add_middleware(self, *a, **kw):
                        pass

                    def _dec(self, *a, **kw):
                        return lambda fn: fn

                    get = post = put = delete = websocket = _dec

                class _FakeHTTPException(Exception):
                    def __init__(self, status_code=400, detail=""):
                        super().__init__(detail)
                        self.status_code = status_code
                        self.detail = detail

                fake_fa.FastAPI = _FakeFastAPI
                fake_fa.HTTPException = _FakeHTTPException
                fake_fa.Query = lambda default=None, **kw: default
                fake_fa.WebSocket = object
                fake_fa.WebSocketDisconnect = Exception

                fake_cors = types.ModuleType("fastapi.middleware.cors")
                fake_cors.CORSMiddleware = object
                fake_mw = types.ModuleType("fastapi.middleware")
                fake_resp = types.ModuleType("fastapi.responses")
                fake_resp.JSONResponse = lambda **kw: kw
                stub_mods.update({
                    "fastapi": fake_fa,
                    "fastapi.middleware": fake_mw,
                    "fastapi.middleware.cors": fake_cors,
                    "fastapi.responses": fake_resp,
                })

        if "ta" not in sys.modules:
            try:
                import ta  # noqa: F401
            except ImportError:
                stub_mods["ta"] = types.ModuleType("ta")
                m_mom = types.ModuleType("ta.momentum")
                m_mom.RSIIndicator = m_mom.StochasticOscillator = object
                m_tr = types.ModuleType("ta.trend")
                m_tr.ADXIndicator = m_tr.EMAIndicator = m_tr.SMAIndicator = object
                m_vol = types.ModuleType("ta.volatility")
                m_vol.AverageTrueRange = object
                stub_mods.update({"ta.momentum": m_mom, "ta.trend": m_tr, "ta.volatility": m_vol})

        with patch.dict(sys.modules, stub_mods):
            main_mod = importlib.import_module("main")

            # 1. Reloj de sesión regular NY
            sat_utc = datetime(2026, 12, 19, 23, 14, tzinfo=timezone.utc)
            st_sat = main_mod._get_ny_market_session_state(15, now_utc=sat_utc, use_alpaca_clock=False)
            self.assertFalse(st_sat["market_open"])
            self.assertFalse(st_sat["can_auto_trade"])

            mon_open_cd = datetime(2026, 12, 21, 14, 35, tzinfo=timezone.utc)  # 09:35 ET
            st_cd = main_mod._get_ny_market_session_state(15, now_utc=mon_open_cd, use_alpaca_clock=False)
            self.assertTrue(st_cd["market_open"])
            self.assertTrue(st_cd["in_opening_cooldown"])
            self.assertFalse(st_cd["can_auto_trade"])

            mon_midday = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc)  # 11:00 ET
            st_ok = main_mod._get_ny_market_session_state(15, now_utc=mon_midday, use_alpaca_clock=False)
            self.assertTrue(st_ok["market_open"])
            self.assertTrue(st_ok["can_auto_trade"])

            # 2. FULL_AUTO: bloquea fuera de horario y respeta cupo real (posiciones + compras OPEN) y efectivo en el mismo ciclo
            fake_opps = [
                {
                    "ticker": f"TK{i}",
                    "cluster_id": f"CLUSTER_SLOT_TEST_{i % 4}",
                    "entry_price": 100.0,
                    "stop_loss_price": 95.0,
                    "take_profit_price": 110.0,
                    "atr_14": 3.0,
                    "quant_score": 88,
                    "detected_at": "2026-12-21T16:00:00+00:00",
                    "technical_analysis": {"status": "DONE", "verdict": "APPROVE", "confidence": 85, "trend_ok": True},
                }
                for i in range(10)
            ]

            worker = main_mod.AutonomousScannerWorker()
            worker.execution_mode = "FULL_AUTO"
            worker.portfolio_value = 5000.0
            worker.auto_sync_alpaca_equity = False

            submitted_tickers: list[str] = []

            def _fake_submit(req):
                submitted_tickers.append(req.ticker)
                return {
                    "status": "LIVE_PAPER_BRACKET_SENT",
                    "order_id": f"oid-{req.ticker}",
                    "broker_order_structure": {"symbol": req.ticker, "qty": req.shares},
                }

            no_earnings_mock = {"checked": True, "next_earnings_date": None, "hours_to_earnings": None, "days_to_earnings": None, "blackout_active": False, "blackout_hours": 48.0, "reason": None}
            # Caso A: Sábado mercado cerrado -> 0 órdenes
            with patch.object(main_mod, "run_market_scan_sync", return_value=([dict(o) for o in fake_opps], [])), \
                 patch.object(main_mod, "_get_ny_market_session_state", return_value=st_sat), \
                 patch.object(main_mod, "get_alpaca_positions", new=AsyncMock(return_value={"positions": []})), \
                 patch.object(main_mod, "get_alpaca_orders", new=AsyncMock(return_value={"orders": []})), \
                 patch.object(main_mod, "fetch_alpaca_account_sync", return_value={"connected": False, "buying_power": 5000.0}), \
                 patch.object(main_mod, "_run_auto_position_guardian_cycle", new=AsyncMock(return_value=[])), \
                 patch.object(main_mod, "get_earnings_guard_info", return_value=no_earnings_mock), \
                 patch.object(main_mod, "submit_bracket_order_sync", side_effect=_fake_submit), \
                 patch.object(main_mod.zero_loss_signal_bus, "emit_signal", new=AsyncMock(return_value=True)), \
                 patch.object(main_mod.audit_agent, "record_trade_execution", return_value={}), \
                 patch.object(worker, "_has_open_exposure_in_ticker", return_value=False):
                asyncio.run(worker.execute_single_pass())
            self.assertEqual(submitted_tickers, [], "FULL_AUTO jamás debe disparar compras con el mercado cerrado")

            # Caso B: Mercado abierto, 2 posiciones llenadas + 2 compras OPEN pendientes (4/6 ocupadas), $3200 ya comprometidos
            worker.active_opportunities.clear()
            submitted_tickers.clear()
            open_positions_mock = {
                "positions": [
                    {"symbol": "EXIST1", "market_value": 1100.0},
                    {"symbol": "EXIST2", "market_value": 1100.0},
                ]
            }
            open_orders_mock = {
                "orders": [
                    {"id": "p1", "symbol": "PEND1", "side": "buy", "status": "accepted", "qty": 5, "filled_qty": 0, "limit_price": 100.0},
                    {"id": "p2", "symbol": "PEND2", "side": "buy", "status": "new", "qty": 5, "filled_qty": 0, "limit_price": 100.0},
                ]
            }
            with patch.object(main_mod, "run_market_scan_sync", return_value=([dict(o) for o in fake_opps], [])), \
                 patch.object(main_mod, "_get_ny_market_session_state", return_value=st_ok), \
                 patch.object(main_mod, "get_alpaca_positions", new=AsyncMock(return_value=open_positions_mock)), \
                 patch.object(main_mod, "get_alpaca_orders", new=AsyncMock(return_value=open_orders_mock)), \
                 patch.object(main_mod, "fetch_alpaca_account_sync", return_value={"connected": True, "buying_power": 100000.0}), \
                 patch.object(main_mod, "_run_auto_position_guardian_cycle", new=AsyncMock(return_value=[])), \
                 patch.object(main_mod, "get_earnings_guard_info", return_value=no_earnings_mock), \
                 patch.object(main_mod, "submit_bracket_order_sync", side_effect=_fake_submit), \
                 patch.object(main_mod.zero_loss_signal_bus, "emit_signal", new=AsyncMock(return_value=True)), \
                 patch.object(main_mod.zero_loss_signal_bus, "mark_executed", return_value=True), \
                 patch.object(main_mod.audit_agent, "record_trade_execution", return_value={}), \
                 patch.object(worker, "request_advice", new=AsyncMock(return_value={"status": "DONE", "verdict": "APPROVE", "hard_catalyst_risk": False})), \
                 patch.object(worker, "_has_open_exposure_in_ticker", return_value=False):
                asyncio.run(worker.execute_single_pass())
            self.assertEqual(
                len(submitted_tickers),
                2,
                f"Con 4/6 plazas ocupadas (2 posiciones + 2 compras OPEN), solo deben entrar 2 órdenes más, no {len(submitted_tickers)}",
            )

            # 3. Copilot: preguntas con 'mañana'/'apertura' NO borran oportunidades ni el cooldown macro
            main_mod.scanner_worker.active_opportunities["NVDA"] = {"ticker": "NVDA"}
            main_mod._MACRO_REGIME_STATE["last_lockdown_triggered_at"] = 12345.0
            with patch.object(main_mod, "build_live_summary", new=AsyncMock(return_value={})), \
                 patch.object(main_mod.copilot_agent, "ask_copilot", new=AsyncMock(return_value={"status": "DONE", "reply": "ok"})):
                asyncio.run(
                    main_mod.copilot_query(
                        main_mod.CopilotQueryRequest(query="¿Qué pasó esta mañana en la apertura?")
                    )
                )
            self.assertIn("NVDA", main_mod.scanner_worker.active_opportunities)
            self.assertEqual(main_mod._MACRO_REGIME_STATE["last_lockdown_triggered_at"], 12345.0)
            main_mod.scanner_worker.active_opportunities.pop("NVDA", None)
            main_mod._MACRO_REGIME_STATE["last_lockdown_triggered_at"] = 0.0

    def test_16_earnings_blackout_shield_and_cluster_cap_3(self):
        import asyncio
        import importlib
        import sys
        import types
        from datetime import timedelta
        from unittest.mock import AsyncMock, patch
        from earnings_guard import evaluate_earnings_blackout

        ref_now = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc)
        # 1. Evaluación determinista de ventana <48h vs >48h
        res_24h = evaluate_earnings_blackout(ref_now + timedelta(hours=24), blackout_hours=48.0, now_utc=ref_now)
        self.assertTrue(res_24h["blackout_active"])
        self.assertIn("Escudo Earnings", res_24h["reason"])

        res_72h = evaluate_earnings_blackout(ref_now + timedelta(hours=72), blackout_hours=48.0, now_utc=ref_now)
        self.assertFalse(res_72h["blackout_active"])

        # 2. FULL_AUTO: veto Earnings (<48h) + tope estricto de 3 posiciones por clúster
        stub_mods: dict[str, Any] = {}
        if "fastapi" not in sys.modules:
            try:
                import fastapi  # noqa: F401
            except ImportError:
                fake_fa = types.ModuleType("fastapi")
                class _FakeFastAPI:
                    def __init__(self, *a, **kw): pass
                    def add_middleware(self, *a, **kw): pass
                    def _dec(self, *a, **kw): return lambda fn: fn
                    get = post = put = delete = websocket = _dec
                fake_fa.FastAPI = _FakeFastAPI
                fake_fa.HTTPException = Exception
                fake_fa.Query = lambda default=None, **kw: default
                fake_fa.WebSocket = object
                fake_fa.WebSocketDisconnect = Exception
                fake_cors = types.ModuleType("fastapi.middleware.cors")
                fake_cors.CORSMiddleware = object
                fake_resp = types.ModuleType("fastapi.responses")
                fake_resp.JSONResponse = lambda **kw: kw
                stub_mods.update({
                    "fastapi": fake_fa,
                    "fastapi.middleware": types.ModuleType("fastapi.middleware"),
                    "fastapi.middleware.cors": fake_cors,
                    "fastapi.responses": fake_resp,
                })
        if "ta" not in sys.modules:
            try:
                import ta  # noqa: F401
            except ImportError:
                stub_mods["ta"] = types.ModuleType("ta")
                m_mom = types.ModuleType("ta.momentum")
                m_mom.RSIIndicator = m_mom.StochasticOscillator = object
                m_tr = types.ModuleType("ta.trend")
                m_tr.ADXIndicator = m_tr.EMAIndicator = m_tr.SMAIndicator = object
                m_vol = types.ModuleType("ta.volatility")
                m_vol.AverageTrueRange = object
                stub_mods.update({"ta.momentum": m_mom, "ta.trend": m_tr, "ta.volatility": m_vol})

        with patch.dict(sys.modules, stub_mods):
            main_mod = importlib.import_module("main")
            st_ok = main_mod._get_ny_market_session_state(15, now_utc=ref_now, use_alpaca_clock=False)

            # Ya hay 2 posiciones en TECH_GROWTH_A (NVDA, AAPL).
            # Llegan 4 oportunidades: MSFT (earnings <48h -> vetada), AMZN (3ª en TECH_GROWTH_A -> pasa),
            # META (4ª en TECH_GROWTH_A -> bloqueada por tope 3/clúster), JPM (1ª en FINANCE_CONSUMER_A -> pasa).
            opps = [
                {
                    "ticker": tk,
                    "cluster_id": cl,
                    "entry_price": 100.0,
                    "stop_loss_price": 95.0,
                    "take_profit_price": 110.0,
                    "atr_14": 3.0,
                    "quant_score": 88,
                    "detected_at": ref_now.isoformat(),
                    "technical_analysis": {"status": "DONE", "verdict": "APPROVE", "confidence": 86, "trend_ok": True},
                }
                for tk, cl in [
                    ("MSFT", "TECH_GROWTH_A"),
                    ("AMZN", "TECH_GROWTH_A"),
                    ("META", "TECH_GROWTH_A"),
                    ("JPM", "FINANCE_CONSUMER_A"),
                ]
            ]

            worker = main_mod.AutonomousScannerWorker()
            worker.execution_mode = "FULL_AUTO"
            worker.portfolio_value = 5000.0
            worker.auto_sync_alpaca_equity = False

            submitted: list[str] = []

            def _fake_submit(req):
                submitted.append(req.ticker)
                return {
                    "status": "LIVE_PAPER_BRACKET_SENT",
                    "order_id": f"oid-{req.ticker}",
                    "broker_order_structure": {"symbol": req.ticker, "qty": req.shares},
                }

            def _fake_earnings(tk, hours=48.0):
                if tk == "MSFT":
                    return res_24h
                return res_72h

            open_pos_mock = {
                "positions": [
                    {"symbol": "NVDA", "market_value": 800.0},
                    {"symbol": "AAPL", "market_value": 800.0},
                ]
            }

            with patch.object(main_mod, "run_market_scan_sync", return_value=(opps, [])), \
                 patch.object(main_mod, "_get_ny_market_session_state", return_value=st_ok), \
                 patch.object(main_mod, "get_alpaca_positions", new=AsyncMock(return_value=open_pos_mock)), \
                 patch.object(main_mod, "get_alpaca_orders", new=AsyncMock(return_value={"orders": []})), \
                 patch.object(main_mod, "fetch_alpaca_account_sync", return_value={"connected": True, "buying_power": 100000.0}), \
                 patch.object(main_mod, "_run_auto_position_guardian_cycle", new=AsyncMock(return_value=[])), \
                 patch.object(main_mod, "get_earnings_guard_info", side_effect=_fake_earnings), \
                 patch.object(main_mod, "submit_bracket_order_sync", side_effect=_fake_submit), \
                 patch.object(main_mod.zero_loss_signal_bus, "emit_signal", new=AsyncMock(return_value=True)), \
                 patch.object(main_mod.zero_loss_signal_bus, "mark_executed", return_value=True), \
                 patch.object(main_mod.audit_agent, "record_trade_execution", return_value={}), \
                 patch.object(worker, "request_advice", new=AsyncMock(return_value={"status": "DONE", "verdict": "APPROVE", "hard_catalyst_risk": False})), \
                 patch.object(worker, "_has_open_exposure_in_ticker", return_value=False):
                asyncio.run(worker.execute_single_pass())

            self.assertEqual(submitted, ["AMZN", "JPM"])
            self.assertEqual(worker.active_opportunities["MSFT"]["status"], "VETOED_EARNINGS_48H")
            self.assertEqual(worker.active_opportunities["META"]["status"], "CLUSTER_CAP_REACHED")

    def test_17_alpaca_trading_stream_hub_and_live_reconciliation(self):
        """
        Verifica el stream en tiempo real de ejecuciones Alpaca (`AlpacaTradeStreamHub`):
        1. Normalización de `TradeUpdate` (enums + floats + timestamps).
        2. Despertador sub-100ms (`wait_for_event`) y buffer secuencial (`events_since`).
        3. Supervisor asíncrono: modo `SIMULATION_FALLBACK` sin claves, reconexión en caliente
           al llamar `notify_credentials_updated()` y parada limpia (`stop()`).
        4. Reacción en `main._on_alpaca_stream_trade_update`: limpieza de oportunidad pendiente
           en `fill` de compra y conciliación inmediata con `audit_agent`.
        """
        import asyncio
        import importlib
        import sys
        import types
        from unittest.mock import AsyncMock, MagicMock, patch
        from alpaca_stream import AlpacaTradeStreamHub, normalize_trade_update

        class _FakeEnum:
            def __init__(self, value: str):
                self.value = value

        fake_order = types.SimpleNamespace(
            id="ord-123",
            client_order_id="cli-123",
            symbol="nvda",
            side=_FakeEnum("BUY"),
            order_type=_FakeEnum("MARKETABLE_LIMIT"),
            order_class=_FakeEnum("BRACKET"),
            status=_FakeEnum("FILLED"),
            qty="12",
            filled_qty="12",
            filled_avg_price="135.40",
            limit_price="135.60",
            stop_price=None,
        )
        fake_tu = types.SimpleNamespace(
            event=_FakeEnum("FILL"),
            execution_id="exec-999",
            order=fake_order,
            qty="12",
            price="135.40",
            position_qty="12",
            timestamp=datetime(2026, 12, 18, 15, 30, tzinfo=timezone.utc),
        )
        norm = normalize_trade_update(fake_tu, seq=1)
        self.assertEqual(norm["seq"], 1)
        self.assertEqual(norm["event"], "fill")
        self.assertEqual(norm["symbol"], "NVDA")
        self.assertEqual(norm["side"], "buy")
        self.assertEqual(norm["qty"], 12.0)
        self.assertEqual(norm["price"], 135.40)

        # Prueba del supervisor asíncrono + wakeup instantáneo + hot-reload de credenciales
        async def _exercise_hub():
            cfg_state = {
                "alpaca_api_key": "TU_API_KEY_SIMULACION",
                "alpaca_secret_key": "TU_SECRET_KEY",
                "alpaca_paper": True,
            }

            class _FakeWS:
                def __init__(self):
                    self._frames = asyncio.Queue()
                    self._frames.put_nowait(
                        json.dumps({"stream": "listening", "data": {"streams": ["trade_updates"]}})
                    )
                    self._frames.put_nowait(
                        json.dumps(
                            {
                                "stream": "trade_updates",
                                "data": {
                                    "event": "fill",
                                    "qty": "5",
                                    "price": "210.50",
                                    "position_qty": "5",
                                    "timestamp": "2026-12-18T15:31:00Z",
                                    "order": {
                                        "id": "ord-aapl-1",
                                        "symbol": "AAPL",
                                        "side": "buy",
                                        "type": "limit",
                                        "status": "filled",
                                        "qty": "5",
                                        "filled_qty": "5",
                                        "filled_avg_price": "210.50",
                                    },
                                },
                            }
                        )
                    )

                async def recv(self):
                    return await self._frames.get()

                async def close(self):
                    return None

            class _FakeTradingStream:
                def __init__(self, api_key, secret_key, paper=True):
                    self.api_key = api_key
                    self._handler = None
                    self._ws = _FakeWS()

                def subscribe_trade_updates(self, handler):
                    self._handler = handler

                async def _start_ws(self):
                    return None

                async def _dispatch(self, msg):
                    if msg.get("stream") == "trade_updates" and self._handler:
                        await self._handler(msg["data"])

                async def close(self):
                    await self._ws.close()

            cb_events: list[dict] = []

            async def _on_ev(ev: dict):
                cb_events.append(ev)

            hub = AlpacaTradeStreamHub(stream_factory=_FakeTradingStream)
            hub.set_event_callback(_on_ev)
            hub.start(lambda: dict(cfg_state))

            await asyncio.sleep(0.05)
            self.assertEqual(hub.mode, "SIMULATION_FALLBACK")
            self.assertFalse(hub.connected)

            # Activación en caliente de credenciales reales -> conecta y procesa frame < 200ms
            waiter_task = asyncio.create_task(hub.wait_for_event(0, timeout=1.5))
            cfg_state["alpaca_api_key"] = "PK_LIVE_VALID_KEY_123"
            cfg_state["alpaca_secret_key"] = "SK_LIVE_VALID_SECRET_456"
            hub.notify_credentials_updated()

            woke = await waiter_task
            self.assertTrue(woke)
            await asyncio.sleep(0.03)
            self.assertTrue(hub.connected)
            self.assertEqual(hub.mode, "LIVE_PAPER")
            self.assertEqual(hub.subscribed_streams, ["trade_updates"])

            evs = hub.events_since(0)
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0]["symbol"], "AAPL")
            self.assertEqual(evs[0]["event"], "fill")
            self.assertEqual(len(cb_events), 1)

            await hub.stop()
            self.assertFalse(hub.running)
            self.assertFalse(hub.connected)

        asyncio.run(_exercise_hub())

        # Prueba de integración con main._on_alpaca_stream_trade_update
        stub_mods: dict[str, types.ModuleType] = {}
        if "fastapi" not in sys.modules:
            try:
                import fastapi  # noqa: F401
            except ImportError:
                fake_fa = types.ModuleType("fastapi")
                class _FakeFastAPI:
                    def __init__(self, *a, **kw): pass
                    def add_middleware(self, *a, **kw): pass
                    def _dec(self, *a, **kw): return lambda fn: fn
                    get = post = put = delete = websocket = _dec
                fake_fa.FastAPI = _FakeFastAPI
                fake_fa.HTTPException = Exception
                fake_fa.Query = lambda default=None, **kw: default
                fake_fa.WebSocket = object
                fake_fa.WebSocketDisconnect = Exception
                fake_cors = types.ModuleType("fastapi.middleware.cors")
                fake_cors.CORSMiddleware = object
                fake_resp = types.ModuleType("fastapi.responses")
                fake_resp.JSONResponse = lambda **kw: kw
                stub_mods.update({
                    "fastapi": fake_fa,
                    "fastapi.middleware": types.ModuleType("fastapi.middleware"),
                    "fastapi.middleware.cors": fake_cors,
                    "fastapi.responses": fake_resp,
                })
        if "ta" not in sys.modules:
            try:
                import ta  # noqa: F401
            except ImportError:
                stub_mods["ta"] = types.ModuleType("ta")
                m_mom = types.ModuleType("ta.momentum")
                m_mom.RSIIndicator = m_mom.StochasticOscillator = object
                m_tr = types.ModuleType("ta.trend")
                m_tr.ADXIndicator = m_tr.EMAIndicator = m_tr.SMAIndicator = object
                m_vol = types.ModuleType("ta.volatility")
                m_vol.AverageTrueRange = object
                stub_mods.update({"ta.momentum": m_mom, "ta.trend": m_tr, "ta.volatility": m_vol})

        with patch.dict(sys.modules, stub_mods):
            main_mod = importlib.import_module("main")
            main_mod.scanner_worker.active_opportunities["AAPL"] = {"ticker": "AAPL", "status": "READY"}
            reconcile_mock = MagicMock()
            fake_orders = {"orders": [{"id": "ord-aapl-1", "symbol": "AAPL", "status": "filled"}]}

            with patch.object(main_mod, "get_alpaca_orders", new=AsyncMock(return_value=fake_orders)), \
                 patch.object(main_mod.audit_agent, "reconcile_with_alpaca_orders", reconcile_mock), \
                 patch.object(main_mod, "fetch_alpaca_account_sync", return_value={"connected": True, "equity": 5120.0}):
                asyncio.run(
                    main_mod._on_alpaca_stream_trade_update(
                        {
                            "event": "fill",
                            "symbol": "AAPL",
                            "side": "buy",
                            "qty": 5.0,
                            "price": 210.50,
                            "status": "filled",
                        }
                    )
                )

            self.assertNotIn("AAPL", main_mod.scanner_worker.active_opportunities)
            reconcile_mock.assert_called_once_with(fake_orders["orders"])

    def test_18_end_to_end_blocks_near_annual_high_and_never_invents_absurd_tp(self):
        """
        Regresión integral end-to-end sobre `analyze_single_ticker_df` y `trigger_agent`:
        1. Si el precio está pegado bajo resistencia / máximo anual (ej. $228.25 o $231.00 bajo $231.86),
           `calculate_bracket_levels` JAMÁS salta por encima del techo a $277.81: acota el TP <= $231.86
           y `calculate_position_sizing` rechaza la operación por R:R < 1.80.
        2. `analyze_single_ticker_df` sobre una curva tipo OKTA (máximo anual ~232, entrada potencial 228.25)
           devuelve `opportunity is None` (`signal_triggered == False`) y un `provisional_take_profit`
           estrictamente acotado por debajo del máximo anual.
        """
        import importlib
        import sys
        import types
        from unittest.mock import patch
        from audit_agent import audit_agent
        from trigger_agent import trigger_agent

        params = dict(audit_agent.strategy_params)
        params["cap_tp_at_swing_high_in_uptrend"] = True
        params["min_reward_risk_ratio"] = 1.80

        # 1. Incluso pegado a $0.86 de la resistencia ($231.00 vs $231.86 con ATR=14.86), el TP jamás supera el techo
        brk_tight = trigger_agent.calculate_bracket_levels(
            entry_price=231.00,
            atr_14=14.86,
            strategy_params=params,
            recent_swing_high=231.86,
        )
        self.assertTrue(brk_tight["tp_trimmed_by_resistance"])
        self.assertLessEqual(brk_tight["take_profit_price"], 231.86)
        sizing_tight = trigger_agent.calculate_position_sizing(
            5000.0,
            231.00,
            brk_tight["stop_loss_price"],
            brk_tight["take_profit_price"],
            params,
        )
        self.assertFalse(sizing_tight["viable"])

        # 2. En $228.25 con techo $231.86 y ATR=14.86 -> TP recortado a ~$228.89 y rechazado por R:R < 1.80
        brk_okta = trigger_agent.calculate_bracket_levels(
            entry_price=228.25,
            atr_14=14.86,
            strategy_params=params,
            recent_swing_high=231.86,
        )
        self.assertLessEqual(brk_okta["take_profit_price"], 231.86)
        sizing_okta = trigger_agent.calculate_position_sizing(
            5000.0,
            228.25,
            brk_okta["stop_loss_price"],
            brk_okta["take_profit_price"],
            params,
        )
        self.assertFalse(sizing_okta["viable"])

        # 3. End-to-end `analyze_single_ticker_df` sin mocks sobre una serie real de 210 sesiones con techo anual en ~232
        waypoints = [
            (0, 130.0),
            (50, 155.0),
            (95, 195.0),
            (125, 232.0),  # Techo anual #1
            (140, 196.0),
            (155, 231.8),  # Techo anual #2
            (168, 190.5),
            (176, 218.0),
            (186, 167.0),
            (195, 218.4),
            (202, 190.0),
            (208, 217.5),
            (210, 228.25),
        ]
        closes = np.zeros(211, dtype=float)
        for (i0, p0), (i1, p1) in zip(waypoints[:-1], waypoints[1:]):
            closes[i0 : i1 + 1] = np.linspace(p0, p1, i1 - i0 + 1)
        opens = np.roll(closes, 1)
        opens[0] = closes[0]
        highs = np.maximum(opens, closes) * 1.006
        lows = np.minimum(opens, closes) * 0.994
        vols = np.full(211, 1_000_000.0)
        vols[-1] = 1_800_000.0
        df_1d = pd.DataFrame(
            {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols},
            index=pd.date_range("2026-01-01", periods=211, freq="1D", tz="UTC"),
        )

        stub_mods: dict[str, types.ModuleType] = {}
        if "fastapi" not in sys.modules:
            try:
                import fastapi  # noqa: F401
            except ImportError:
                fake_fa = types.ModuleType("fastapi")
                class _FakeFastAPI:
                    def __init__(self, *a, **kw): pass
                    def add_middleware(self, *a, **kw): pass
                    def _dec(self, *a, **kw): return lambda fn: fn
                    get = post = put = delete = websocket = _dec
                fake_fa.FastAPI = _FakeFastAPI
                fake_fa.HTTPException = Exception
                fake_fa.Query = lambda default=None, **kw: default
                fake_fa.WebSocket = object
                fake_fa.WebSocketDisconnect = Exception
                fake_cors = types.ModuleType("fastapi.middleware.cors")
                fake_cors.CORSMiddleware = object
                fake_resp = types.ModuleType("fastapi.responses")
                fake_resp.JSONResponse = lambda **kw: kw
                stub_mods.update({
                    "fastapi": fake_fa,
                    "fastapi.middleware": types.ModuleType("fastapi.middleware"),
                    "fastapi.middleware.cors": fake_cors,
                    "fastapi.responses": fake_resp,
                })
        if "ta" not in sys.modules:
            try:
                import ta  # noqa: F401
            except ImportError:
                stub_mods["ta"] = types.ModuleType("ta")
                m_mom = types.ModuleType("ta.momentum")
                m_mom.RSIIndicator = m_mom.StochasticOscillator = object
                m_tr = types.ModuleType("ta.trend")
                m_tr.ADXIndicator = m_tr.EMAIndicator = m_tr.SMAIndicator = object
                m_vol = types.ModuleType("ta.volatility")
                m_vol.AverageTrueRange = object
                stub_mods.update({"ta.momentum": m_mom, "ta.trend": m_tr, "ta.volatility": m_vol})

        with patch.dict(sys.modules, stub_mods):
            main_mod = importlib.import_module("main")
            with patch.object(main_mod, "fetch_intraday_bars_batch", return_value={}):
                opp, snap = main_mod.analyze_single_ticker_df("OKTA", df_1d, 5000.0)

        self.assertIsNone(opp, f"OKTA en $228.25 bajo techo anual $232 jamás debe disparar compra: {opp}")
        self.assertFalse(snap["signal_triggered"])
        self.assertLessEqual(
            snap["provisional_take_profit"],
            float(df_1d["High"].max()),
            f"TP provisional ({snap['provisional_take_profit']}) jamás debe superar el máximo anual ({df_1d['High'].max():.2f})",
        )

    def test_closed_trades_epoch_filter_hides_legacy_without_deleting_ledger(self):
        import importlib
        import sys
        import types
        from unittest.mock import patch

        stub_mods: dict[str, Any] = {}
        if "fastapi" not in sys.modules:
            try:
                import fastapi  # noqa: F401
            except ImportError:
                fake_fa = types.ModuleType("fastapi")
                class _FakeFastAPI:
                    def __init__(self, *a, **kw): pass
                    def add_middleware(self, *a, **kw): pass
                    def _dec(self, *a, **kw): return lambda fn: fn
                    get = post = put = delete = websocket = _dec
                fake_fa.FastAPI = _FakeFastAPI
                fake_fa.HTTPException = Exception
                fake_fa.Query = lambda default=None, **kw: default
                fake_fa.WebSocket = object
                fake_fa.WebSocketDisconnect = Exception
                fake_cors = types.ModuleType("fastapi.middleware.cors")
                fake_cors.CORSMiddleware = object
                fake_resp = types.ModuleType("fastapi.responses")
                fake_resp.JSONResponse = lambda **kw: kw
                stub_mods.update({
                    "fastapi": fake_fa,
                    "fastapi.middleware": types.ModuleType("fastapi.middleware"),
                    "fastapi.middleware.cors": fake_cors,
                    "fastapi.responses": fake_resp,
                })
        if "ta" not in sys.modules:
            try:
                import ta  # noqa: F401
            except ImportError:
                stub_mods["ta"] = types.ModuleType("ta")
                m_mom = types.ModuleType("ta.momentum")
                m_mom.RSIIndicator = m_mom.StochasticOscillator = object
                m_tr = types.ModuleType("ta.trend")
                m_tr.ADXIndicator = m_tr.EMAIndicator = m_tr.SMAIndicator = object
                m_vol = types.ModuleType("ta.volatility")
                m_vol.AverageTrueRange = object
                stub_mods.update({"ta.momentum": m_mom, "ta.trend": m_tr, "ta.volatility": m_vol})

        fake_trades = [
            {
                "trade_id": "trd-legacy-spgi",
                "ticker": "SPGI",
                "opened_at": "2026-11-17T15:30:19+00:00",
                "closed_at": "2026-12-16T14:32:34+00:00",
                "execution_mode": "FULL_AUTO",
                "risk_and_sizing": {"shares": 1},
                "technical_context_at_entry": {"entry_reference_price": 460.65},
                "lifecycle": {
                    "state": "CLOSED",
                    "filled_avg_price": 460.65,
                    "exit_price": 435.64,
                    "exit_reason": "STOP_LOSS_OCO_HIT",
                    "realized_pnl_usd": -25.01,
                    "realized_pnl_pct": -5.43,
                    "r_multiple_achieved": -1.09,
                },
            },
            {
                "trade_id": "trd-post-amzn",
                "ticker": "AMZN",
                "opened_at": "2026-12-21T14:45:40+00:00",
                "closed_at": "2026-12-22T17:05:38+00:00",
                "execution_mode": "FULL_AUTO",
                "risk_and_sizing": {"shares": 3},
                "technical_context_at_entry": {"entry_reference_price": 267.66},
                "lifecycle": {
                    "state": "CLOSED",
                    "filled_avg_price": 268.00,
                    "exit_price": 270.81,
                    "exit_reason": "RSI2_OVERBOUGHT_EXIT",
                    "realized_pnl_usd": 8.43,
                    "realized_pnl_pct": 1.05,
                    "r_multiple_achieved": 0.23,
                },
            },
            {
                "trade_id": "trd-post-ups",
                "ticker": "UPS",
                "opened_at": "2026-12-21T16:30:12+00:00",
                "closed_at": "2026-12-21T20:33:20+00:00",
                "execution_mode": "FULL_AUTO",
                "risk_and_sizing": {"shares": 10},
                "technical_context_at_entry": {"entry_reference_price": 111.28},
                "lifecycle": {
                    "state": "CLOSED",
                    "filled_avg_price": 111.38,
                    "exit_price": 112.006,
                    "exit_reason": "RSI2_OVERBOUGHT_EXIT",
                    "realized_pnl_usd": 6.26,
                    "realized_pnl_pct": 0.56,
                    "r_multiple_achieved": 0.16,
                },
            },
            {
                "trade_id": "trd-post-ftnt",
                "ticker": "FTNT",
                "opened_at": "2026-12-21T14:45:37+00:00",
                "closed_at": "2026-12-21T18:03:07+00:00",
                "execution_mode": "FULL_AUTO",
                "risk_and_sizing": {"shares": 4},
                "technical_context_at_entry": {"entry_reference_price": 193.75},
                "lifecycle": {
                    "state": "CLOSED",
                    "filled_avg_price": 192.92,
                    "exit_price": 194.60,
                    "exit_reason": "RSI2_OVERBOUGHT_EXIT",
                    "realized_pnl_usd": 6.72,
                    "realized_pnl_pct": 0.87,
                    "r_multiple_achieved": 0.14,
                },
            },
        ]

        with patch.dict(sys.modules, stub_mods):
            main_mod = importlib.import_module("main")
            with patch.object(main_mod.audit_agent, "get_trades_snapshot", return_value=fake_trades), patch.dict(
                main_mod.audit_agent.strategy_params,
                {"closed_trades_epoch_start": "2026-12-21T00:00:00+00:00", "virtual_portfolio_base": 5000.0},
                clear=False,
            ):
                ct = main_mod.closed_trades_view()
                pm = main_mod.compute_performance_metrics()

        self.assertEqual([t["ticker"] for t in ct], ["AMZN", "UPS", "FTNT"])
        self.assertEqual(pm["total_closed_trades"], 3)
        self.assertEqual(pm["net_realized_pnl_usd"], 21.41)
        self.assertEqual(pm["equity_curve"][0]["equity"], 4974.99)


if __name__ == "__main__":
    unittest.main()
