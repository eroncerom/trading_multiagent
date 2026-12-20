"""
Escudo Determinista de Calendario de Earnings (< 48 horas) — 0 tokens LLM.

Consulta la fecha oficial de próximos resultados corporativos vía Yahoo Finance con caché
en memoria de 24 horas (thread-safe) para impedir entradas justo antes de un gap binario
de earnings, incluso cuando la API de Gemini devuelva HTTP 429 o timeout.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timezone
from typing import Any, Optional

import pandas as pd
import yfinance as yf

logger = logging.getLogger("quant-engine.earnings-guard")

_CACHE_LOCK = threading.Lock()
# ticker -> (fetched_monotonic, ttl_seconds, next_earnings_dt_utc | None)
_EARNINGS_CACHE: dict[str, tuple[float, float, Optional[datetime]]] = {}
_SUCCESS_TTL_SECONDS = 86400.0  # 24 horas
_MISS_TTL_SECONDS = 7200.0      # 2 horas si Yahoo no devolvió calendario


def _coerce_to_utc_datetime(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        dt = val.to_pydatetime()
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    if isinstance(val, date):
        # Fijar mediodía UTC (08:00 ET aprox.) para comparar fechas de earnings sin hora exacta
        return datetime(val.year, val.month, val.day, 12, 0, tzinfo=timezone.utc)
    try:
        ts = pd.Timestamp(str(val))
        if pd.isna(ts):
            return None
        dt = ts.to_pydatetime()
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except Exception:
        return None


def _extract_next_earnings_from_calendar(cal: Any, ref_now: datetime) -> Optional[datetime]:
    """Extrae la fecha de próximos earnings más cercana a `ref_now` desde `Ticker.calendar`."""
    candidates: list[datetime] = []
    if cal is None:
        return None

    if isinstance(cal, dict):
        raw_vals = cal.get("Earnings Date") or cal.get("earningsDate")
        if isinstance(raw_vals, (list, tuple)):
            for item in raw_vals:
                dt = _coerce_to_utc_datetime(item)
                if dt is not None:
                    candidates.append(dt)
        else:
            dt = _coerce_to_utc_datetime(raw_vals)
            if dt is not None:
                candidates.append(dt)
    elif isinstance(cal, pd.DataFrame) and not cal.empty:
        for key in ("Earnings Date", "earningsDate"):
            if key in cal.index:
                row = cal.loc[key]
                vals = row.values.tolist() if hasattr(row, "values") else [row]
                for item in vals:
                    dt = _coerce_to_utc_datetime(item)
                    if dt is not None:
                        candidates.append(dt)
            elif key in cal.columns:
                for item in cal[key].dropna().tolist():
                    dt = _coerce_to_utc_datetime(item)
                    if dt is not None:
                        candidates.append(dt)

    # Conservar fechas de hoy en adelante (tolerancia -12h por resultados publicados hoy antes de apertura)
    future = [dt for dt in candidates if (dt - ref_now).total_seconds() >= -12 * 3600]
    if not future:
        return None
    future.sort()
    return future[0]


def _fetch_next_earnings_utc(ticker: str, ref_now: datetime) -> Optional[datetime]:
    """Consulta Yahoo Finance con caché thread-safe de 24h."""
    sym = ticker.strip().upper()
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        hit = _EARNINGS_CACHE.get(sym)
        if hit and (now_mono - hit[0]) < hit[1]:
            return hit[2]

    next_dt: Optional[datetime] = None
    ttl = _MISS_TTL_SECONDS
    try:
        tk = yf.Ticker(sym)
        cal = getattr(tk, "calendar", None)
        next_dt = _extract_next_earnings_from_calendar(cal, ref_now)
        ttl = _SUCCESS_TTL_SECONDS if next_dt is not None else _MISS_TTL_SECONDS
    except Exception as exc:
        logger.debug(f"[EarningsGuard] Sin calendario para {sym}: {exc}")

    with _CACHE_LOCK:
        _EARNINGS_CACHE[sym] = (time.monotonic(), ttl, next_dt)
    return next_dt


def evaluate_earnings_blackout(
    next_earnings_utc: Optional[datetime],
    blackout_hours: float = 48.0,
    now_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Evalúa de forma determinista si `next_earnings_utc` cae dentro de la ventana de veto."""
    ref_now = now_utc or datetime.now(timezone.utc)
    if next_earnings_utc is None:
        return {
            "checked": True,
            "next_earnings_date": None,
            "hours_to_earnings": None,
            "days_to_earnings": None,
            "blackout_active": False,
            "blackout_hours": float(blackout_hours),
            "reason": None,
        }

    delta_hours = (next_earnings_utc - ref_now).total_seconds() / 3600.0
    days_rem = max(0, int(round(delta_hours / 24.0)))
    date_str = next_earnings_utc.strftime("%Y-%m-%d")
    blackout_active = bool(-6.0 <= delta_hours <= float(blackout_hours))
    reason = (
        f"Escudo Earnings (<{int(blackout_hours)}h): presentación de resultados prevista el {date_str} "
        f"(en ~{max(0, int(round(delta_hours)))}h)."
        if blackout_active
        else None
    )
    return {
        "checked": True,
        "next_earnings_date": date_str,
        "hours_to_earnings": round(delta_hours, 1),
        "days_to_earnings": days_rem,
        "blackout_active": blackout_active,
        "blackout_hours": float(blackout_hours),
        "reason": reason,
    }


def get_earnings_guard_info(
    ticker: str,
    blackout_hours: float = 48.0,
    now_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Punto de entrada principal: devuelve estado de Earnings (cacheado 24h) para un ticker."""
    ref_now = now_utc or datetime.now(timezone.utc)
    next_dt = _fetch_next_earnings_utc(ticker, ref_now)
    return evaluate_earnings_blackout(next_dt, blackout_hours=blackout_hours, now_utc=ref_now)
