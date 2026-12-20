import asyncio
import json
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger("quant-engine.alpaca-stream")


def _is_real_alpaca_key(api_key: str, secret_key: str) -> bool:
    if not api_key or not secret_key:
        return False
    placeholders = ("TU_API_KEY", "TU_SECRET_KEY", "SIMULACION", "YOUR_API_KEY", "XXXX")
    up_k = api_key.upper()
    up_s = secret_key.upper()
    return not any(p in up_k or p in up_s for p in placeholders)


def _enum_or_str(val: Any, lower: bool = True) -> str:
    if val is None:
        return ""
    raw = val.value if hasattr(val, "value") else str(val)
    text = str(raw).strip()
    return text.lower() if lower else text


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num
    except (TypeError, ValueError):
        return None


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def normalize_trade_update(data: Any, seq: int) -> dict[str, Any]:
    """
    Normaliza un objeto `TradeUpdate` de alpaca-py (o un dict equivalente)
    en un payload serializable JSON estable para `/ws/live` y auditoría.
    """
    event_name = _enum_or_str(_get_field(data, "event"), lower=True) or "unknown"
    order = _get_field(data, "order") or {}

    symbol = _enum_or_str(_get_field(order, "symbol"), lower=False).upper()
    order_id = str(_get_field(order, "id") or "")
    client_order_id = str(_get_field(order, "client_order_id") or "")
    side = _enum_or_str(_get_field(order, "side"), lower=True)
    order_type = _enum_or_str(
        _get_field(order, "order_type") or _get_field(order, "type"),
        lower=True,
    )
    order_class = _enum_or_str(_get_field(order, "order_class"), lower=True)
    status = _enum_or_str(_get_field(order, "status"), lower=True)

    event_qty = _safe_float(_get_field(data, "qty"))
    order_qty = _safe_float(_get_field(order, "qty"))
    filled_qty = _safe_float(_get_field(order, "filled_qty"))
    effective_qty = event_qty if event_qty is not None else (filled_qty if filled_qty is not None else order_qty)

    event_price = _safe_float(_get_field(data, "price"))
    filled_avg_price = _safe_float(_get_field(order, "filled_avg_price"))
    limit_price = _safe_float(_get_field(order, "limit_price"))
    stop_price = _safe_float(_get_field(order, "stop_price"))
    effective_price = (
        event_price
        if event_price is not None
        else (
            filled_avg_price
            if filled_avg_price is not None
            else (limit_price if limit_price is not None else stop_price)
        )
    )

    position_qty = _safe_float(_get_field(data, "position_qty"))
    exec_id_raw = _get_field(data, "execution_id")
    execution_id = str(exec_id_raw) if exec_id_raw else None

    ts_raw = _get_field(data, "timestamp")
    if isinstance(ts_raw, datetime):
        if ts_raw.tzinfo is None:
            ts_raw = ts_raw.replace(tzinfo=timezone.utc)
        timestamp_iso = ts_raw.isoformat()
    elif isinstance(ts_raw, str) and ts_raw.strip():
        timestamp_iso = ts_raw.strip()
    else:
        timestamp_iso = datetime.now(timezone.utc).isoformat()

    return {
        "seq": seq,
        "event": event_name,
        "execution_id": execution_id,
        "symbol": symbol,
        "order_id": order_id,
        "client_order_id": client_order_id,
        "side": side,
        "order_type": order_type,
        "order_class": order_class,
        "status": status,
        "qty": effective_qty,
        "order_qty": order_qty,
        "filled_qty": filled_qty,
        "price": effective_price,
        "filled_avg_price": filled_avg_price,
        "limit_price": limit_price,
        "stop_price": stop_price,
        "position_qty": position_qty,
        "timestamp": timestamp_iso,
    }


def _default_stream_factory(api_key: str, secret_key: str, paper: bool) -> Any:
    from alpaca.trading.stream import TradingStream

    return TradingStream(api_key, secret_key, paper=paper, raw_data=False)


class AlpacaTradeStreamHub:
    """
    Supervisor asíncrono del stream `trade_updates` de Alpaca (`TradingStream`).

    Evita el bucle cerrado (`0.01s`) de `_run_forever()` en `alpaca-py 0.30.1`
    gestionando explícitamente el ciclo `_start_ws()` + `recv()` con:
    - Backoff exponencial ante caídas de red o mantenimiento del broker.
    - Pausa segura (60s o hasta cambio de credenciales) ante error de autenticación.
    - Reconexión en caliente cuando `POST /alpaca/credentials` actualiza claves.
    - Despertador instantáneo (`<5 ms`) para todos los clientes `/ws/live`.
    """

    def __init__(
        self,
        stream_factory: Optional[Callable[[str, str, bool], Any]] = None,
        max_events_buffer: int = 200,
    ) -> None:
        self._stream_factory = stream_factory or _default_stream_factory
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events_buffer)
        self.latest_seq: int = 0
        self.connected: bool = False
        self.running: bool = False
        self.mode: str = "IDLE"
        self.subscribed_streams: list[str] = []
        self.connected_at: Optional[str] = None
        self.last_event_at: Optional[str] = None
        self.reconnect_attempts: int = 0
        self.last_error: Optional[str] = None

        self._config_loader: Optional[Callable[[], dict[str, Any]]] = None
        self._on_event_callback: Optional[Callable[[dict[str, Any]], Awaitable[None]]] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_evt: Optional[asyncio.Event] = None
        self._reload_evt: Optional[asyncio.Event] = None
        self._wakeup_waiters: set[asyncio.Event] = set()
        self._bg_callback_tasks: set[asyncio.Task[None]] = set()

    def set_event_callback(self, callback: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._on_event_callback = callback

    def start(self, config_loader: Callable[[], dict[str, Any]]) -> asyncio.Task[None]:
        if self._task is not None and not self._task.done():
            return self._task
        self._config_loader = config_loader
        self._stop_evt = asyncio.Event()
        self._reload_evt = asyncio.Event()
        self.running = True
        self._task = asyncio.create_task(self._supervisor_loop(), name="alpaca-trading-stream")
        return self._task

    async def stop(self) -> None:
        self.running = False
        if self._stop_evt is not None:
            self._stop_evt.set()
        if self._reload_evt is not None:
            self._reload_evt.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        for cb_task in list(self._bg_callback_tasks):
            cb_task.cancel()
        if self._bg_callback_tasks:
            await asyncio.gather(*self._bg_callback_tasks, return_exceptions=True)
            self._bg_callback_tasks.clear()
        self.connected = False

    def notify_credentials_updated(self) -> None:
        """Fuerza reconexión inmediata tras actualizar claves en `/alpaca/credentials`."""
        if self._reload_evt is not None:
            self._reload_evt.set()

    async def ingest_trade_update(self, data: Any) -> dict[str, Any]:
        """Normaliza, almacena, despierta a `/ws/live` y lanza el callback asíncrono."""
        self.latest_seq += 1
        normalized = normalize_trade_update(data, seq=self.latest_seq)
        self._events.append(normalized)
        self.last_event_at = normalized["timestamp"]

        for waiter in list(self._wakeup_waiters):
            waiter.set()

        if self._on_event_callback is not None:
            task = asyncio.create_task(self._run_callback_safe(normalized))
            self._bg_callback_tasks.add(task)
            task.add_done_callback(self._bg_callback_tasks.discard)

        return normalized

    async def _run_callback_safe(self, payload: dict[str, Any]) -> None:
        if self._on_event_callback is None:
            return
        try:
            await self._on_event_callback(payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f"[ALPACA STREAM] Error en callback post-evento ({payload.get('event')} {payload.get('symbol')}): {exc}")

    def events_since(self, after_seq: int) -> list[dict[str, Any]]:
        if after_seq >= self.latest_seq:
            return []
        return [ev for ev in self._events if ev["seq"] > after_seq]

    def recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        items = list(self._events)
        items.reverse()
        return items[: max(1, limit)]

    async def wait_for_event(self, after_seq: int, timeout: float = 2.0) -> bool:
        """
        Espera hasta `timeout` segundos o retorna inmediatamente `True` si llega
        un nuevo `trade_update` con `seq > after_seq`.
        """
        if self.latest_seq > after_seq:
            return True
        waiter = asyncio.Event()
        self._wakeup_waiters.add(waiter)
        try:
            if self.latest_seq > after_seq:
                return True
            await asyncio.wait_for(waiter.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            self._wakeup_waiters.discard(waiter)

    def get_status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "connected": self.connected,
            "mode": self.mode,
            "subscribed_streams": list(self.subscribed_streams),
            "connected_at": self.connected_at,
            "last_event_at": self.last_event_at,
            "total_events_received": self.latest_seq,
            "reconnect_attempts": self.reconnect_attempts,
            "last_error": self.last_error,
        }

    async def _wait_interruptible(self, seconds: float) -> None:
        """Espera hasta `seconds` interrumpible por parada del servidor o recarga de claves."""
        stop_evt = self._stop_evt
        reload_evt = self._reload_evt
        if stop_evt is None or reload_evt is None:
            await asyncio.sleep(seconds)
            return
        if stop_evt.is_set() or reload_evt.is_set():
            return

        stop_wait = asyncio.create_task(stop_evt.wait())
        reload_wait = asyncio.create_task(reload_evt.wait())
        try:
            await asyncio.wait(
                {stop_wait, reload_wait},
                timeout=max(0.05, seconds),
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for w in (stop_wait, reload_wait):
                if not w.done():
                    w.cancel()
            await asyncio.gather(stop_wait, reload_wait, return_exceptions=True)

    async def _supervisor_loop(self) -> None:
        attempt = 0
        stop_evt = self._stop_evt
        reload_evt = self._reload_evt
        try:
            while stop_evt is not None and not stop_evt.is_set():
                if reload_evt is not None and reload_evt.is_set():
                    reload_evt.clear()
                    attempt = 0

                cfg = self._config_loader() if self._config_loader else {}
                api_key = str(cfg.get("alpaca_api_key") or "").strip()
                secret_key = str(cfg.get("alpaca_secret_key") or "").strip()
                paper = bool(cfg.get("alpaca_paper", True))

                if not _is_real_alpaca_key(api_key, secret_key):
                    self.connected = False
                    self.mode = "SIMULATION_FALLBACK"
                    self.subscribed_streams = []
                    self.last_error = None
                    await self._wait_interruptible(30.0)
                    continue

                stream = None
                try:
                    stream = self._stream_factory(api_key, secret_key, paper)
                    stream.subscribe_trade_updates(self.ingest_trade_update)
                    await asyncio.wait_for(stream._start_ws(), timeout=20.0)

                    self.connected = True
                    self.mode = "LIVE_PAPER" if paper else "LIVE_BROKER"
                    self.subscribed_streams = ["trade_updates"]
                    self.connected_at = datetime.now(timezone.utc).isoformat()
                    self.last_error = None
                    attempt = 0
                    self.reconnect_attempts = 0
                    logger.info(f"[ALPACA STREAM] Conectado en tiempo real ({self.mode}) -> trade_updates activo.")

                    while not stop_evt.is_set() and (reload_evt is None or not reload_evt.is_set()):
                        try:
                            raw = await asyncio.wait_for(stream._ws.recv(), timeout=4.0)
                        except asyncio.TimeoutError:
                            continue
                        if raw is None:
                            break
                        msg = json.loads(raw)
                        if isinstance(msg, dict) and msg.get("stream") == "listening":
                            streams = msg.get("data", {}).get("streams")
                            if isinstance(streams, list):
                                self.subscribed_streams = [str(s) for s in streams]
                            continue
                        await stream._dispatch(msg)

                except asyncio.CancelledError:
                    raise
                except ValueError as auth_exc:
                    self.connected = False
                    self.last_error = f"AUTH_ERROR: {auth_exc}"
                    logger.warning(
                        f"[ALPACA STREAM] Autenticación rechazada ({auth_exc}). "
                        "En espera 60s o hasta actualización de credenciales."
                    )
                    await self._wait_interruptible(60.0)
                except Exception as exc:
                    attempt += 1
                    self.connected = False
                    self.reconnect_attempts = attempt
                    self.last_error = str(exc)
                    delay = min(30.0, 1.5 * (1.8 ** min(attempt, 6)))
                    logger.warning(
                        f"[ALPACA STREAM] Desconexión detectada ({exc}). "
                        f"Reintentando en {delay:.1f}s (intento #{attempt})..."
                    )
                    await self._wait_interruptible(delay)
                finally:
                    self.connected = False
                    if stream is not None:
                        try:
                            await asyncio.wait_for(stream.close(), timeout=5.0)
                        except Exception:
                            pass
        except asyncio.CancelledError:
            self.connected = False
            raise
        finally:
            self.connected = False
            self.running = False


alpaca_stream_hub = AlpacaTradeStreamHub()
