"""Conversion between days and bars. Windows are declared in days."""
from __future__ import annotations

BARS_PER_DAY = {
    "binance": {"1m": 1440, "5m": 288, "30m": 48, "1h": 24, "4h": 6, "1d": 1},
    "zerodha": {"1m": 375, "1h": 6, "1d": 1},
    # regular hours 09:30-16:00 New York, buckets anchored at the open (data/us_market.py)
    "us_equity": {"1m": 390, "5m": 78, "15m": 26, "30m": 13, "1h": 7, "4h": 2, "1d": 1},
}
PERIODS_PER_YEAR = {"binance": 365, "zerodha": 252, "us_equity": 252}
# Venues that trade whole shares and count warm-up in sessions, not calendar days.
SESSION_VENUES = ("zerodha", "us_equity")


def bars_per_day(exchange: str, timeframe: str) -> int:
    try:
        return BARS_PER_DAY[exchange][timeframe]
    except KeyError:
        raise ValueError(f"unsupported exchange/timeframe: {exchange}/{timeframe}") from None


def days_to_bars(days: float, exchange: str, timeframe: str) -> int:
    return max(1, round(days * bars_per_day(exchange, timeframe)))
