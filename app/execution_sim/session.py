"""Sessions and time of day (file 13 C4)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.daily import day_labels

APPLIES_TO = ("entries",)


def _clock(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))


@dataclass(frozen=True)
class SessionWindow:
    """Bars whose OPEN time is in [start, end) in ``tz`` are inside the window."""

    start: str = "09:30"
    end: str = "13:30"
    tz: str = "UTC"
    applies_to: str = "entries"

    def __post_init__(self):
        if self.applies_to not in APPLIES_TO:
            raise ValueError(f"session applies_to must be one of {APPLIES_TO}")
        ZoneInfo(self.tz)
        if _clock(self.start) >= _clock(self.end):
            raise ValueError("session start must be before end")

    def inside(self, ts) -> bool:
        ts = pd.Timestamp(ts)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        local = ts.tz_convert(ZoneInfo(self.tz)).time()
        return _clock(self.start) <= local < _clock(self.end)


def daily_session_end(index: pd.DatetimeIndex, exchange: Optional[str] = None) -> np.ndarray:
    """True for the last bar of each UTC day (crypto), each NSE trading day, or each CME
    trade date (us_futures, market/daily.py day_labels).

    The next bar belonging to another calendar date marks the end; the final bar of
    the data is only the end when the data stops on a day boundary, which cannot be
    known, so it is reported as not an end.
    """
    dates = np.asarray(day_labels(index, exchange))
    end = np.zeros(len(dates), dtype=bool)
    end[:-1] = dates[1:] != dates[:-1]
    return end
