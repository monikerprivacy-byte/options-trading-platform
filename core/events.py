import logging
import queue
import threading
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

EVENT_CANDLE_CLOSED = "candle_closed"

class EventBus:
    def __init__(self):
        self._subscribers: Dict[str, List[Callable]] = {}
        self._lock = threading.Lock()
        self._stream: queue.Queue = queue.Queue()

    def subscribe(self, event_type: str, callback: Callable):
        with self._lock:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: str, callback: Callable):
        with self._lock:
            subs = self._subscribers.get(event_type, [])
            if callback in subs:
                subs.remove(callback)

    def publish(self, event_type: str, data: Any = None):
        with self._lock:
            subs = list(self._subscribers.get(event_type, []))
            self._stream.put((event_type, data))
        for cb in subs:
            try:
                cb(data)
            except Exception as e:
                logger.exception(f"EventBus callback {getattr(cb, '__name__', cb)} failed: {e}")

    def stream(self, timeout: Optional[float] = None) -> Optional[tuple]:
        try:
            return self._stream.get(timeout=timeout)
        except queue.Empty:
            return None

    def has_subscribers(self, event_type: str) -> bool:
        with self._lock:
            return len(self._subscribers.get(event_type, [])) > 0


_BUS = EventBus()


def get_event_bus() -> EventBus:
    return _BUS
