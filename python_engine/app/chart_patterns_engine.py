"""
Motor Determinista de Análisis Técnico Chartista (100% pandas/numpy, sin coste LLM).

Cubre los 5 bloques clásicos del Análisis Técnico sobre velas diarias (1D) y confirmación horaria (1H):
1. Estructura de Tendencia (Teoría de Dow): Impulsos y correcciones (Máximos/Mínimos Crecientes HH/HL = Alcista,
   Máximos/Mínimos Decrecientes LH/LL o rotura de soporte = Bajista, y Canal/Rango Horizontal = Lateral).
2. Soportes y Resistencias Estáticos + Polaridad: Zonas clave por agrupación multi-toque de pivotes históricos
   (detectando también resistencias superadas que pasan a actuar como soporte).
3. Figuras Bajistas de Cambio / Veto de Compra: Hombro-Cabeza-Hombro (HCH bajista), Doble/Triple Techo y
   Triángulo Descendente / Cuña Ascendente rota.
4. Figuras Alcistas de Cambio y Continuación: HCH Invertido, Doble/Triple Suelo, Ruptura de Rango,
   Bandera Alcista / Cuña Descendente (Bull Flag / Falling Wedge) y Triángulo Ascendente.
5. Patrones de Velas Japonesas (1D y 1H): Martillo (Hammer), Envolvente Alcista/Bajista (Engulfing),
   Pauta Penetrante (Piercing), Estrella del Amanecer/Atardecer (Morning/Evening Star), Estrella Fugaz (Shooting Star)
   y Cubierta de Nube Oscura (Dark Cloud Cover).
"""
from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd

from three_tricks_engine import compute_ema, compute_rsi

DEFAULT_PATTERN_CONFIG: dict[str, Any] = {
    "pivot_window": 3,
    "min_pattern_bars": 15,
    "max_pattern_bars": 120,
    "max_bottom_diff_pct": 0.025,       # <= 2.5% diferencia entre suelos
    "min_bottom_rebound_pct": 0.05,     # >= 5.0% rebote intermedio hacia neckline
    "max_shoulder_diff_pct": 0.03,      # <= 3.0% diferencia entre hombro izq y der
    "min_head_depth_pct": 0.05,         # cabeza >= 5.0% por debajo de hombros
    "max_neckline_slope_pct": 0.15,     # evita necklines distorsionadas
    "breakout_confirm_pct": 0.01,       # cierre >= +1.0% sobre neckline
    "breakout_recency_bars": 5,         # ruptura ocurrida en las últimas 5 sesiones
    "min_breakout_rvol": 1.30,          # volumen >= 1.3x media 20 sesiones
    "watchlist_proximity_pct": 0.04,    # a <= 4% por debajo de neckline -> FORMING
    "range_min_bars": 15,
    "range_max_bars": 60,
    "range_max_height_pct": 0.12,       # caja lateral estrecha <= 12%
}


def _merge_cfg(params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    cfg = dict(DEFAULT_PATTERN_CONFIG)
    if params:
        for k in DEFAULT_PATTERN_CONFIG:
            if k in params and params[k] is not None:
                cfg[k] = params[k]
    return cfg


def _clean_ohlcv(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = out.columns.get_level_values(0)
    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in out.columns for c in required):
        return pd.DataFrame()
    out = out[required].apply(pd.to_numeric, errors="coerce").dropna()
    return out


def find_swing_pivots(
    high: np.ndarray,
    low: np.ndarray,
    window: int = 3,
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Identifica pivotes locales (Swing Highs y Swing Lows) sin mirar al futuro más allá de `window`."""
    n = len(high)
    swing_highs: list[tuple[int, float]] = []
    swing_lows: list[tuple[int, float]] = []
    if n < (2 * window + 1):
        return swing_highs, swing_lows

    for i in range(window, n - window):
        h_slice = high[i - window : i + window + 1]
        l_slice = low[i - window : i + window + 1]
        if high[i] == np.max(h_slice) and np.sum(h_slice == high[i]) == 1:
            swing_highs.append((i, float(high[i])))
        elif high[i] == np.max(h_slice) and high[i] > high[i - 1]:
            swing_highs.append((i, float(high[i])))

        if low[i] == np.min(l_slice) and np.sum(l_slice == low[i]) == 1:
            swing_lows.append((i, float(low[i])))
        elif low[i] == np.min(l_slice) and low[i] < low[i - 1]:
            swing_lows.append((i, float(low[i])))

    return swing_highs, swing_lows


def _compute_recent_rvol(volume: np.ndarray, idx: int, lookback: int = 20) -> float:
    start = max(0, idx - lookback)
    if idx <= start:
        return 1.0
    avg_vol = float(np.mean(volume[start:idx]))
    if avg_vol <= 0:
        return 1.0
    return float(volume[idx] / avg_vol)


def _evaluate_breakout_status(
    closes: np.ndarray,
    volumes: np.ndarray,
    neckline_fn,
    start_check_idx: int,
    cfg: dict[str, Any],
) -> tuple[str, float, Optional[int], str]:
    """
    Evalúa si el precio ha confirmado ruptura defensiva sobre la neckline o está en formación.
    Devuelve (status, breakout_rvol, breakout_bar_idx, detail).
    """
    n = len(closes)
    last_idx = n - 1
    curr_close = float(closes[last_idx])
    neck_now = float(neckline_fn(last_idx))
    confirm_pct = float(cfg["breakout_confirm_pct"])
    min_rvol = float(cfg["min_breakout_rvol"])
    recency = int(cfg["breakout_recency_bars"])
    prox_pct = float(cfg["watchlist_proximity_pct"])

    # Buscar si la ruptura ocurrió en las últimas `recency` sesiones
    search_from = max(start_check_idx + 1, n - recency)
    breakout_idx: Optional[int] = None
    best_rvol = _compute_recent_rvol(volumes, last_idx)

    for i in range(search_from, n):
        neck_i = float(neckline_fn(i))
        prev_close = float(closes[i - 1]) if i > 0 else float(closes[i])
        prev_neck = float(neckline_fn(i - 1)) if i > 0 else neck_i
        if closes[i] >= neck_i * (1.0 + confirm_pct) and prev_close < prev_neck * (1.0 + confirm_pct):
            breakout_idx = i
            best_rvol = max(best_rvol, _compute_recent_rvol(volumes, i))

    # También contemplar si hoy cerró claramente por encima y ayer estaba por debajo de la neckline
    if breakout_idx is None and curr_close >= neck_now * (1.0 + confirm_pct):
        # Verificar que no lleva ya > recency barras muy por encima (ruptura vieja)
        pre_window_start = max(start_check_idx, n - recency - 1)
        was_below_recently = any(
            closes[j] < float(neckline_fn(j)) * (1.0 + confirm_pct)
            for j in range(pre_window_start, last_idx)
        )
        if was_below_recently:
            breakout_idx = last_idx
            best_rvol = _compute_recent_rvol(volumes, last_idx)

    if breakout_idx is not None and curr_close >= neck_now * (1.0 + confirm_pct * 0.5):
        if best_rvol >= min_rvol:
            return (
                "CONFIRMED",
                round(best_rvol, 2),
                breakout_idx,
                f"Ruptura confirmada sobre neckline ${neck_now:.2f} con RVOL {best_rvol:.2f}x.",
            )
        return (
            "FORMING",
            round(best_rvol, 2),
            breakout_idx,
            f"Ruptura de neckline ${neck_now:.2f} sin volumen suficiente (RVOL {best_rvol:.2f}x < {min_rvol:.2f}x).",
        )

    if neck_now * (1.0 - prox_pct) <= curr_close < neck_now * (1.0 + confirm_pct):
        dist_pct = ((neck_now - curr_close) / max(0.01, neck_now)) * 100.0
        return (
            "FORMING",
            round(best_rvol, 2),
            None,
            f"En formación: precio ${curr_close:.2f} a {dist_pct:.1f}% de la neckline ${neck_now:.2f}.",
        )

    return "NONE", round(best_rvol, 2), None, ""


def detect_inverse_head_and_shoulders(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Detecta Hombro-Cabeza-Hombro Invertido (HCHi) alcista con tolerancias defensivas."""
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    max_bars = int(cfg["max_pattern_bars"])
    min_bars = int(cfg["min_pattern_bars"])
    if df.empty or len(df) < min_bars + 10:
        return None

    sub = df.tail(max_bars + 25).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    volumes = sub["Volume"].to_numpy(dtype=float)

    _, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    if len(swing_lows) < 3:
        return None

    max_sh_diff = float(cfg["max_shoulder_diff_pct"])
    min_head_depth = float(cfg["min_head_depth_pct"])
    max_neck_slope = float(cfg["max_neckline_slope_pct"])
    min_rebound = float(cfg["min_bottom_rebound_pct"])

    best_match: Optional[dict[str, Any]] = None
    best_rank = (-1, -1.0)

    # Evaluar combinaciones recientes (LS, Head, RS)
    recent_lows = swing_lows[-10:]
    m = len(recent_lows)
    for k in range(m - 1, 1, -1):
        rs_idx, rs_px = recent_lows[k]
        # El hombro derecho no puede ser demasiado antiguo
        if (len(sub) - 1 - rs_idx) > 25:
            continue
        for j in range(k - 1, 0, -1):
            head_idx, head_px = recent_lows[j]
            if head_px >= rs_px * (1.0 - min_head_depth):
                continue
            for i in range(j - 1, -1, -1):
                ls_idx, ls_px = recent_lows[i]
                span = rs_idx - ls_idx
                if span < min_bars or span > max_bars:
                    continue
                if head_px >= ls_px * (1.0 - min_head_depth):
                    continue
                sh_diff = abs(ls_px - rs_px) / max(0.01, min(ls_px, rs_px))
                if sh_diff > max_sh_diff:
                    continue

                # Picos que forman la neckline entre LS-Head y Head-RS
                if head_idx <= ls_idx + 1 or rs_idx <= head_idx + 1:
                    continue
                p1_rel = int(np.argmax(highs[ls_idx : head_idx + 1]))
                p1_idx = ls_idx + p1_rel
                p1_px = float(highs[p1_idx])

                p2_rel = int(np.argmax(highs[head_idx : rs_idx + 1]))
                p2_idx = head_idx + p2_rel
                p2_px = float(highs[p2_idx])

                if p2_idx <= p1_idx or (p2_idx - p1_idx) < 4:
                    continue
                # Ambos picos de la neckline deben superar claramente a sus hombros adyacentes
                if p1_px < ls_px * 1.015 or p2_px < rs_px * 1.015:
                    continue
                neck_slope_pct = abs(p2_px - p1_px) / max(0.01, p1_px)
                if neck_slope_pct > max_neck_slope:
                    continue

                slope_per_bar = (p2_px - p1_px) / float(p2_idx - p1_idx)
                # Acotar pendiente por barra (máx 0.4%/sesión) para evitar que la extrapolación hunda la neckline bajo los hombros
                if abs(slope_per_bar) / max(0.01, p1_px) > 0.004:
                    continue

                def _neck_at(bar_i: int, _p1_idx=p1_idx, _p1_px=p1_px, _s=slope_per_bar) -> float:
                    return _p1_px + _s * (bar_i - _p1_idx)

                neck_head = _neck_at(head_idx)
                neck_now = _neck_at(len(sub) - 1)
                if neck_now < min(ls_px, rs_px):
                    continue
                height = neck_head - head_px
                if height <= 0 or (height / max(0.01, head_px)) < min_rebound:
                    continue

                status, rvol, brk_idx, detail = _evaluate_breakout_status(
                    closes, volumes, _neck_at, rs_idx, cfg
                )
                if status == "NONE":
                    continue

                target_px = round(neck_now + height, 2)
                invalidation_px = round(rs_px * 0.99, 2)

                # Confianza 0-100 basada en simetría, profundidad de cabeza y volumen
                symmetry_score = max(0.0, 1.0 - (sh_diff / max_sh_diff)) * 30.0
                depth_score = min(1.0, ((min(ls_px, rs_px) - head_px) / head_px) / 0.12) * 25.0
                vol_score = min(1.0, rvol / float(cfg["min_breakout_rvol"])) * 25.0
                status_bonus = 20.0 if status == "CONFIRMED" else 5.0
                confidence = int(round(min(99.0, symmetry_score + depth_score + vol_score + status_bonus)))

                rank = (2 if status == "CONFIRMED" else 1, float(confidence))
                if rank > best_rank:
                    best_rank = rank
                    best_match = {
                        "pattern": "INVERSE_HEAD_AND_SHOULDERS",
                        "label": "Hombro-Cabeza-Hombro Invertido",
                        "status": status,
                        "confidence": confidence,
                        "neckline": round(neck_now, 2),
                        "projected_target": target_px,
                        "invalidation_price": invalidation_px,
                        "pattern_height_pct": round((height / max(0.01, head_px)) * 100.0, 2),
                        "span_bars": int(span),
                        "shoulder_diff_pct": round(sh_diff * 100.0, 2),
                        "breakout_rvol": rvol,
                        "breakout_bar_ago": (len(sub) - 1 - brk_idx) if brk_idx is not None else None,
                        "pivots": {
                            "left_shoulder": round(ls_px, 2),
                            "head": round(head_px, 2),
                            "right_shoulder": round(rs_px, 2),
                        },
                        "detail": detail,
                    }

    return best_match


def detect_double_or_triple_bottom(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Detecta Doble Suelo o Triple Suelo alcista con tolerancias defensivas."""
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    max_bars = int(cfg["max_pattern_bars"])
    min_bars = int(cfg["min_pattern_bars"])
    if df.empty or len(df) < min_bars + 10:
        return None

    sub = df.tail(max_bars + 25).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    volumes = sub["Volume"].to_numpy(dtype=float)

    _, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    if len(swing_lows) < 2:
        return None

    max_diff = float(cfg["max_bottom_diff_pct"])
    min_rebound = float(cfg["min_bottom_rebound_pct"])

    best_match: Optional[dict[str, Any]] = None
    best_rank = (-1, -1.0)

    recent_lows = swing_lows[-10:]
    m = len(recent_lows)
    for j in range(m - 1, 0, -1):
        b2_idx, b2_px = recent_lows[j]
        if (len(sub) - 1 - b2_idx) > 25:
            continue
        for i in range(j - 1, -1, -1):
            b1_idx, b1_px = recent_lows[i]
            span = b2_idx - b1_idx
            if span < min_bars or span > max_bars:
                continue

            diff_pct = abs(b1_px - b2_px) / max(0.01, min(b1_px, b2_px))
            if diff_pct > max_diff:
                continue

            # No debe haber una caída significativamente más profunda entre b1 y b2
            inter_min = float(np.min(lows[b1_idx : b2_idx + 1]))
            if inter_min < min(b1_px, b2_px) * (1.0 - max_diff):
                continue

            neck_px = float(np.max(highs[b1_idx : b2_idx + 1]))
            avg_bottom = (b1_px + b2_px) / 2.0
            height = neck_px - min(b1_px, b2_px)
            if (height / max(0.01, avg_bottom)) < min_rebound:
                continue

            # Comprobar si existe un tercer suelo intermedio o previo al mismo nivel (Triple Suelo)
            matched_bottoms = [(b1_idx, b1_px), (b2_idx, b2_px)]
            for t_idx, t_px in recent_lows:
                if t_idx in (b1_idx, b2_idx):
                    continue
                if b1_idx < t_idx < b2_idx:
                    if abs(t_px - avg_bottom) / max(0.01, avg_bottom) <= max_diff:
                        matched_bottoms.append((t_idx, t_px))
                        break

            is_triple = len(matched_bottoms) >= 3
            pattern_code = "TRIPLE_BOTTOM" if is_triple else "DOUBLE_BOTTOM"
            pattern_label = "Triple Suelo" if is_triple else "Doble Suelo"

            status, rvol, brk_idx, detail = _evaluate_breakout_status(
                closes, volumes, lambda _i, _n=neck_px: _n, b2_idx, cfg
            )
            if status == "NONE":
                continue

            min_b = min(px for _, px in matched_bottoms)
            target_px = round(neck_px + (neck_px - min_b), 2)
            invalidation_px = round(min_b * 0.99, 2)

            symmetry_score = max(0.0, 1.0 - (diff_pct / max_diff)) * 30.0
            rebound_score = min(1.0, (height / max(0.01, avg_bottom)) / 0.12) * 20.0
            vol_score = min(1.0, rvol / float(cfg["min_breakout_rvol"])) * 25.0
            triple_bonus = 5.0 if is_triple else 0.0
            status_bonus = 20.0 if status == "CONFIRMED" else 5.0
            confidence = int(round(min(99.0, symmetry_score + rebound_score + vol_score + triple_bonus + status_bonus)))

            rank = (2 if status == "CONFIRMED" else 1, float(confidence))
            if rank > best_rank:
                best_rank = rank
                best_match = {
                    "pattern": pattern_code,
                    "label": pattern_label,
                    "status": status,
                    "confidence": confidence,
                    "neckline": round(neck_px, 2),
                    "projected_target": target_px,
                    "invalidation_price": invalidation_px,
                    "pattern_height_pct": round((height / max(0.01, avg_bottom)) * 100.0, 2),
                    "span_bars": int(span),
                    "bottom_diff_pct": round(diff_pct * 100.0, 2),
                    "breakout_rvol": rvol,
                    "breakout_bar_ago": (len(sub) - 1 - brk_idx) if brk_idx is not None else None,
                    "pivots": {
                        "bottoms": [round(px, 2) for _, px in sorted(matched_bottoms, key=lambda x: x[0])],
                    },
                    "detail": detail,
                }

    return best_match


def detect_consolidation_breakout(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Detecta ruptura alcista defensiva de una caja de consolidación lateral estrecha con volumen."""
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    min_r = int(cfg["range_min_bars"])
    max_r = int(cfg["range_max_bars"])
    max_h_pct = float(cfg["range_max_height_pct"])
    if df.empty or len(df) < min_r + 5:
        return None

    sub = df.tail(max_r + 10).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    volumes = sub["Volume"].to_numpy(dtype=float)
    n = len(sub)

    best_match: Optional[dict[str, Any]] = None
    best_rank = (-1, -1.0)

    for box_len in (20, 30, 45):
        if box_len < min_r or box_len > max_r or n < box_len + 2:
            continue
        box_end = n - 2  # excluir la vela actual para evaluar la ruptura
        box_start = max(0, box_end - box_len)
        box_high = float(np.max(highs[box_start:box_end]))
        box_low = float(np.min(lows[box_start:box_end]))
        if box_low <= 0:
            continue
        height = box_high - box_low
        height_pct = height / box_low
        if height_pct <= 0.02 or height_pct > max_h_pct:
            continue

        status, rvol, brk_idx, detail = _evaluate_breakout_status(
            closes, volumes, lambda _i, _n=box_high: _n, box_end - 1, cfg
        )
        if status == "NONE":
            continue

        target_px = round(box_high + height, 2)
        invalidation_px = round(box_low * 0.99, 2)
        tightness_score = max(0.0, 1.0 - (height_pct / max_h_pct)) * 35.0
        vol_score = min(1.0, rvol / float(cfg["min_breakout_rvol"])) * 35.0
        status_bonus = 25.0 if status == "CONFIRMED" else 5.0
        confidence = int(round(min(96.0, tightness_score + vol_score + status_bonus)))

        rank = (2 if status == "CONFIRMED" else 1, float(confidence))
        if rank > best_rank:
            best_rank = rank
            best_match = {
                "pattern": "CONSOLIDATION_BREAKOUT",
                "label": f"Ruptura de Rango ({box_len}d)",
                "status": status,
                "confidence": confidence,
                "neckline": round(box_high, 2),
                "projected_target": target_px,
                "invalidation_price": invalidation_px,
                "pattern_height_pct": round(height_pct * 100.0, 2),
                "span_bars": int(box_len),
                "breakout_rvol": rvol,
                "breakout_bar_ago": (n - 1 - brk_idx) if brk_idx is not None else None,
                "pivots": {
                    "box_low": round(box_low, 2),
                    "box_high": round(box_high, 2),
                },
                "detail": detail,
            }

    return best_match


# =====================================================================
# 1. ESTRUCTURA DE TENDENCIA (IMPULSOS Y CORRECCIONES · TEORÍA DE DOW)
# =====================================================================

def analyze_dow_trend_structure(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Clasifica la tendencia real del gráfico por estructura de pivotes (Swing Highs y Swing Lows)
    y pendiente del canal:
    - UPTREND: Sucesión de máximos y mínimos crecientes (HH + HL) sin pérdida del último mínimo estructural.
    - DOWNTREND: Sucesión de máximos y mínimos decrecientes (LH + LL) o ruptura activa del último soporte pivote.
    - SIDEWAYS: Oscilación acotada entre techo y suelo horizontales sin pendiente dominante.
    """
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    if df.empty or len(df) < 25:
        return {
            "trend_direction": "UNKNOWN",
            "trend_label": "Datos insuficientes",
            "higher_highs": False,
            "higher_lows": False,
            "lower_highs": False,
            "lower_lows": False,
            "broke_last_swing_low": False,
            "broke_last_swing_high": False,
            "last_swing_high": None,
            "prev_swing_high": None,
            "last_swing_low": None,
            "prev_swing_low": None,
            "slope_20d_pct": 0.0,
            "slope_60d_pct": 0.0,
            "summary": "Histórico insuficiente para trazar impulsos y correcciones.",
        }

    sub = df.tail(130).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    curr_close = float(closes[-1])

    swing_highs, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))

    # Pendiente porcentual a 20 y 60 sesiones mediante ajuste lineal simple
    def _lin_slope_pct(arr: np.ndarray) -> float:
        m_len = len(arr)
        if m_len < 5 or arr[0] <= 0:
            return 0.0
        x = np.arange(m_len, dtype=float)
        slope = float(np.polyfit(x, arr, 1)[0])
        return round((slope * m_len / float(np.mean(arr))) * 100.0, 2)

    slope_20 = _lin_slope_pct(closes[-20:])
    slope_60 = _lin_slope_pct(closes[-60:]) if len(closes) >= 60 else slope_20

    last_sh = swing_highs[-1][1] if len(swing_highs) >= 1 else float(np.max(highs[-20:]))
    prev_sh = swing_highs[-2][1] if len(swing_highs) >= 2 else last_sh
    last_sl = swing_lows[-1][1] if len(swing_lows) >= 1 else float(np.min(lows[-20:]))
    prev_sl = swing_lows[-2][1] if len(swing_lows) >= 2 else last_sl

    # Incluir extremos recientes posteriores al último pivote confirmado (evita retraso de 3 velas ante desplome)
    last_sh_idx = swing_highs[-1][0] if swing_highs else 0
    last_sl_idx = swing_lows[-1][0] if swing_lows else 0
    post_peak_high = float(np.max(highs[last_sh_idx:])) if last_sh_idx < len(highs) else curr_close
    post_trough_low = float(np.min(lows[last_sl_idx:])) if last_sl_idx < len(lows) else curr_close

    tol = 0.008  # 0.8% tolerancia de ruido entre pivotes
    higher_highs = bool((last_sh > prev_sh * (1.0 + tol)) or (post_peak_high > last_sh * (1.0 + tol)))
    higher_lows = bool((last_sl >= prev_sl * (1.0 - tol)) and (curr_close >= last_sl * (1.0 - tol)))
    lower_highs = bool(( len(swing_highs) >= 2 and last_sh < prev_sh * (1.0 - tol) ) and (curr_close < last_sh))
    lower_lows = bool((len(swing_lows) >= 2 and last_sl < prev_sl * (1.0 - tol)) or (post_trough_low < last_sl * 0.985))

    broke_last_swing_low = bool(curr_close < last_sl * 0.988)
    broke_last_swing_high = bool(curr_close > last_sh * 1.003)

    # Rango porcentual de las últimas 40 sesiones para distinguir canal lateral
    win40_h = float(np.max(highs[-40:])) if len(highs) >= 40 else float(np.max(highs))
    win40_l = float(np.min(lows[-40:])) if len(lows) >= 40 else float(np.min(lows))
    range_40_pct = ((win40_h - win40_l) / max(0.01, win40_l)) * 100.0

    if broke_last_swing_low and (
        lower_highs
        or slope_60 <= -2.0
        or (curr_close < prev_sl * 0.99 and slope_20 <= -4.5)
    ):
        direction = "DOWNTREND"
        label = "Tendencia Bajista (Rotura de Soporte)"
        summary = (
            f"Estructura bajista activa: pérdida del soporte pivote (${last_sl:.2f}) con pendiente 20d {slope_20:+.1f}%."
        )
    elif lower_highs and lower_lows and not broke_last_swing_high:
        direction = "DOWNTREND"
        label = "Tendencia Bajista (Máximos y Mínimos Decrecientes)"
        summary = (
            f"Sucesión bajista LH/LL: máximos decrecientes (${prev_sh:.2f} → ${last_sh:.2f}) "
            f"y mínimos decrecientes (${prev_sl:.2f} → ${last_sl:.2f})."
        )
    elif slope_60 <= -8.0 and slope_20 <= -3.0 and not higher_lows:
        direction = "DOWNTREND"
        label = "Canal Bajista"
        summary = f"Canal descendente sostenido (pendiente 60d {slope_60:+.1f}%, 20d {slope_20:+.1f}%)."
    elif (higher_highs and higher_lows) or (broke_last_swing_high and higher_lows) or (slope_60 >= 4.0 and higher_lows and not lower_highs):
        is_pullback = curr_close < last_sh * 0.985
        direction = "UPTREND"
        label = "Tendencia Alcista (Corrección / Pullback Sano)" if is_pullback else "Tendencia Alcista (Impulso HH/HL)"
        summary = (
            f"Estructura alcista sana: soportes crecientes (${prev_sl:.2f} → ${last_sl:.2f}) "
            f"y máximos en ${last_sh:.2f} (pendiente 60d {slope_60:+.1f}%)."
        )
    elif range_40_pct <= float(cfg.get("range_max_height_pct", 0.12)) * 125.0 and abs(slope_60) <= 5.0:
        direction = "SIDEWAYS"
        label = "Tendencia Lateral / Rango"
        summary = (
            f"Rango lateral acotado entre soporte ${win40_l:.2f} y resistencia ${win40_h:.2f} ({range_40_pct:.1f}% amplitud)."
        )
    elif slope_60 > 0 and curr_close >= last_sl * 0.99:
        direction = "UPTREND"
        label = "Tendencia Alcista Moderada"
        summary = f"Sesgo ascendente sobre soporte pivote ${last_sl:.2f} (pendiente 60d {slope_60:+.1f}%)."
    else:
        direction = "SIDEWAYS"
        label = "Transición / Lateral"
        summary = f"Estructura en consolidación entre ${last_sl:.2f} y ${last_sh:.2f}."

    return {
        "trend_direction": direction,
        "trend_label": label,
        "higher_highs": higher_highs,
        "higher_lows": higher_lows,
        "lower_highs": lower_highs,
        "lower_lows": lower_lows,
        "broke_last_swing_low": broke_last_swing_low,
        "broke_last_swing_high": broke_last_swing_high,
        "last_swing_high": round(last_sh, 2),
        "prev_swing_high": round(prev_sh, 2),
        "last_swing_low": round(last_sl, 2),
        "prev_swing_low": round(prev_sl, 2),
        "slope_20d_pct": slope_20,
        "slope_60d_pct": slope_60,
        "summary": summary,
    }


# =====================================================================
# 2. ZONAS DE SOPORTE Y RESISTENCIA MULTI-TOQUE + POLARIDAD (SLIDE 1 y 8)
# =====================================================================

def detect_support_resistance_zones(
    df_daily: pd.DataFrame,
    curr_price: Optional[float] = None,
    atr_14: Optional[float] = None,
    params: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Agrupa pivotes históricos (máximos y mínimos) en zonas horizontales clave:
    - Identifica Soportes debajo del precio (incluyendo polaridad: antiguas resistencias superadas).
    - Identifica Resistencias encima del precio (techos donde se frenaron subidas previas).
    """
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    if df.empty or len(df) < 20:
        return {
            "nearest_support": None,
            "nearest_resistance": None,
            "supports": [],
            "resistances": [],
            "at_support_zone": False,
            "under_immediate_resistance": False,
            "dist_to_support_pct": None,
            "dist_to_resistance_pct": None,
        }

    sub = df.tail(160).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    px = float(curr_price) if (curr_price is not None and curr_price > 0) else float(closes[-1])
    atr = float(atr_14) if (atr_14 is not None and atr_14 > 0) else max(0.01, px * 0.02)

    swing_highs, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    raw_pivots: list[tuple[float, str, int]] = []
    for idx, val in swing_highs:
        raw_pivots.append((val, "HIGH", idx))
    for idx, val in swing_lows:
        raw_pivots.append((val, "LOW", idx))

    if not raw_pivots:
        return {
            "nearest_support": None,
            "nearest_resistance": None,
            "supports": [],
            "resistances": [],
            "at_support_zone": False,
            "under_immediate_resistance": False,
            "dist_to_support_pct": None,
            "dist_to_resistance_pct": None,
        }

    # Clustering horizontal de niveles dentro de una banda de tolerancia (máx entre 0.65*ATR y 1.2% del precio)
    band_tol = max(0.65 * atr, px * 0.012)
    raw_pivots.sort(key=lambda x: x[0])

    clusters: list[list[tuple[float, str, int]]] = []
    for piv in raw_pivots:
        if not clusters:
            clusters.append([piv])
            continue
        mean_curr = float(np.mean([p[0] for p in clusters[-1]]))
        if abs(piv[0] - mean_curr) <= band_tol:
            clusters[-1].append(piv)
        else:
            clusters.append([piv])

    recent_25d_close_max = float(np.max(closes[-25:])) if len(closes) >= 25 else float(np.max(closes))
    zones: list[dict[str, Any]] = []
    for cl in clusters:
        level = round(float(np.mean([p[0] for p in cl])), 2)
        touches = len(cl)
        has_high_touch = any(p[1] == "HIGH" for p in cl)
        has_low_touch = any(p[1] == "LOW" for p in cl)
        last_idx = max(p[2] for p in cl)
        # Una resistencia solo actúa como techo estructural intacto si en las últimas 25 sesiones el precio no cerró ya +1.8% por encima
        unbroken_ceiling = bool(recent_25d_close_max <= (level * 1.018))
        zones.append({
            "price": level,
            "touches": touches,
            "polarity_flip": bool(has_high_touch and has_low_touch),
            "unbroken_ceiling": unbroken_ceiling,
            "recency_bars_ago": int(len(sub) - 1 - last_idx),
        })

    # Soportes: zonas por debajo (o justo tocando dentro de +0.4% por mecha intradía)
    supports = [z for z in zones if z["price"] <= px * 1.004]
    supports.sort(key=lambda z: z["price"], reverse=True)

    # Resistencias: zonas claramente por encima del precio actual (> +0.5%)
    resistances = [z for z in zones if z["price"] > px * 1.005]
    resistances.sort(key=lambda z: z["price"])

    # Priorizar zonas probadas (>= 2 toques) cuando estén razonablemente cercanas; si no, el pivote más cercano
    strong_supports = [z for z in supports if z["touches"] >= 2]
    nearest_sup = supports[0] if supports else None
    if strong_supports and nearest_sup and nearest_sup["touches"] == 1:
        # Si hay un soporte fuerte (>=2 toques) muy próximo al pivote simple, usar el soporte fuerte
        if (px - strong_supports[0]["price"]) <= (2.0 * atr):
            nearest_sup = strong_supports[0]

    unbroken_strong_res = [z for z in resistances if z["touches"] >= 2 and z.get("unbroken_ceiling", True)]
    strong_resistances = unbroken_strong_res or [z for z in resistances if z["touches"] >= 2]
    nearest_res = strong_resistances[0] if strong_resistances else (resistances[0] if resistances else None)
    if resistances and nearest_res and resistances[0]["unbroken_ceiling"] and resistances[0]["price"] < nearest_res["price"] - (1.5 * atr):
        nearest_res = resistances[0]

    dist_sup_pct = round(((px - nearest_sup["price"]) / px) * 100.0, 2) if nearest_sup else None
    dist_res_pct = round(((nearest_res["price"] - px) / px) * 100.0, 2) if nearest_res else None

    at_support = bool(nearest_sup is not None and abs(px - nearest_sup["price"]) <= max(1.25 * atr, px * 0.022))
    under_resistance = bool(
        nearest_res is not None
        and nearest_res["touches"] >= 2
        and nearest_res.get("unbroken_ceiling", True)
        and 0 < (nearest_res["price"] - px) <= max(0.85 * atr, px * 0.014)
    )

    return {
        "nearest_support": nearest_sup,
        "nearest_resistance": nearest_res,
        "supports": supports[:4],
        "resistances": resistances[:4],
        "at_support_zone": at_support,
        "under_immediate_resistance": under_resistance,
        "dist_to_support_pct": dist_sup_pct,
        "dist_to_resistance_pct": dist_res_pct,
    }


# =====================================================================
# 3. FIGURAS BAJISTAS DE TECHO Y VETO (SLIDES 9, 10, 11 y 15)
# =====================================================================

def detect_head_and_shoulders_top(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """
    Detecta Hombro-Cabeza-Hombro BAJISTA (HCH de techo):
    Tres máximos (Hombro Izq, Cabeza más alta, Hombro Der similar) unidos en sus mínimos por una neckline.
    Se confirma al romper la neckline a la baja, o alerta en formación si gira desde el hombro derecho.
    """
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    max_bars = int(cfg["max_pattern_bars"])
    min_bars = int(cfg["min_pattern_bars"])
    if df.empty or len(df) < min_bars + 10:
        return None

    sub = df.tail(max_bars + 25).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    curr_close = float(closes[-1])

    swing_highs, _ = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    if len(swing_highs) < 3:
        return None

    max_sh_diff = float(cfg["max_shoulder_diff_pct"])
    min_head_depth = float(cfg["min_head_depth_pct"])
    max_neck_slope = float(cfg["max_neckline_slope_pct"])
    confirm_pct = float(cfg["breakout_confirm_pct"])

    best_match: Optional[dict[str, Any]] = None
    best_rank = (-1, -1.0)

    recent_highs = swing_highs[-10:]
    m = len(recent_highs)
    for k in range(m - 1, 1, -1):
        rs_idx, rs_px = recent_highs[k]
        if (len(sub) - 1 - rs_idx) > 25:
            continue
        for j in range(k - 1, 0, -1):
            head_idx, head_px = recent_highs[j]
            if head_px <= rs_px * (1.0 + min_head_depth):
                continue
            for i in range(j - 1, -1, -1):
                ls_idx, ls_px = recent_highs[i]
                span = rs_idx - ls_idx
                if span < min_bars or span > max_bars:
                    continue
                if head_px <= ls_px * (1.0 + min_head_depth):
                    continue
                sh_diff = abs(ls_px - rs_px) / max(0.01, min(ls_px, rs_px))
                if sh_diff > max_sh_diff:
                    continue
                if head_idx <= ls_idx + 1 or rs_idx <= head_idx + 1:
                    continue

                v1_rel = int(np.argmin(lows[ls_idx : head_idx + 1]))
                v1_idx = ls_idx + v1_rel
                v1_px = float(lows[v1_idx])

                v2_rel = int(np.argmin(lows[head_idx : rs_idx + 1]))
                v2_idx = head_idx + v2_rel
                v2_px = float(lows[v2_idx])

                if v2_idx <= v1_idx or (v2_idx - v1_idx) < 4:
                    continue
                if v1_px > ls_px * 0.985 or v2_px > rs_px * 0.985:
                    continue
                neck_slope_pct = abs(v2_px - v1_px) / max(0.01, v1_px)
                if neck_slope_pct > max_neck_slope:
                    continue

                slope_per_bar = (v2_px - v1_px) / float(v2_idx - v1_idx)
                if abs(slope_per_bar) / max(0.01, v1_px) > 0.004:
                    continue
                neck_now = v1_px + slope_per_bar * ((len(sub) - 1) - v1_idx)
                if neck_now > max(ls_px, rs_px):
                    continue
                neck_head = v1_px + slope_per_bar * (head_idx - v1_idx)
                height = head_px - neck_head
                if height <= 0:
                    continue

                # Si el precio ya superó el hombro derecho o la cabeza al alza, la figura bajista quedó invalidada
                if curr_close > rs_px * 1.01:
                    continue

                if curr_close <= neck_now * (1.0 - confirm_pct * 0.6):
                    status = "CONFIRMED"
                    detail = f"HCH Bajista CONFIRMADO: ruptura bajo neckline ${neck_now:.2f} (proyección ${max(0.01, neck_now - height):.2f})."
                elif curr_close <= neck_now * 1.03:
                    status = "FORMING"
                    detail = f"HCH Bajista en formación: cayendo desde hombro derecho (${rs_px:.2f}) hacia neckline ${neck_now:.2f}."
                else:
                    continue

                symmetry_score = max(0.0, 1.0 - (sh_diff / max_sh_diff)) * 40.0
                depth_score = min(1.0, ((head_px - max(ls_px, rs_px)) / head_px) / 0.10) * 35.0
                confidence = int(round(min(98.0, symmetry_score + depth_score + (22.0 if status == "CONFIRMED" else 8.0))))
                rank = (2 if status == "CONFIRMED" else 1, float(confidence))
                if rank > best_rank:
                    best_rank = rank
                    best_match = {
                        "pattern": "HEAD_AND_SHOULDERS_TOP",
                        "direction": "BEARISH",
                        "label": "Hombro-Cabeza-Hombro Bajista",
                        "status": status,
                        "confidence": confidence,
                        "neckline": round(neck_now, 2),
                        "projected_target": round(max(0.01, neck_now - height), 2),
                        "invalidation_price": round(rs_px * 1.01, 2),
                        "pattern_height_pct": round((height / max(0.01, neck_head)) * 100.0, 2),
                        "span_bars": int(span),
                        "breakout_rvol": 1.0,
                        "pivots": {
                            "left_shoulder": round(ls_px, 2),
                            "head": round(head_px, 2),
                            "right_shoulder": round(rs_px, 2),
                        },
                        "detail": detail,
                    }

    return best_match


def detect_double_or_triple_top(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """
    Detecta Doble Techo o Triple Techo BAJISTA (Slides 9 y 11):
    Dos o tres máximos al mismo nivel separados por un valle intermedio (neckline).
    Se confirma al perder el mínimo intermedio o alerta si acaba de ser rechazado en el 2º/3º techo.
    """
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    max_bars = int(cfg["max_pattern_bars"])
    min_bars = int(cfg["min_pattern_bars"])
    if df.empty or len(df) < min_bars + 10:
        return None

    sub = df.tail(max_bars + 25).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    curr_close = float(closes[-1])

    swing_highs, _ = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    if len(swing_highs) < 2:
        return None

    max_diff = float(cfg["max_bottom_diff_pct"])
    min_pullback = float(cfg["min_bottom_rebound_pct"])
    confirm_pct = float(cfg["breakout_confirm_pct"])

    best_match: Optional[dict[str, Any]] = None
    best_rank = (-1, -1.0)

    recent_highs = swing_highs[-10:]
    m = len(recent_highs)
    for j in range(m - 1, 0, -1):
        t2_idx, t2_px = recent_highs[j]
        if (len(sub) - 1 - t2_idx) > 25:
            continue
        for i in range(j - 1, -1, -1):
            t1_idx, t1_px = recent_highs[i]
            span = t2_idx - t1_idx
            if span < min_bars or span > max_bars:
                continue
            diff_pct = abs(t1_px - t2_px) / max(0.01, max(t1_px, t2_px))
            if diff_pct > max_diff:
                continue

            inter_max = float(np.max(highs[t1_idx : t2_idx + 1]))
            if inter_max > max(t1_px, t2_px) * (1.0 + max_diff):
                continue

            # Si el precio actual ya rompió por encima de los techos, quedó invalidado (es ruptura alcista)
            if curr_close > max(t1_px, t2_px) * 1.005:
                continue

            neck_px = float(np.min(lows[t1_idx : t2_idx + 1]))
            avg_top = (t1_px + t2_px) / 2.0
            height = avg_top - neck_px
            if (height / max(0.01, avg_top)) < min_pullback:
                continue

            matched_tops = [(t1_idx, t1_px), (t2_idx, t2_px)]
            for x_idx, x_px in recent_highs:
                if x_idx not in (t1_idx, t2_idx) and t1_idx < x_idx < t2_idx:
                    if abs(x_px - avg_top) / max(0.01, avg_top) <= max_diff:
                        matched_tops.append((x_idx, x_px))
                        break

            is_triple = len(matched_tops) >= 3
            p_code = "TRIPLE_TOP" if is_triple else "DOUBLE_TOP"
            p_label = "Triple Techo Bajista" if is_triple else "Doble Techo Bajista"

            if curr_close <= neck_px * (1.0 - confirm_pct * 0.5):
                status = "CONFIRMED"
                detail = f"{p_label} CONFIRMADO: pérdida de soporte neckline ${neck_px:.2f} (objetivo bajista ${max(0.01, neck_px - height):.2f})."
            elif (
                (height / max(0.01, avg_top)) >= 0.065
                and curr_close <= neck_px * 1.015
                and curr_close < float(closes[-2])
            ):
                status = "FORMING"
                detail = f"{p_label} activo: rechazo en resistencia ${avg_top:.2f} presionando neckline ${neck_px:.2f}."
            else:
                continue

            sym_score = max(0.0, 1.0 - (diff_pct / max_diff)) * 45.0
            amp_score = min(1.0, (height / max(0.01, avg_top)) / 0.10) * 30.0
            confidence = int(round(min(97.0, sym_score + amp_score + (22.0 if status == "CONFIRMED" else 8.0))))
            rank = (2 if status == "CONFIRMED" else 1, float(confidence))
            if rank > best_rank:
                best_rank = rank
                best_match = {
                    "pattern": p_code,
                    "direction": "BEARISH",
                    "label": p_label,
                    "status": status,
                    "confidence": confidence,
                    "neckline": round(neck_px, 2),
                    "projected_target": round(max(0.01, neck_px - height), 2),
                    "invalidation_price": round(max(t1_px, t2_px) * 1.01, 2),
                    "pattern_height_pct": round((height / max(0.01, avg_top)) * 100.0, 2),
                    "span_bars": int(span),
                    "breakout_rvol": 1.0,
                    "pivots": {"tops": [round(px, 2) for _, px in sorted(matched_tops, key=lambda x: x[0])]},
                    "detail": detail,
                }

    return best_match


def detect_descending_triangle_breakdown(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Detecta Triángulo Descendente bajista (Slide 15): suelo horizontal presionado por máximos decrecientes."""
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    if df.empty or len(df) < 30:
        return None

    sub = df.tail(75).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    curr_close = float(closes[-1])

    swing_highs, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return None

    h1_px, h2_px = swing_highs[-2][1], swing_highs[-1][1]
    l1_px, l2_px = swing_lows[-2][1], swing_lows[-1][1]
    flat_floor = abs(l1_px - l2_px) / max(0.01, min(l1_px, l2_px)) <= 0.02
    falling_roof = h2_px < h1_px * 0.975
    if not (flat_floor and falling_roof):
        return None

    floor_px = min(l1_px, l2_px)
    height = max(0.01, h1_px - floor_px)
    if curr_close <= floor_px * 0.993:
        return {
            "pattern": "DESCENDING_TRIANGLE",
            "direction": "BEARISH",
            "label": "Triángulo Descendente Bajista",
            "status": "CONFIRMED",
            "confidence": 84,
            "neckline": round(floor_px, 2),
            "projected_target": round(max(0.01, floor_px - height), 2),
            "invalidation_price": round(h2_px * 1.01, 2),
            "pattern_height_pct": round((height / floor_px) * 100.0, 2),
            "span_bars": int(len(sub) - min(swing_highs[-2][0], swing_lows[-2][0])),
            "breakout_rvol": 1.0,
            "detail": f"Triángulo Descendente roto a la baja bajo soporte ${floor_px:.2f} con máximos decrecientes.",
        }
    return None


# =====================================================================
# 4. FIGURAS ALCISTAS DE CONTINUACIÓN (SLIDE 15: BANDERA Y TRIÁNGULO ASCENDENTE)
# =====================================================================

def detect_bull_flag_or_ascending_triangle(
    df_daily: pd.DataFrame,
    params: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """
    Detecta formaciones alcistas de continuación (Slide 15):
    - Triángulo Ascendente: techo horizontal (>= 2 toques) + mínimos crecientes presionando al alza.
    - Bandera Alcista / Cuña Descendente (Bull Flag): mástil de impulso fuerte (+6% o más) seguido de
      consolidación descendente ordenada con contracción de volumen y ruptura al alza.
    """
    cfg = _merge_cfg(params)
    df = _clean_ohlcv(df_daily)
    if df.empty or len(df) < 35:
        return None

    sub = df.tail(80).reset_index(drop=True)
    highs = sub["High"].to_numpy(dtype=float)
    lows = sub["Low"].to_numpy(dtype=float)
    closes = sub["Close"].to_numpy(dtype=float)
    volumes = sub["Volume"].to_numpy(dtype=float)
    n = len(sub)

    swing_highs, swing_lows = find_swing_pivots(highs, lows, window=int(cfg["pivot_window"]))

    # A) Triángulo Ascendente
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        h1_idx, h1_px = swing_highs[-2]
        h2_idx, h2_px = swing_highs[-1]
        l1_idx, l1_px = swing_lows[-2]
        l2_idx, l2_px = swing_lows[-1]
        flat_roof = abs(h1_px - h2_px) / max(0.01, min(h1_px, h2_px)) <= 0.022
        rising_floor = l2_px > l1_px * 1.015
        if flat_roof and rising_floor and (n - 1 - max(h2_idx, l2_idx)) <= 20:
            roof_px = max(h1_px, h2_px)
            height = max(0.01, roof_px - l1_px)
            status, rvol, brk_idx, detail = _evaluate_breakout_status(
                closes, volumes, lambda _i, _n=roof_px: _n, max(h2_idx, l2_idx), cfg
            )
            if status in ("CONFIRMED", "FORMING"):
                return {
                    "pattern": "ASCENDING_TRIANGLE",
                    "direction": "BULLISH",
                    "label": "Triángulo Ascendente",
                    "status": status,
                    "confidence": 85 if status == "CONFIRMED" else 70,
                    "neckline": round(roof_px, 2),
                    "projected_target": round(roof_px + height, 2),
                    "invalidation_price": round(l2_px * 0.99, 2),
                    "pattern_height_pct": round((height / max(0.01, l1_px)) * 100.0, 2),
                    "span_bars": int(n - min(h1_idx, l1_idx)),
                    "breakout_rvol": rvol,
                    "breakout_bar_ago": (n - 1 - brk_idx) if brk_idx is not None else None,
                    "detail": detail,
                }

    # B) Bandera Alcista (Bull Flag): impulso previo (mástil >= +6%) + descanso ordenado de 4-14 velas + ruptura
    if n >= 25:
        for flag_bars in (6, 9, 12):
            pole_end = n - 1 - flag_bars
            pole_start = max(0, pole_end - 12)
            if pole_end <= pole_start + 3:
                continue
            pole_low = float(np.min(lows[pole_start:pole_end]))
            pole_high = float(np.max(highs[pole_start : pole_end + 1]))
            if pole_low <= 0:
                continue
            pole_gain_pct = (pole_high - pole_low) / pole_low
            if pole_gain_pct < 0.065:
                continue

            flag_highs = highs[pole_end : n - 1]
            flag_lows = lows[pole_end : n - 1]
            if len(flag_highs) < 4:
                continue
            flag_min = float(np.min(flag_lows))
            retrace = (pole_high - flag_min) / max(0.01, pole_high - pole_low)
            # La bandera no debe devolver más del 50% del mástil y debe contraer ligeramente
            if not (0.12 <= retrace <= 0.50):
                continue
            upper_flag_res = float(np.max(flag_highs[-3:]))
            curr_close = float(closes[-1])
            rvol = round(_compute_recent_rvol(volumes, n - 1), 2)
            if curr_close > upper_flag_res * 1.004 and curr_close > float(closes[-2]):
                status = "CONFIRMED" if rvol >= 1.15 else "FORMING"
                return {
                    "pattern": "BULL_FLAG",
                    "direction": "BULLISH",
                    "label": "Bandera Alcista de Continuación",
                    "status": status,
                    "confidence": 83 if status == "CONFIRMED" else 68,
                    "neckline": round(upper_flag_res, 2),
                    "projected_target": round(curr_close + (pole_high - pole_low) * 0.75, 2),
                    "invalidation_price": round(flag_min * 0.992, 2),
                    "pattern_height_pct": round(pole_gain_pct * 100.0, 2),
                    "span_bars": int(flag_bars + (pole_end - pole_start)),
                    "breakout_rvol": rvol,
                    "breakout_bar_ago": 0,
                    "detail": (
                        f"Bandera Alcista tras impulso de +{pole_gain_pct*100:.1f}% rompiendo directriz ${upper_flag_res:.2f} "
                        f"(RVOL {rvol:.2f}x)."
                    ),
                }

    return None


# =====================================================================
# 5. PATRONES DE VELAS JAPONESAS (SLIDE 16 · GATILLOS Y RECHAZOS)
# =====================================================================

def detect_candlestick_patterns(df_ohlcv: Optional[pd.DataFrame]) -> dict[str, Any]:
    """
    Detecta los patrones clásicos de velas japonesas (Slide 16) sobre las últimas 3 velas cerradas:
    - Alcistas: Hammer (Martillo), Bullish Engulfing (Envolvente Alcista), Piercing Line (Pauta Penetrante),
      Morning Star (Estrella del Amanecer), Bullish Harami, Dragonfly Doji.
    - Bajistas (alerta de rechazo): Shooting Star (Estrella Fugaz), Bearish Engulfing (Envolvente Bajista),
      Dark Cloud Cover (Cubierta de Nube Oscura), Evening Star (Estrella del Atardecer).
    """
    df = _clean_ohlcv(df_ohlcv)
    if df.empty or len(df) < 3:
        return {"bias": "NEUTRAL", "bullish_patterns": [], "bearish_patterns": [], "primary_pattern": None, "primary_label": None}

    o1, h1, l1, c1 = (float(df["Open"].iloc[-3]), float(df["High"].iloc[-3]), float(df["Low"].iloc[-3]), float(df["Close"].iloc[-3]))
    o2, h2, l2, c2 = (float(df["Open"].iloc[-2]), float(df["High"].iloc[-2]), float(df["Low"].iloc[-2]), float(df["Close"].iloc[-2]))
    o3, h3, l3, c3 = (float(df["Open"].iloc[-1]), float(df["High"].iloc[-1]), float(df["Low"].iloc[-1]), float(df["Close"].iloc[-1]))

    rng1 = max(0.0001, h1 - l1)
    rng2 = max(0.0001, h2 - l2)
    rng3 = max(0.0001, h3 - l3)
    body1 = abs(c1 - o1)
    body2 = abs(c2 - o2)
    body3 = abs(c3 - o3)
    upper3 = h3 - max(o3, c3)
    lower3 = min(o3, c3) - l3

    # Contexto previo de 4 sesiones para saber si venimos de caída (pullback) o subida
    ref_prev = float(df["Close"].iloc[-5]) if len(df) >= 5 else o1
    after_pullback = c2 < ref_prev
    after_rally = c2 > ref_prev

    bullish: list[tuple[str, str]] = []
    bearish: list[tuple[str, str]] = []

    # 1. Bullish / Bearish Engulfing (Envolvente)
    if (c2 < o2) and (c3 > o3) and (c3 >= o2) and (o3 <= c2) and (body3 > body2 * 1.05):
        bullish.append(("BULLISH_ENGULFING", "Envolvente Alcista (Bullish Engulfing)"))
    if (c2 > o2) and (c3 < o3) and (o3 >= c2) and (c3 <= o2) and (body3 > body2 * 1.05):
        bearish.append(("BEARISH_ENGULFING", "Envolvente Bajista (Bearish Engulfing)"))

    # 2. Morning Star / Evening Star (3 velas)
    mid1 = (o1 + c1) / 2.0
    if (c1 < o1) and (body1 > 0.45 * rng1) and (body2 <= 0.35 * rng2) and (c3 > o3) and (c3 > mid1):
        bullish.append(("MORNING_STAR", "Estrella del Amanecer (Morning Star)"))
    if (c1 > o1) and (body1 > 0.45 * rng1) and (body2 <= 0.35 * rng2) and (c3 < o3) and (c3 < mid1):
        bearish.append(("EVENING_STAR", "Estrella del Atardecer (Evening Star)"))

    # 3. Piercing Line / Dark Cloud Cover
    mid2 = (o2 + c2) / 2.0
    if (c2 < o2) and (body2 > 0.45 * rng2) and (c3 > o3) and (o3 < c2) and (mid2 < c3 < o2):
        bullish.append(("PIERCING_LINE", "Pauta Penetrante (Piercing Line)"))
    if (c2 > o2) and (body2 > 0.45 * rng2) and (c3 < o3) and (o3 > c2) and (o2 < c3 < mid2):
        bearish.append(("DARK_CLOUD_COVER", "Cubierta de Nube Oscura (Dark Cloud Cover)"))

    # 4. Hammer (Martillo) / Dragonfly Doji tras caída
    if after_pullback and (lower3 >= max(2.0 * max(body3, 0.001), 0.55 * rng3)) and (upper3 <= 0.22 * rng3):
        if body3 <= 0.10 * rng3:
            bullish.append(("DRAGONFLY_DOJI", "Doji Libélula en Soporte (Dragonfly Doji)"))
        else:
            bullish.append(("HAMMER", "Martillo Alcista (Hammer)"))

    # 5. Bullish Harami tras caída
    if after_pullback and (c2 < o2) and (body2 > 0.50 * rng2) and (c3 > o3) and (c3 < o2) and (o3 > c2):
        bullish.append(("BULLISH_HARAMI", "Harami Alcista"))

    # 6. Shooting Star (Estrella Fugaz) tras subida
    if after_rally and (upper3 >= max(2.0 * max(body3, 0.001), 0.55 * rng3)) and (lower3 <= 0.22 * rng3):
        bearish.append(("SHOOTING_STAR", "Estrella Fugaz Bajista (Shooting Star)"))

    if bearish and not bullish:
        bias = "BEARISH"
        prim_code, prim_lbl = bearish[0]
    elif bullish and not bearish:
        bias = "BULLISH"
        prim_code, prim_lbl = bullish[0]
    elif bullish and bearish:
        # Priorizar la envolvente o patrón de 3 velas más fuerte
        bias = "BEARISH" if bearish[0][0] in ("BEARISH_ENGULFING", "EVENING_STAR") else "BULLISH"
        prim_code, prim_lbl = bearish[0] if bias == "BEARISH" else bullish[0]
    else:
        bias = "NEUTRAL"
        prim_code, prim_lbl = None, None

    return {
        "bias": bias,
        "bullish_patterns": [{"code": c, "label": l} for c, l in bullish],
        "bearish_patterns": [{"code": c, "label": l} for c, l in bearish],
        "primary_pattern": prim_code,
        "primary_label": prim_lbl,
    }


def confirm_hourly_entry(
    df_1h: Optional[pd.DataFrame],
    neckline: Optional[float] = None,
) -> dict[str, Any]:
    """
    Validación táctica en velas horarias (1H):
    Confirma que el precio mantiene fuerza sobre EMA20_1H (y neckline si aplica)
    sin sobrecompra extrema ni rechazo bajista fuerte en la última vela horaria.
    """
    df = _clean_ohlcv(df_1h)
    if df.empty or len(df) < 20:
        return {
            "available": False,
            "confirmed": False,
            "reason": "Sin velas horarias (1H) suficientes para confirmar momento de entrada.",
        }

    close = df["Close"]
    open_ = df["Open"]
    high = df["High"]
    low = df["Low"]

    ema20 = compute_ema(close, 20)
    ema9 = compute_ema(close, 9)
    rsi14 = compute_rsi(close, 14)

    curr_close = float(close.iloc[-1])
    curr_open = float(open_.iloc[-1])
    curr_high = float(high.iloc[-1])
    curr_low = float(low.iloc[-1])
    prev_close = float(close.iloc[-2]) if len(close) >= 2 else curr_close
    prev_low = float(low.iloc[-2]) if len(low) >= 2 else curr_low
    c_ema20 = float(ema20.iloc[-1])
    c_ema9 = float(ema9.iloc[-1])
    c_rsi = float(rsi14.iloc[-1])

    prev_rsi = float(rsi14.iloc[-2]) if len(rsi14) >= 2 else c_rsi

    rng = max(0.0001, curr_high - curr_low)
    upper_wick_ratio = (curr_high - max(curr_open, curr_close)) / rng

    above_ema20 = curr_close >= c_ema20
    early_hourly_turn = bool(
        curr_close >= c_ema9
        and curr_close > prev_close
        and curr_low >= (prev_low * 0.998)
        and c_rsi >= max(22.0, prev_rsi)
    )
    momentum_1h_ok = bool(above_ema20 or early_hourly_turn)
    above_neckline = True if (neckline is None or neckline <= 0) else (curr_close >= neckline)
    not_overbought = c_rsi <= 76.0
    no_strong_rejection = upper_wick_ratio <= 0.55 and (curr_close >= curr_open * 0.994)

    confirmed = bool(momentum_1h_ok and above_neckline and not_overbought and no_strong_rejection)
    if confirmed:
        if above_ema20:
            reason = f"Confirmación 1H OK: cierre ${curr_close:.2f} >= EMA20_1H ${c_ema20:.2f}, RSI_1H {c_rsi:.1f}."
        else:
            reason = f"Giro temprano 1H OK: cierre ${curr_close:.2f} >= EMA9_1H ${c_ema9:.2f} con mínimo creciente, RSI_1H {c_rsi:.1f}."
    else:
        fails = []
        if not above_neckline and neckline:
            fails.append(f"bajo neckline ${neckline:.2f}")
        if not momentum_1h_ok:
            fails.append(f"bajo EMA20_1H ${c_ema20:.2f} y sin giro sobre EMA9_1H ${c_ema9:.2f}")
        if not not_overbought:
            fails.append(f"RSI_1H sobrecomprado ({c_rsi:.1f})")
        if not no_strong_rejection:
            fails.append("rechazo bajista en vela 1H")
        reason = "Esperando confirmación 1H: " + ", ".join(fails) + "."

    return {
        "available": True,
        "confirmed": confirmed,
        "hourly_close": round(curr_close, 2),
        "hourly_ema20": round(c_ema20, 2),
        "hourly_rsi": round(c_rsi, 1),
        "reason": reason,
    }


def analyze_chart_patterns(
    df_daily: pd.DataFrame,
    df_1h: Optional[pd.DataFrame] = None,
    params: Optional[dict[str, Any]] = None,
    curr_price: Optional[float] = None,
    atr_14: Optional[float] = None,
) -> dict[str, Any]:
    """
    Ejecuta la batería completa de Análisis Técnico Chartista sobre 1D + confirmación 1H:
    - Estructura de tendencia por acción del precio (Impulsos y Correcciones Dow: Alcista / Lateral / Bajista).
    - Zonas estáticas de Soporte y Resistencia multi-toque (con polaridad resistencia -> soporte).
    - Figuras alcistas (HCHi, Doble/Triple Suelo, Consolidación, Triángulo Ascendente, Bandera Alcista).
    - Figuras bajistas de veto (HCH Bajista, Doble/Triple Techo, Triángulo Descendente).
    - Patrones de Velas Japonesas (1D y 1H).
    """
    dow_trend = analyze_dow_trend_structure(df_daily, params=params)
    sr_zones = detect_support_resistance_zones(df_daily, curr_price=curr_price, atr_14=atr_14, params=params)
    candles_1d = detect_candlestick_patterns(df_daily)
    candles_1h = detect_candlestick_patterns(df_1h) if df_1h is not None else {"bias": "NEUTRAL", "bullish_patterns": [], "bearish_patterns": [], "primary_pattern": None, "primary_label": None}

    bullish_candidates: list[dict[str, Any]] = []
    for detector in (
        detect_inverse_head_and_shoulders,
        detect_double_or_triple_bottom,
        detect_consolidation_breakout,
        detect_bull_flag_or_ascending_triangle,
    ):
        res = detector(df_daily, params=params)
        if res is not None:
            res.setdefault("direction", "BULLISH")
            bullish_candidates.append(res)

    bearish_candidates: list[dict[str, Any]] = []
    for b_detector in (
        detect_head_and_shoulders_top,
        detect_double_or_triple_top,
        detect_descending_triangle_breakdown,
    ):
        b_res = b_detector(df_daily, params=params)
        if b_res is not None:
            bearish_candidates.append(b_res)

    bearish_candidates.sort(
        key=lambda x: (1 if x["status"] == "CONFIRMED" else 0, x["confidence"]),
        reverse=True,
    )
    best_bearish = bearish_candidates[0] if bearish_candidates else None

    bullish_candidates.sort(
        key=lambda x: (1 if x["status"] == "CONFIRMED" else 0, x["confidence"]),
        reverse=True,
    )
    best_bullish = bullish_candidates[0] if bullish_candidates else None

    neckline_ref = best_bullish.get("neckline") if best_bullish else None
    hourly = confirm_hourly_entry(df_1h, neckline=neckline_ref) if df_1h is not None else {
        "available": False,
        "confirmed": False,
        "reason": "Sin datos 1H.",
    }

    return {
        "has_pattern": best_bullish is not None,
        "best_pattern": best_bullish,
        "all_patterns": bullish_candidates,
        "pattern_status": best_bullish["status"] if best_bullish else "NONE",
        "bearish_pattern": best_bearish,
        "all_bearish_patterns": bearish_candidates,
        "dow_trend": dow_trend,
        "support_resistance": sr_zones,
        "candlesticks_1d": candles_1d,
        "candlesticks_1h": candles_1h,
        "hourly_confirmation": hourly,
    }
