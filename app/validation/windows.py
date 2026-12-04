"""Walk-forward window plan. Calendar-month arithmetic, half-open intervals."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List

import pandas as pd

from validation.profiles import Profile

DAYS_PER_MONTH = 30.4375


class InsufficientSpan(ValueError):
    pass


@dataclass(frozen=True)
class Window:
    is_start: pd.Timestamp
    is_end: pd.Timestamp
    oos_start: pd.Timestamp
    oos_end: pd.Timestamp

    @property
    def is_days(self) -> int:
        return (self.is_end - self.is_start).days

    @property
    def oos_days(self) -> int:
        return (self.oos_end - self.oos_start).days


def is_months(dof_used: int, profile: Profile) -> int:
    """In-sample length in months: long enough that lookbacks stay under the DoF limit."""
    limit = profile.get("dof.max_ratio")
    years = max(profile.get("wfa.is_years_min"), dof_used / limit / 365)
    months = math.ceil(years * 2 - 1e-12) * 6
    if dof_used / (months * DAYS_PER_MONTH) >= limit:
        months += 6
    return months


def build_windows(data_start, end_exclusive, is_m: int, oos_m: int, warmup_days: int) -> List[Window]:
    """Anchored at the end and walked backwards while warm-up still fits. Oldest first."""
    data_start, t = pd.Timestamp(data_start), pd.Timestamp(end_exclusive)
    out: List[Window] = []
    while True:
        oos_start = t - pd.DateOffset(months=oos_m)
        is_start = oos_start - pd.DateOffset(months=is_m)
        if is_start - pd.Timedelta(days=warmup_days) < data_start:
            break
        out.append(Window(is_start, oos_start, oos_start, t))
        t = oos_start
    return out[::-1]


def require_windows(windows: List[Window]) -> List[Window]:
    if len(windows) < 2:
        raise InsufficientSpan(f"insufficient_span: the data supports {len(windows)} window(s); 2 are required")
    return windows
