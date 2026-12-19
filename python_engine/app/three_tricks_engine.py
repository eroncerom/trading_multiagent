"""
Motor Cuantitativo Limpio: "Los 3 Trucos" + Comité de Admisión Pre-Entrada.

Diseño en 2 Capas Multi-Temporales (Solo Largos):
- Capa 1 (1D, caché 5 min): Tendencia sana (Precio > EMA20 > SMA50 > SMA200, +DI > -DI, sin desplome).
- Capa 2 (15m + 5m en vivo): VWAP de sesión, EMA20_15m, ATR_15m, Pullback a valor y Gatillo con volumen.
- Comité de Admisión (3 Especialistas con veto):
  1. Momento y Espacio Libre (sin sobrecompra ni techo pegado).
  2. Volumen y Divergencia (volumen comprador > volumen del retroceso).
  3. Empresa y Catalizador (vía ai_advisor estricto en pre-ejecución).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger("quant-engine.three-tricks")

# Caché en memoria para barras diarias (1D): TTL 300 segundos
_DAILY_CACHE_LOCK = threading.Lock()
_DAILY_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}
_DAILY_CACHE_TTL_SECONDS = 300.0


# =====================================================================
# INDICADORES PUROS (PANDAS / NUMPY, DETERMINISTAS Y SIN DEPENDENCIAS)
# =====================================================================

def compute_ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def compute_sma(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window=window, min_periods=window).mean()


def compute_atr(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()


def compute_rsi(close: pd.Series, window: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


def compute_stochastic(
    high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14, smooth: int = 4
) -> tuple[pd.Series, pd.Series]:
    low_min = low.rolling(window=window, min_periods=window).min()
    high_max = high.rolling(window=window, min_periods=window).max()
    denom = (high_max - low_min).replace(0.0, np.nan)
    k = (((close - low_min) / denom) * 100.0).fillna(50.0)
    d = k.rolling(window=smooth, min_periods=1).mean().fillna(50.0)
    return k, d


def compute_dmi(
    high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14
) -> tuple[pd.Series, pd.Series, pd.Series]:
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=high.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=high.index
    )
    atr = compute_atr(high, low, close, window=window).replace(0.0, np.nan)
    plus_di = 100.0 * (plus_dm.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean() / atr)
    minus_di = 100.0 * (minus_dm.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean() / atr)
    dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)).fillna(0.0)
    adx = dx.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean().fillna(20.0)
    return adx, plus_di.fillna(20.0), minus_di.fillna(20.0)


def compute_session_vwap(df_intraday: pd.DataFrame) -> float:
    """Calcula el VWAP institucional de la última sesión disponible en el DataFrame intradía."""
    if df_intraday is None or df_intraday.empty:
        return 0.0
    last_date = df_intraday.index[-1].date() if hasattr(df_intraday.index[-1], "date") else None
    session_df = df_intraday[df_intraday.index.date == last_date] if last_date is not None else df_intraday
    if session_df.empty:
        session_df = df_intraday.tail(26)
    typ = (session_df["High"] + session_df["Low"] + session_df["Close"]) / 3.0
    vol = session_df["Volume"].fillna(0.0)
    vol_sum = float(vol.sum())
    if vol_sum > 0:
        return float((typ * vol).sum() / vol_sum)
    return float(session_df["Close"].iloc[-1])


# =====================================================================
# DESCARGA MULTI-TEMPORAL EN 2 CAPAS (ALPACA DATA + FALLBACK YFINANCE)
# =====================================================================

def _normalize_ohlcv(df: pd.DataFrame, ticker: Optional[str] = None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        if ticker and ticker in out.columns.get_level_values(0):
            out = out[ticker]
        elif ticker and ticker in out.columns.get_level_values(-1):
            out.columns = out.columns.get_level_values(0)
        else:
            out.columns = out.columns.get_level_values(0)
    rename_map = {c: c.capitalize() for c in out.columns if isinstance(c, str) and c.lower() in ("open", "high", "low", "close", "volume")}
    if rename_map:
        out = out.rename(columns=rename_map)
    required = ["Open", "High", "Low", "Close"]
    if any(col not in out.columns for col in required):
        return pd.DataFrame()
    if "Volume" not in out.columns:
        out["Volume"] = 0.0
    return out.dropna(subset=required)


def get_cached_daily_batch(tickers: list[str], ttl_seconds: float = _DAILY_CACHE_TTL_SECONDS) -> dict[str, pd.DataFrame]:
    """
    Capa 1: Devuelve barras diarias (1Y, 1D) cacheadas durante 5 minutos por lote.
    Evita descargar 248 históricos diarios cada 10 segundos.
    """
    clean = [t.strip().upper() for t in tickers if t.strip()]
    now = time.monotonic()
    result: dict[str, pd.DataFrame] = {}
    missing: list[str] = []

    with _DAILY_CACHE_LOCK:
        for tk in clean:
            hit = _DAILY_CACHE.get(tk)
            if hit and (now - hit[0]) < ttl_seconds and not hit[1].empty:
                result[tk] = hit[1]
            else:
                missing.append(tk)

    if not missing:
        return result

    downloaded: dict[str, pd.DataFrame] = {}
    try:
        raw = yf.download(
            missing,
            period="1y",
            interval="1d",
            group_by="ticker",
            threads=True,
            progress=False,
        )
        for tk in missing:
            try:
                df_tk = _normalize_ohlcv(raw if len(missing) == 1 else raw[tk], tk)
                if not df_tk.empty:
                    downloaded[tk] = df_tk
            except Exception:
                continue
    except Exception as exc:
        logger.warning(f"[Layer1-1D] Error en descarga batch ({len(missing)} tickers): {exc}")
        for tk in missing:
            try:
                raw_single = yf.download(tk, period="1y", interval="1d", progress=False)
                df_tk = _normalize_ohlcv(raw_single, tk)
                if not df_tk.empty:
                    downloaded[tk] = df_tk
            except Exception:
                continue

    now_store = time.monotonic()
    with _DAILY_CACHE_LOCK:
        for tk, df_tk in downloaded.items():
            _DAILY_CACHE[tk] = (now_store, df_tk)
            result[tk] = df_tk

    return result


def _fetch_alpaca_intraday_batch(
    tickers: list[str], timeframe_str: str, lookback_days: int
) -> dict[str, pd.DataFrame]:
    """Consulta barras intradía en batch desde Alpaca Data API si hay credenciales."""
    api_key = os.getenv("ALPACA_API_KEY", "").strip()
    secret_key = os.getenv("ALPACA_SECRET_KEY", "").strip()
    if not api_key or not secret_key or "TU_API_KEY" in api_key.upper() or not tickers:
        return {}

    try:
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        if timeframe_str in ("1h", "60m"):
            tf = TimeFrame(1, getattr(TimeFrameUnit, "Hour", TimeFrameUnit.Minute))
        elif timeframe_str == "15m":
            tf = TimeFrame(15, TimeFrameUnit.Minute)
        else:
            tf = TimeFrame(5, TimeFrameUnit.Minute)
        client = StockHistoricalDataClient(api_key, secret_key)
        start_dt = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        pref = os.getenv("ALPACA_DATA_FEED", "iex").strip().lower()
        feeds_to_try = [DataFeed.SIP, DataFeed.IEX] if pref == "sip" else [DataFeed.IEX]

        # Alpaca usa punto en clases de acciones (p.ej. BRK.B) mientras yfinance usa guion (BRK-B)
        alpaca_to_orig = {tk.replace("-", "."): tk for tk in tickers}
        alpaca_syms = list(alpaca_to_orig.keys())

        bars = None
        last_exc: Optional[Exception] = None
        for feed_opt in feeds_to_try:
            try:
                req = StockBarsRequest(
                    symbol_or_symbols=alpaca_syms,
                    timeframe=tf,
                    start=start_dt,
                    feed=feed_opt,
                    adjustment=Adjustment.SPLIT,
                )
                bars = client.get_stock_bars(req)
                break
            except Exception as exc_feed:
                last_exc = exc_feed
                continue
        if bars is None:
            raise last_exc or RuntimeError("No se pudieron obtener barras de Alpaca Data API")

        df_all = bars.df
        if df_all is None or df_all.empty:
            return {}

        out: dict[str, pd.DataFrame] = {}
        if isinstance(df_all.index, pd.MultiIndex):
            lvl0 = set(df_all.index.get_level_values(0))
            for asym, orig_tk in alpaca_to_orig.items():
                if asym in lvl0:
                    sub = _normalize_ohlcv(df_all.loc[asym].copy())
                    if not sub.empty:
                        out[orig_tk] = sub
        elif len(alpaca_syms) == 1:
            sub = _normalize_ohlcv(df_all.copy())
            if not sub.empty:
                out[alpaca_to_orig[alpaca_syms[0]]] = sub
        return out
    except Exception as exc:
        logger.debug(f"[AlpacaData-{timeframe_str}] Fallback a yfinance: {exc}")
        return {}


def fetch_intraday_bars_batch(
    tickers: list[str], interval: str = "15m", period: str = "5d"
) -> dict[str, pd.DataFrame]:
    """
    Capa 2: Descarga barras intradía (15m o 5m) solo para los candidatos pre-filtrados.
    Prioriza Alpaca Data API (cero retraso / sin rate-limit) y hace fallback a yfinance.
    """
    clean = list(dict.fromkeys(t.strip().upper() for t in tickers if t.strip()))
    if not clean:
        return {}

    if interval in ("1h", "60m"):
        lookback = 20
    elif interval == "15m":
        lookback = 5
    else:
        lookback = 2
    result = _fetch_alpaca_intraday_batch(clean, interval, lookback)
    missing = [tk for tk in clean if tk not in result]

    if missing:
        try:
            raw = yf.download(
                missing,
                period=period,
                interval=interval,
                group_by="ticker",
                threads=True,
                progress=False,
            )
            for tk in missing:
                try:
                    df_tk = _normalize_ohlcv(raw if len(missing) == 1 else raw[tk], tk)
                    if not df_tk.empty:
                        result[tk] = df_tk
                except Exception:
                    continue
        except Exception as exc:
            logger.debug(f"[Layer2-{interval}] Error yfinance fallback: {exc}")

    return result


# =====================================================================
# CAPA 1: EVALUACIÓN DE ESTRUCTURA DIARIA (FILTRO MACRO DEL ACTIVO)
# =====================================================================

def evaluate_daily_structure(df_daily: pd.DataFrame) -> Optional[dict[str, Any]]:
    """
    Evalúa la salud diaria (1D) del activo.
    Devuelve métricas base y `daily_bullish_ok` para decidir si pasa al microscopio intradía.
    """
    df = _normalize_ohlcv(df_daily)
    if df.empty or len(df) < 55:
        return None

    close = df["Close"]
    high = df["High"]
    low = df["Low"]
    open_s = df["Open"]
    vol_s = df["Volume"]

    ema20 = compute_ema(close, 20)
    sma50 = compute_sma(close, 50)
    sma200_raw = compute_sma(close, 200)
    atr14 = compute_atr(high, low, close, 14)
    rsi14 = compute_rsi(close, 14)
    rsi2 = compute_rsi(close, 2)
    rsi5 = compute_rsi(close, 5)
    stoch_k, stoch_d = compute_stochastic(high, low, close, 14, 3)
    adx, plus_di, minus_di = compute_dmi(high, low, close, 14)

    c = float(close.iloc[-1])
    o = float(open_s.iloc[-1])
    h = float(high.iloc[-1])
    l = float(low.iloc[-1])
    prev_c = float(close.iloc[-2]) if len(close) >= 2 else c
    close_5d = float(close.iloc[-6]) if len(close) >= 6 else prev_c

    c_ema20 = float(ema20.iloc[-1]) if not pd.isna(ema20.iloc[-1]) else c
    prev_ema20_5d = float(ema20.iloc[-6]) if len(ema20) >= 6 and not pd.isna(ema20.iloc[-6]) else c_ema20
    ema20_slope_pct = ((c_ema20 - prev_ema20_5d) / prev_ema20_5d * 100.0) if prev_ema20_5d > 0 else 0.0

    c_sma50 = float(sma50.iloc[-1]) if not pd.isna(sma50.iloc[-1]) else c
    prev_sma50_5d = float(sma50.iloc[-6]) if len(sma50) >= 6 and not pd.isna(sma50.iloc[-6]) else c_sma50
    sma50_slope_pct = ((c_sma50 - prev_sma50_5d) / prev_sma50_5d * 100.0) if prev_sma50_5d > 0 else 0.0
    c_sma200 = float(sma200_raw.iloc[-1]) if not pd.isna(sma200_raw.iloc[-1]) else c_sma50
    prev_sma200_10d = (
        float(sma200_raw.iloc[-11])
        if len(sma200_raw) >= 11 and not pd.isna(sma200_raw.iloc[-11])
        else c_sma200
    )
    sma200_slope_pct = ((c_sma200 - prev_sma200_10d) / prev_sma200_10d * 100.0) if prev_sma200_10d > 0 else 0.0
    c_atr = float(atr14.iloc[-1]) if not pd.isna(atr14.iloc[-1]) else (c * 0.02)
    c_rsi = float(rsi14.iloc[-1])
    c_rsi2 = float(rsi2.iloc[-1])
    prev_rsi2 = float(rsi2.iloc[-2]) if len(rsi2) >= 2 else c_rsi2
    c_rsi5 = float(rsi5.iloc[-1])
    c_k = float(stoch_k.iloc[-1])
    prev_k = float(stoch_k.iloc[-2]) if len(stoch_k) >= 2 else c_k
    c_d = float(stoch_d.iloc[-1])
    c_adx = float(adx.iloc[-1])
    c_pdi = float(plus_di.iloc[-1])
    c_mdi = float(minus_di.iloc[-1])

    avg_vol20 = float(vol_s.rolling(20).mean().iloc[-1]) if len(vol_s) >= 20 else float(vol_s.mean())
    rvol_20 = (float(vol_s.iloc[-1]) / avg_vol20) if avg_vol20 > 0 else 1.0

    candle_range = max(0.0001, h - l)
    clv_1d = (c - l) / candle_range
    body_atr = (c - o) / c_atr if c_atr > 0 else 0.0
    ret_1d_pct = ((c - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
    ret_5d_pct = ((c - close_5d) / close_5d * 100.0) if close_5d > 0 else 0.0
    gap_1d_pct = ((o - prev_c) / prev_c * 100.0) if prev_c > 0 else 0.0
    intraday_from_open_pct = ((c - o) / o * 100.0) if o > 0 else 0.0

    falling_knife = bool(ret_1d_pct <= -3.0 or (ret_1d_pct <= -2.5 and body_atr <= -1.8))

    daily_swing_high_20 = float(high.iloc[-20:-1].max()) if len(high) >= 20 else float(high.max())
    daily_swing_high_6m = (
        float(high.iloc[-126:-1].max())
        if len(high) >= 126
        else (float(high.iloc[:-1].max()) if len(high) >= 2 else float(high.max()))
    )
    daily_pullback_low = float(low.iloc[-5:].min()) if len(low) >= 5 else float(low.min())
    recent_3d_low = float(low.iloc[-3:].min()) if len(low) >= 3 else l

    # Regla 1 (Tendencia 1D calibrada para no expulsar apoyos sanos en SMA50 o recuperaciones sobre SMA200):
    primary_uptrend = (
        c > c_sma200
        and c >= (c_sma50 * 0.97)
        and c_ema20 >= (c_sma50 * 0.985)
        and sma50_slope_pct >= -0.45
    )
    sma200_recovery_uptrend = (
        c > (c_sma200 * 1.01)
        and sma200_slope_pct >= -0.10
        and ema20_slope_pct >= 0.0
        and c >= (c_ema20 * 0.99)
    )
    daily_trend_ok = bool((primary_uptrend or sma200_recovery_uptrend) and not falling_knife)

    # Arquetipo 1 (Pullback Profundo Swing / Giro Estocástico en soporte):
    stoch_oversold_turn = bool((min(c_k, prev_k) <= 30.0) and (c_k >= c_d or c_k > prev_k))
    pullback_pb10_ok = bool(c_rsi2 <= 15.0 or c_rsi5 <= 30.0 or stoch_oversold_turn)

    # Arquetipo 2 (Pullback Dinámico a Zona de Valor EMA20 en Tendencia Fuerte, sin perseguir subidas verticales):
    had_recent_cooling = bool(
        c_rsi2 <= 38.0
        or c_rsi5 <= 46.0
        or (len(close) >= 4 and any(float(close.iloc[-i]) < float(open_s.iloc[-i]) for i in (1, 2, 3)))
    )
    touched_ema20_value = bool(
        recent_3d_low <= (c_ema20 + 0.75 * c_atr)
        and recent_3d_low >= (c_sma50 * 0.975)
        and c >= (c_ema20 * 0.988)
    )
    ema20_value_pullback_ok = bool(
        daily_trend_ok
        and c_ema20 >= c_sma50
        and ema20_slope_pct >= -0.25
        and touched_ema20_value
        and had_recent_cooling
        and c_rsi2 <= 42.0
        and c_rsi <= 65.0
    )
    daily_candidate_for_intraday = bool(daily_trend_ok and (pullback_pb10_ok or ema20_value_pullback_ok))

    if falling_knife or c < c_sma200:
        regime = "BEARISH_BREAKDOWN" if c > c_sma200 else "BEARISH_TREND"
    elif daily_trend_ok and (pullback_pb10_ok or ema20_value_pullback_ok):
        regime = "BULLISH_PULLBACK"
    elif daily_trend_ok:
        regime = "BULLISH_TREND"
    else:
        regime = "LATERAL_RANGE" if c_adx < 18.0 else "NEUTRAL"

    return {
        "price": round(c, 2),
        "open_1d": round(o, 2),
        "gap_1d_pct": round(gap_1d_pct, 2),
        "intraday_from_open_pct": round(intraday_from_open_pct, 2),
        "ema_20": round(c_ema20, 2),
        "ema20_slope_pct": round(ema20_slope_pct, 2),
        "sma_50": round(c_sma50, 2),
        "sma50_slope_pct": round(sma50_slope_pct, 2),
        "sma_200": round(c_sma200, 2),
        "sma200_slope_pct": round(sma200_slope_pct, 2),
        "atr_14": round(c_atr, 2),
        "rsi_14": round(c_rsi, 1),
        "rsi_2": round(c_rsi2, 1),
        "prev_rsi_2": round(prev_rsi2, 1),
        "rsi_5": round(c_rsi5, 1),
        "stoch_k": round(c_k, 2),
        "prev_stoch_k": round(prev_k, 2),
        "stoch_d": round(c_d, 2),
        "stoch_oversold_turn": stoch_oversold_turn,
        "adx": round(c_adx, 2),
        "plus_di": round(c_pdi, 1),
        "minus_di": round(c_mdi, 1),
        "di_spread": round(c_pdi - c_mdi, 1),
        "rvol_20": round(rvol_20, 2),
        "ret_1d_pct": round(ret_1d_pct, 2),
        "ret_5d_pct": round(ret_5d_pct, 2),
        "close_location_value": round(clv_1d, 2),
        "candle_body_atr": round(body_atr, 2),
        "falling_knife": falling_knife,
        "daily_swing_high_20": round(daily_swing_high_20, 2),
        "daily_swing_high_6m": round(daily_swing_high_6m, 2),
        "daily_pullback_low": round(daily_pullback_low, 2),
        "recent_3d_low": round(recent_3d_low, 2),
        "daily_trend_ok": daily_trend_ok,
        "pullback_pb10_ok": pullback_pb10_ok,
        "ema20_value_pullback_ok": ema20_value_pullback_ok,
        "daily_candidate_for_intraday": daily_candidate_for_intraday,
        "regime": regime,
    }


def compute_live_daily_rsi2(df_daily: pd.DataFrame, live_price: Optional[float] = None) -> Optional[float]:
    """Calcula el RSI(2) diario actualizado con el precio vivo intradía para el Guardián H4."""
    df = _normalize_ohlcv(df_daily)
    if df.empty or len(df) < 5:
        return None
    close = df["Close"].copy()
    if live_price is not None and live_price > 0:
        close = pd.concat([close, pd.Series([float(live_price)], index=[pd.Timestamp.utcnow()])])
    return round(float(compute_rsi(close, 2).iloc[-1]), 2)


# =====================================================================
# CAPA 2: LOS 3 TRUCOS INTRADÍA (15m + 5m) + COMITÉ DE ADMISIÓN
# =====================================================================

def extract_intraday_features(
    df_15m: pd.DataFrame,
    df_5m: Optional[pd.DataFrame] = None,
    now_utc: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """
    Extrae VWAP, EMA20_15m, ATR_15m, RSI_15m, señales de pullback, ignición y volumen.
    Disciplina de vela cerrada: si la última vela (`iloc[-1]`) sigue en formación respecto a `now_utc`,
    evalúa la anatomía y ruptura sobre la última vela CERRADA (`iloc[-2]`) y exige que el precio vivo
    (`iloc[-1]`) mantenga el nivel ganado.
    """
    d15 = _normalize_ohlcv(df_15m)
    if d15.empty or len(d15) < 22:
        return None

    close_15 = d15["Close"]
    high_15 = d15["High"]
    low_15 = d15["Low"]
    open_15 = d15["Open"]
    vol_15 = d15["Volume"]

    ema20_15 = compute_ema(close_15, 20)
    atr_15 = compute_atr(high_15, low_15, close_15, 14)
    rsi_15 = compute_rsi(close_15, 14)
    vwap = compute_session_vwap(d15)

    d_trig = _normalize_ohlcv(df_5m) if df_5m is not None else pd.DataFrame()
    if d_trig.empty or len(d_trig) < 12:
        d_trig = d15
        trigger_tf = "15m"
        bar_minutes = 15
    else:
        trigger_tf = "5m"
        bar_minutes = 5

    if len(d_trig) < 4:
        return None

    # Detectar si la última vela aún está abierta en tiempo real
    ref_now = now_utc or datetime.now(timezone.utc)
    last_ts = d_trig.index[-1]
    last_bar_is_forming = False
    try:
        ts_dt = pd.Timestamp(last_ts)
        if ts_dt.tzinfo is None:
            ts_dt = ts_dt.tz_localize("UTC")
        else:
            ts_dt = ts_dt.tz_convert("UTC")
        bar_close_dt = ts_dt.to_pydatetime() + timedelta(minutes=bar_minutes)
        last_bar_is_forming = bool(ref_now < bar_close_dt)
    except Exception:
        last_bar_is_forming = False

    trig_pos = -2 if (last_bar_is_forming and len(d_trig) >= 4) else -1
    prev_pos = trig_pos - 1

    t_close = d_trig["Close"]
    t_high = d_trig["High"]
    t_low = d_trig["Low"]
    t_open = d_trig["Open"]
    t_vol = d_trig["Volume"]

    live_px = float(t_close.iloc[-1])
    trig_close = float(t_close.iloc[trig_pos])
    trig_open = float(t_open.iloc[trig_pos])
    trig_high = float(t_high.iloc[trig_pos])
    trig_low = float(t_low.iloc[trig_pos])
    prev_high = float(t_high.iloc[prev_pos])

    c_ema20_15 = float(ema20_15.iloc[-1])
    prev_ema20_15 = float(ema20_15.iloc[-4]) if len(ema20_15) >= 4 else c_ema20_15
    ema20_15_slope_pct = ((c_ema20_15 - prev_ema20_15) / prev_ema20_15 * 100.0) if prev_ema20_15 > 0 else 0.0
    c_atr_15 = float(atr_15.iloc[-1]) if not pd.isna(atr_15.iloc[-1]) and float(atr_15.iloc[-1]) > 0 else (live_px * 0.006)
    c_rsi_15 = float(rsi_15.iloc[-1])

    # Anatomía de la vela gatillo CERRADA inmediata
    rng = max(0.0001, trig_high - trig_low)
    clv = (trig_close - trig_low) / rng
    upper_wick_ratio = (trig_high - max(trig_open, trig_close)) / rng

    # RVOL respecto a la MEDIANA de las 20 velas cerradas previas (inmune al pico de apertura 09:30 ET en Alpaca IEX)
    vol_end = len(t_vol) + trig_pos  # índice exclusivo previo a trig_pos
    vol_start = max(0, vol_end - 20)
    hist_vols = t_vol.iloc[vol_start:vol_end]
    if len(hist_vols) >= 3:
        ref_t_vol = float(hist_vols.median())
        if ref_t_vol <= 0:
            ref_t_vol = float(hist_vols.mean())
    else:
        ref_t_vol = float(t_vol.median()) if len(t_vol) > 0 else 0.0
    curr_t_vol = float(t_vol.iloc[trig_pos])
    rvol_intraday = (curr_t_vol / ref_t_vol) if ref_t_vol > 0 else 1.0

    # Ventana de persistencia de 3 velas cerradas (evita perder la entrada si rompió hace 15-30 min y consolida sobre VWAP)
    recent_ignition_active = False
    ignition_bars_ago: Optional[int] = None
    ignition_rvol = rvol_intraday
    ignition_clv = clv
    ignition_wick = upper_wick_ratio
    ignition_vol = curr_t_vol

    closed_end_idx = len(d_trig) + trig_pos  # índice positivo de trig_pos
    for k in (0, 1, 2):
        cand_idx = closed_end_idx - k
        if cand_idx < 1:
            break
        c_k = float(t_close.iloc[cand_idx])
        o_k = float(t_open.iloc[cand_idx])
        h_k = float(t_high.iloc[cand_idx])
        l_k = float(t_low.iloc[cand_idx])
        prev_h_k = float(t_high.iloc[cand_idx - 1])
        rng_k = max(0.0001, h_k - l_k)
        clv_k = (c_k - l_k) / rng_k
        wick_k = (h_k - max(o_k, c_k)) / rng_k
        if not (c_k > o_k and c_k > prev_h_k and c_k >= (vwap * 0.998) and clv_k >= 0.48 and wick_k <= 0.45):
            continue
        # Verificar que ninguna vela cerrada posterior (entre cand_idx+1 y closed_end_idx) anuló la ruptura
        held_after = True
        body_k = max(0.0001, c_k - o_k)
        for m_idx in range(cand_idx + 1, closed_end_idx + 1):
            c_m = float(t_close.iloc[m_idx])
            o_m = float(t_open.iloc[m_idx])
            if c_m < o_k or c_m < (vwap * 0.998) or (c_m < o_m and (o_m - c_m) > (0.65 * body_k)):
                held_after = False
                break
        if held_after and live_px >= o_k and live_px >= (vwap * 0.998):
            v_start_k = max(0, cand_idx - 20)
            h_vols_k = t_vol.iloc[v_start_k:cand_idx]
            ref_v_k = float(h_vols_k.median()) if len(h_vols_k) >= 3 else ref_t_vol
            if ref_v_k <= 0 and len(h_vols_k) > 0:
                ref_v_k = float(h_vols_k.mean())
            vol_k = float(t_vol.iloc[cand_idx])
            rvol_k = (vol_k / ref_v_k) if ref_v_k > 0 else 1.0
            recent_ignition_active = True
            ignition_bars_ago = k
            ignition_rvol = round(rvol_k, 2)
            ignition_clv = round(clv_k, 2)
            ignition_wick = round(wick_k, 2)
            ignition_vol = vol_k
            break

    # Detección de sobreextensión vertical (3+ velas verdes grandes seguidas sin descanso)
    end_idx = len(d_trig) + trig_pos + 1
    recent_3_green = (
        end_idx >= 4
        and all(float(t_close.iloc[end_idx - i]) > float(t_open.iloc[end_idx - i]) for i in (1, 2, 3))
        and ((float(t_close.iloc[end_idx - 1]) - float(t_open.iloc[end_idx - 3])) > (1.8 * c_atr_15))
    )
    dist_from_ema20_atr = (live_px - c_ema20_15) / max(0.0001, c_atr_15)

    # Pullback en las últimas 1-4 velas previas a la vela gatillo cerrada
    pb_end = len(d_trig) + trig_pos
    pb_start = max(0, pb_end - 4)
    recent_window = d_trig.iloc[pb_start:pb_end]
    pullback_low = float(min(trig_low, recent_window["Low"].min())) if not recent_window.empty else trig_low
    value_zone_ceiling = max(vwap, c_ema20_15) + (0.50 * c_atr_15)
    value_zone_floor = min(vwap, c_ema20_15) - (0.60 * c_atr_15)
    touched_value_zone = bool(
        not recent_window.empty
        and (float(recent_window["Low"].min()) <= value_zone_ceiling)
        and (float(recent_window["Low"].min()) >= value_zone_floor)
    )

    # Volumen en velas rojas del descanso vs volumen de impulso/gatillo
    pullback_reds = recent_window[recent_window["Close"] < recent_window["Open"]] if not recent_window.empty else pd.DataFrame()
    avg_red_pb_vol = float(pullback_reds["Volume"].mean()) if not pullback_reds.empty else 0.0
    imp_start = max(0, pb_end - 11)
    green_impulse = d_trig.iloc[imp_start:pb_end]
    green_impulse = green_impulse[green_impulse["Close"] > green_impulse["Open"]]
    avg_green_imp_vol = float(green_impulse["Volume"].mean()) if not green_impulse.empty else curr_t_vol

    # Resistencia intradía inmediata (máximo previo excluyendo la vela gatillo/actual)
    intra_end = len(high_15) - (2 if last_bar_is_forming and len(high_15) >= 3 else 1)
    intra_start = max(0, intra_end - 24)
    intra_swing_high = float(high_15.iloc[intra_start:intra_end].max()) if intra_end > intra_start else float(high_15.max())

    # Si la vela actual sigue formándose, el precio vivo no puede haber perdido el cierre/apertura de confirmación
    live_holding_breakout = bool(not last_bar_is_forming or (live_px >= trig_open and live_px >= vwap))

    return {
        "trigger_timeframe": trigger_tf,
        "evaluated_closed_candle": True,
        "last_bar_forming": last_bar_is_forming,
        "live_holding_breakout": live_holding_breakout,
        "price": round(live_px, 2),
        "trigger_close": round(trig_close, 2),
        "vwap": round(vwap, 2),
        "ema20_15m": round(c_ema20_15, 2),
        "ema20_15m_slope_pct": round(ema20_15_slope_pct, 3),
        "atr_15m": round(c_atr_15, 4),
        "rsi_15m": round(c_rsi_15, 1),
        "prev_high": round(prev_high, 2),
        "pullback_low": round(pullback_low, 2),
        "intraday_swing_high": round(intra_swing_high, 2),
        "clv": round(clv, 2),
        "upper_wick_ratio": round(upper_wick_ratio, 2),
        "candle_green": bool(trig_close > trig_open),
        "breaks_prev_high": bool(trig_close > prev_high),
        "recent_ignition_active": recent_ignition_active,
        "ignition_bars_ago": ignition_bars_ago,
        "ignition_rvol": ignition_rvol,
        "ignition_clv": ignition_clv,
        "ignition_wick": ignition_wick,
        "ignition_vol": ignition_vol,
        "rvol_intraday": round(rvol_intraday, 2),
        "dist_from_ema20_atr": round(dist_from_ema20_atr, 2),
        "recent_3_green_vertical": bool(recent_3_green),
        "touched_value_zone": touched_value_zone,
        "curr_vol": curr_t_vol,
        "avg_red_pb_vol": avg_red_pb_vol,
        "avg_green_imp_vol": avg_green_imp_vol,
    }


def evaluate_three_tricks(
    daily: dict[str, Any],
    intraday: Optional[dict[str, Any]],
    params: dict[str, Any],
) -> dict[str, Any]:
    """
    Evalúa el Motor Swing Pullback H4 (3 Reglas Ortogonales):
    1. Regla 1 (Tendencia 1D): Close > SMA200_1D, EMA20_1D > SMA50_1D y retorno 1D > -3.0%.
    2. Regla 2 (Pullback Profundo PB10): RSI(2)_1D <= 10.0 o RSI(5)_1D <= 25.0.
    3. Regla 3 (Giro Intradía 15m): Vela 15m verde (Close > Open), Close >= VWAP y Close > High_15m previo.
    """
    rsi2_max = float(params.get("rsi2_pullback_max", 15.0))
    rsi5_max = float(params.get("rsi5_pullback_max", 30.0))
    max_entry_drop_pct = float(params.get("swing_max_entry_drop_pct", -2.2))
    min_intraday_rvol = float(params.get("min_intraday_trigger_rvol", 0.70))
    min_trigger_clv = float(params.get("min_intraday_trigger_clv", 0.48))
    max_upper_wick = float(params.get("max_intraday_upper_wick_ratio", 0.45))

    # --- REGLA 1: TENDENCIA ALCISTA DIARIA (sin desplome ni trampa de gap bajista no recuperado) ---
    ret_1d_val = float(daily.get("ret_1d_pct", 0.0))
    gap_1d_val = float(daily.get("gap_1d_pct", 0.0))
    open_1d_val = float(daily.get("open_1d", daily.get("price", 0.0)))
    live_px = float(intraday["price"]) if intraday else float(daily.get("price", 0.0))
    ema20_15_val = float(intraday.get("ema20_15m") or live_px) if intraday else live_px

    # Si el día abrió con hueco bajista significativo (<= -0.75%, como SPGI el 17/11),
    # prohibir comprar mientras la vela diaria siga roja bajo la apertura (gap-and-go bajista):
    # exigir que los compradores recuperen al menos el precio de apertura del día (live_px >= open_1d_val).
    gap_trap_active = bool(
        intraday is not None
        and gap_1d_val <= -0.75
        and live_px < open_1d_val
    )
    trick1_tide = bool(
        daily.get("daily_trend_ok", False)
        and ret_1d_val > max_entry_drop_pct
        and not gap_trap_active
    )

    # --- REGLA 2: PULLBACK PROFUNDO (ARQUETIPO 1) O PULLBACK A VALOR EMA20 (ARQUETIPO 2) ---
    rsi2_val = float(daily.get("rsi_2", 50.0))
    rsi5_val = float(daily.get("rsi_5", 50.0))
    stoch_turn_ok = bool(daily.get("stoch_oversold_turn", False))
    deep_pullback_ok = bool(rsi2_val <= rsi2_max or rsi5_val <= rsi5_max or stoch_turn_ok)
    ema20_pullback_ok = bool(
        params.get("enable_ema20_value_pullback", True)
        and daily.get("ema20_value_pullback_ok", False)
    )
    trick2_value = bool(deep_pullback_ok or ema20_pullback_ok)

    # --- REGLA 3: GIRO INTRADÍA EN VELA CERRADA (VENTANA PERSISTENTE 1-3 VELAS) + VOLUMEN MEDIANA + ANATOMÍA ---
    trig_close = float(intraday.get("trigger_close", live_px)) if intraday else 0.0
    vwap_val = float(intraday.get("vwap", 0.0)) if intraday else 0.0
    above_vwap = bool(intraday and live_px >= vwap_val and trig_close >= (vwap_val * 0.998))
    candle_green = bool(intraday and intraday.get("candle_green", False))
    breaks_prev_high = bool(intraday and intraday.get("breaks_prev_high", False))
    ign_ago = intraday.get("ignition_bars_ago") if intraday else None
    persistent_breakout = bool(
        intraday
        and intraday.get("recent_ignition_active", False)
        and ign_ago in (1, 2)
    )
    breakout_confirmed = bool((candle_green and breaks_prev_high) or persistent_breakout)
    holding_breakout = bool(intraday and intraday.get("live_holding_breakout", True))

    if persistent_breakout:
        rvol_intra = float(intraday.get("ignition_rvol", intraday.get("rvol_intraday", 1.0)))
        curr_vol = float(intraday.get("ignition_vol", intraday.get("curr_vol", 0.0)))
        clv_intra = float(intraday.get("ignition_clv", intraday.get("clv", 0.5)))
        wick_intra = float(intraday.get("ignition_wick", intraday.get("upper_wick_ratio", 0.0)))
    else:
        rvol_intra = float(intraday.get("rvol_intraday", 1.0)) if intraday else 0.0
        curr_vol = float(intraday.get("curr_vol", 0.0)) if intraday else 0.0
        clv_intra = float(intraday.get("clv", 0.5)) if intraday else 0.0
        wick_intra = float(intraday.get("upper_wick_ratio", 0.0)) if intraday else 1.0

    avg_red_vol = float(intraday.get("avg_red_pb_vol", 0.0)) if intraday else 0.0
    volume_ok = bool(
        intraday
        and rvol_intra >= min_intraday_rvol
        and (avg_red_vol <= 0 or curr_vol >= (avg_red_vol * 0.85) or rvol_intra >= 1.10)
    )

    overextended_intra = bool(
        intraday
        and (
            intraday.get("recent_3_green_vertical", False)
            or float(intraday.get("dist_from_ema20_atr", 0.0)) > 2.0
        )
    )
    buried_under_ema = bool(
        intraday
        and live_px < (ema20_15_val * 0.994)
        and float(intraday.get("dist_from_ema20_atr", 0.0)) < -1.25
    )
    anatomy_ok = bool(
        intraday
        and clv_intra >= min_trigger_clv
        and wick_intra <= max_upper_wick
        and not overextended_intra
        and not buried_under_ema
    )

    trick3_ignition = bool(
        above_vwap
        and breakout_confirmed
        and holding_breakout
        and volume_ok
        and anatomy_ok
    )

    signal_triggered = bool(trick1_tide and trick2_value and trick3_ignition)

    # Puntuación transparente 0-100: cuando dispara, prioriza sobreventa/calidad del setup
    if signal_triggered:
        if deep_pullback_ok:
            score = int(max(78, min(99, round(100.0 - min(rsi2_val, 22.0)))))
        else:
            score = int(max(76, min(94, round(92.0 - max(0.0, rsi2_val - 15.0) * 0.4))))
    else:
        score = 0
        if trick1_tide:
            score += 35
        if trick2_value:
            score += 30
        if above_vwap:
            score += 10
        if candle_green and breaks_prev_high:
            score += 15
        if daily.get("falling_knife"):
            score = max(0, score - 40)

    block_reason: Optional[str] = None
    if daily.get("falling_knife"):
        block_reason = f"Escudo Anti-Desplome: caída diaria {daily['ret_1d_pct']:+.2f}% o vela de liquidación."
    elif gap_trap_active:
        block_reason = (
            f"Escudo Anti-Gap Bajista ({gap_1d_val:+.2f}%): precio ${live_px:.2f} aún bajo Open 1D "
            f"${open_1d_val:.2f} (vela diaria en continuación bajista)."
        )
    elif daily.get("daily_trend_ok", False) and ret_1d_val <= max_entry_drop_pct:
        block_reason = (
            f"Regla 1 (Swing 1D): caída diaria {ret_1d_val:+.2f}% supera el umbral de entrada "
            f"({max_entry_drop_pct:+.1f}%)."
        )
    elif not trick1_tide:
        block_reason = "Regla 1 (Tendencia 1D): requiere Close > SMA200, respetar SMA50 ascendente y EMA20 > SMA50."
    elif not trick2_value:
        block_reason = (
            f"Regla 2 (Pullback / Zona de Valor EMA20): RSI(2)_1D={rsi2_val:.1f} (> {rsi2_max:.0f}), "
            f"RSI(5)_1D={rsi5_val:.1f} (> {rsi5_max:.0f}) y sin apoyo reciente en EMA20/soporte."
        )
    elif not intraday:
        block_reason = "Sin velas intradía (15m) disponibles para validar el giro cerrado."
    elif not above_vwap:
        block_reason = f"Regla 3 (Giro 15m): precio ${live_px:.2f} bajo VWAP ${vwap_val:.2f}."
    elif not (breakout_confirmed and holding_breakout):
        block_reason = (
            f"Regla 3 (Vela Cerrada {intraday['trigger_timeframe']}): esperando cierre verde rompiendo High previo "
            f"(Verde={candle_green}, RompeHigh={breaks_prev_high}, Persistente={persistent_breakout}, Mantiene={holding_breakout})."
        )
    elif not volume_ok:
        block_reason = (
            f"Regla 3 (Volumen insuficiente): RVOL intradía {rvol_intra:.2f}x (< {min_intraday_rvol:.2f}x mínimo)."
        )
    elif not trick3_ignition:
        block_reason = (
            f"Regla 3 (Anatomía / Estructura intradía): CLV={clv_intra:.2f}, MechaSup={wick_intra:.2f}, "
            f"Sobreext={overextended_intra}, BajoEMA20={buried_under_ema}."
        )

    criteria = [
        {
            "label": "Regla 1 · Tendencia Alcista 1D (SMA200 + EMA20>SMA50)",
            "passed": trick1_tide,
            "detail": (
                f"Precio ${daily['price']:.2f} | EMA20 ${daily['ema_20']:.2f} vs SMA50 ${daily['sma_50']:.2f} "
                f"| SMA200 ${daily['sma_200']:.2f} | Ret1D {daily['ret_1d_pct']:+.2f}%"
            ),
        },
        {
            "label": f"Regla 2 · Pullback Swing o Apoyo en EMA20 (RSI2 <= {rsi2_max:.0f} / EMA20 Valor)",
            "passed": trick2_value,
            "detail": (
                f"RSI(2)_1D: {rsi2_val:.1f} · RSI(5)_1D: {rsi5_val:.1f}"
                + (" · Apoyo EMA20 OK" if ema20_pullback_ok and not deep_pullback_ok else "")
            ),
        },
        {
            "label": "Regla 3 · Giro Intradía 15m (Verde + >= VWAP + Rompe High[t-1])",
            "passed": trick3_ignition,
            "detail": (
                f"TF {intraday['trigger_timeframe']} · Precio ${intraday['price']:.2f} vs VWAP ${intraday['vwap']:.2f} "
                f"· Verde={'Sí' if candle_green else 'No'} · RompeHigh={'Sí' if breaks_prev_high else 'No'}"
                if intraday
                else "Esperando velas 15m"
            ),
        },
    ]

    archetype_code = (
        ("SWING_PULLBACK_H4" if deep_pullback_ok else "EMA20_VALUE_PULLBACK")
        if signal_triggered
        else "NONE"
    )
    if signal_triggered:
        arch_txt = "pullback profundo" if deep_pullback_ok else "apoyo dinámico en EMA20"
        expert_summary = (
            f"Setup Swing APROBADO ({intraday['trigger_timeframe']}): Tendencia 1D alcista, "
            f"{arch_txt} (RSI2={rsi2_val:.1f}) y giro sobre VWAP ${intraday['vwap']:.2f}."
        )
    else:
        expert_summary = block_reason or "En vigilancia de pullback o ruptura."

    return {
        "signal_triggered": signal_triggered,
        "setup_archetype": archetype_code,
        "quant_score": score,
        "short_term_bias": (
            "LONG_CONVICTION"
            if signal_triggered
            else ("SHORT_PRESSURE" if daily.get("falling_knife") or "BEARISH" in daily.get("regime", "") else "PULLBACK_WATCH")
        ),
        "block_reason": block_reason,
        "expert_summary": expert_summary,
        "expert_criteria": criteria,
        "committee_pre_trade": {
            "momento_subagent": "APPROVE" if trick2_value else "REJECT",
            "volumen_subagent": "APPROVE" if trick3_ignition else "REJECT",
            "empresa_subagent": "PENDING_AI",
        },
    }
