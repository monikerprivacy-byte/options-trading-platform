import time
import threading
from datetime import datetime, time as dtime, timedelta
from typing import Optional, Tuple

import pytz

from core.holiday_calendar import is_holiday

NSE_TZ = pytz.timezone("Asia/Kolkata")
MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)
WEEKEND_DAYS = {5, 6}  # Sat=5, Sun=6

_cache: dict = {}
_cache_lock = threading.Lock()
_CACHE_TTL = 30.0  # seconds


def _now_ist() -> datetime:
    return datetime.now(NSE_TZ)


def _clear_cache():
    with _cache_lock:
        _cache.clear()


def market_state(dt: Optional[datetime] = None) -> str:
    """Return one of: PRE_OPEN, OPEN, POST_CLOSE, WEEKEND, HOLIDAY."""
    if dt is None:
        dt = _now_ist()
    else:
        dt = dt.astimezone(NSE_TZ)

    if dt.weekday() in WEEKEND_DAYS:
        return "WEEKEND"

    if is_holiday(dt):
        return "HOLIDAY"

    t = dt.time()
    if t < MARKET_OPEN:
        return "PRE_OPEN"
    if MARKET_OPEN <= t <= MARKET_CLOSE:
        return "OPEN"
    return "POST_CLOSE"


def is_market_open(dt: Optional[datetime] = None, symbol: Optional[str] = None) -> bool:
    if symbol and symbol.endswith("-USD"):
        return True  # crypto trades 24/7
    return market_state(dt) == "OPEN"


def seconds_to_next_open(dt: Optional[datetime] = None) -> float:
    """Seconds until next market open (9:15 AM IST on a trading day)."""
    if dt is None:
        dt = _now_ist()
    else:
        dt = dt.astimezone(NSE_TZ)

    if market_state(dt) == "PRE_OPEN":
        today_open = dt.replace(hour=9, minute=15, second=0, microsecond=0)
        return (today_open - dt).total_seconds()

    # Next trading day at 9:15
    for days_ahead in range(1, 14):
        candidate = (dt + timedelta(days=days_ahead)).replace(
            hour=9, minute=15, second=0, microsecond=0
        )
        candidate = NSE_TZ.localize(candidate) if candidate.tzinfo is None else candidate
        cand_state = market_state(candidate)
        if cand_state not in ("WEEKEND", "HOLIDAY"):
            return (candidate - dt).total_seconds()
    return 24 * 3600  # fallback


def seconds_to_next_close(dt: Optional[datetime] = None) -> float:
    """Seconds until next market close (today at 15:30, or next trading day)."""
    if dt is None:
        dt = _now_ist()
    else:
        dt = dt.astimezone(NSE_TZ)

    state = market_state(dt)
    if state == "OPEN":
        today_close = dt.replace(hour=15, minute=30, second=0, microsecond=0)
        return (today_close - dt).total_seconds()

    if state == "PRE_OPEN":
        today_open = dt.replace(hour=9, minute=15, second=0, microsecond=0)
        today_close = dt.replace(hour=15, minute=30, second=0, microsecond=0)
        return (today_close - today_open).total_seconds() + (today_open - dt).total_seconds()

    # POST_CLOSE, HOLIDAY or WEEKEND: next trading day close
    for days_ahead in range(1, 14):
        candidate = (dt + timedelta(days=days_ahead)).replace(
            hour=15, minute=30, second=0, microsecond=0
        )
        candidate_tz = NSE_TZ.localize(candidate) if candidate.tzinfo is None else candidate
        cand_state = market_state(candidate_tz)
        if cand_state in ("OPEN", "PRE_OPEN"):
            return (candidate_tz - dt).total_seconds()
        if cand_state == "POST_CLOSE":
            continue
    return 24 * 3600
