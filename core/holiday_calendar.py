from datetime import date, datetime
from typing import Set

from pytz import timezone

NSE_TZ = timezone("Asia/Kolkata")

# NSE fixed-date holidays — valid every year.
# Lunar/religious holidays (e.g. Diwali, Holi, Muharram) shift annually
# and must be added manually for each specific year.
NSE_HOLIDAYS: Set[tuple] = {
    (1, 26),   # Republic Day
    (8, 15),   # Independence Day
    (10, 2),   # Mahatma Gandhi Jayanti
    (12, 25),  # Christmas
}


def is_holiday(dt: datetime) -> bool:
    """Return True if dt falls on an NSE holiday."""
    if dt.tzinfo is None:
        dt = NSE_TZ.localize(dt)
    else:
        dt = dt.astimezone(NSE_TZ)
    return (dt.month, dt.day) in NSE_HOLIDAYS


def next_trading_day(dt: datetime) -> date:
    """Return the next trading day after dt."""
    if dt.tzinfo is None:
        dt = NSE_TZ.localize(dt)
    else:
        dt = dt.astimezone(NSE_TZ)
    candidate = dt.date()
    for _ in range(14):
        candidate += __import__("datetime").timedelta(days=1)
        if candidate.weekday() < 5 and (candidate.month, candidate.day) not in NSE_HOLIDAYS:
            return candidate
    return candidate
