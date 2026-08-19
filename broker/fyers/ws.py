import time
import logging
import threading
from typing import Callable, Dict, List, Optional, Set
from datetime import datetime

import pytz

IST = pytz.timezone("Asia/Kolkata")

logger = logging.getLogger(__name__)

_STALE_TICK_TIMEOUT = 30  # seconds without a tick → force reconnect


class FyersWebSocket:
    """FYERS SDK-backed live data feed with reconnect, health, and dedup."""

    def __init__(self, access_token: str, app_id: str):
        self._token = access_token
        self._app_id = app_id
        self._socket = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._subscribed: Set[str] = set()
        self._last_seq: Dict[str, int] = {}
        self._prev_volume: Dict[str, float] = {}
        self._on_tick: Optional[Callable] = None
        self._on_error: Optional[Callable] = None
        self._on_connect: Optional[Callable] = None
        self._on_disconnect: Optional[Callable] = None
        self._lock = threading.Lock()
        self._last_tick_at: float = 0  # unlocked, monotonic time for stale detection
        self._stats = {
            "connected": False,
            "ticks_received": 0,
            "ticks_deduped": 0,
            "messages_received": 0,
            "last_message_at": 0,
            "last_tick_at": 0,
            "connected_at": 0,
            "reconnects": 0,
            "last_error": "",
            "last_subscribe_count": 0,
        }

    def set_callbacks(self, on_tick=None, on_error=None,
                      on_connect=None, on_disconnect=None):
        self._on_tick = on_tick
        self._on_error = on_error
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect

    def connect(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def disconnect(self):
        self._running = False
        if self._socket:
            try:
                self._socket.close_connection()
            except Exception as e:
                logger.debug(f"FYERS SDK close ignored: {e}")
        with self._lock:
            self._stats["connected"] = False

    def subscribe(self, symbols: List[str]):
        with self._lock:
            for sym in symbols:
                self._subscribed.add(sym)
            was_connected = self._stats["connected"]
        if self._socket and was_connected:
            self._send_subscribe()

    def unsubscribe(self, symbols: List[str]):
        with self._lock:
            for sym in symbols:
                self._subscribed.discard(sym)
            was_connected = self._stats["connected"]
        if self._socket and was_connected:
            try:
                self._socket.unsubscribe(symbols=symbols, data_type="SymbolUpdate")
            except Exception as e:
                self._record_error(f"unsubscribe: {e}")

    def health(self) -> Dict:
        with self._lock:
            return dict(self._stats)

    def _run(self):
        try:
            from fyers_apiv3.FyersWebsocket import data_ws

            self._socket = data_ws.FyersDataSocket(
                access_token=f"{self._app_id}:{self._token}",
                write_to_file=False,
                litemode=False,
                reconnect=True,
                on_message=self._on_sdk_message,
                on_error=self._on_sdk_error,
                on_connect=self._on_sdk_connect,
                on_close=self._on_sdk_close,
                reconnect_retry=50,
            )
            self._socket.connect()
            self._socket.keep_running()
        except Exception as e:
            self._record_error(f"connect: {e}")

    def _on_sdk_connect(self):
        logger.info("FYERS SDK WS connected")
        with self._lock:
            self._prev_volume.clear()
            self._stats["connected"] = True
            self._stats["connected_at"] = time.time()
        self._send_subscribe()
        if self._on_connect:
            self._on_connect()

    def _on_sdk_close(self, message=None):
        logger.info(f"FYERS SDK WS closed: {message}")
        with self._lock:
            self._stats["connected"] = False
            if self._running:
                self._stats["reconnects"] += 1
        if self._on_disconnect:
            self._on_disconnect()

    def _on_sdk_error(self, error):
        self._record_error(str(error))

    def check_stale(self) -> bool:
        """Check if connection is stale. Force close if no tick for >30s.
        Returns True if reconnection was triggered."""
        if not self._stats.get("connected"):
            return False
        age = time.time() - self._last_tick_at
        if age > _STALE_TICK_TIMEOUT and self._last_tick_at > 0:
            logger.warning(f"FYERS WS stale — no tick for {age:.0f}s. Force reconnecting...")
            with self._lock:
                self._stats["connected"] = False
            try:
                if self._socket:
                    self._socket.close_connection()
            except Exception:
                pass
            return True
        return False

    def _on_sdk_message(self, message: Dict):
        with self._lock:
            self._stats["messages_received"] += 1
            self._stats["last_message_at"] = time.time()

        if not isinstance(message, dict):
            logger.debug(f"FYERS non-dict message: {message}")
            return

        if "symbol" not in message or "ltp" not in message:
            logger.debug(f"FYERS control message: {message}")
            return

        self._process_tick(message)

    def _process_tick(self, tick: Dict):
        seq = tick.get("seq", tick.get("message_number", 0)) or 0
        exchange = tick.get("exchange", "")
        sym_base = tick.get("symbol") or tick.get("sym") or ""
        if not sym_base:
            return
        sym = f"{exchange}:{sym_base}" if exchange else sym_base

        with self._lock:
            last_seq = self._last_seq.get(sym, 0)
            if seq > 0 and seq <= last_seq:
                self._stats["ticks_deduped"] += 1
                return
            if seq > 0:
                self._last_seq[sym] = seq

            cum_vol = float(tick.get("vol_traded_today", 0) or 0)
            prev = self._prev_volume.get(sym)
            if prev is None:
                volume = 0
                if cum_vol > 0:
                    self._prev_volume[sym] = cum_vol
            elif cum_vol > 0:
                volume = max(0, cum_vol - prev)
                self._prev_volume[sym] = cum_vol
            else:
                volume = 0

            self._stats["ticks_received"] += 1
            self._stats["last_tick_at"] = time.time()
        self._last_tick_at = time.time()

        if self._on_tick:
            try:
                self._on_tick({
                    "symbol": sym,
                    "ltp": tick.get("ltp", 0),
                    "volume": volume,
                    "timestamp": self._tick_timestamp(tick),
                })
            except Exception as e:
                self._record_error(f"on_tick: {e}")

    def _send_subscribe(self):
        if not self._socket:
            return
        with self._lock:
            symbols = sorted(self._subscribed)
        for chunk in [symbols[i:i + 50] for i in range(0, len(symbols), 50)]:
            try:
                self._socket.subscribe(symbols=chunk, data_type="SymbolUpdate")
                with self._lock:
                    self._stats["last_subscribe_count"] += len(chunk)
            except Exception as e:
                self._record_error(f"subscribe: {e}")

    def _record_error(self, message: str):
        logger.warning(f"FYERS WS: {message}")
        with self._lock:
            self._stats["last_error"] = message
            self._stats["connected"] = False
        if self._on_error:
            self._on_error(message)

    @staticmethod
    def _tick_timestamp(tick: Dict) -> datetime:
        raw = tick.get("exch_feed_time") or tick.get("last_traded_time") or tick.get("timestamp")
        try:
            if raw:
                return datetime.fromtimestamp(float(raw), tz=IST).replace(tzinfo=None)
        except Exception:
            pass
        return datetime.now(IST).replace(tzinfo=None)
