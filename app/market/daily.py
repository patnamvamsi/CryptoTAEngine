"""Daily series on UTC calendar days. Days without a bar are skipped."""
from __future__ import annotations

import pandas as pd

_AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def to_daily(bars: pd.DataFrame) -> pd.DataFrame:
    out = bars.groupby(bars.index.normalize()).agg(_AGG)
    out.index.name = "timestamp"
    return out


def daily_equity(equity: pd.Series) -> pd.Series:
    """Last value of each UTC day."""
    return equity.groupby(equity.index.normalize()).last()


def daily_returns(equity, initial: float) -> pd.Series:
    series = pd.Series(equity, dtype="float64")
    if isinstance(series.index, pd.DatetimeIndex):
        series = daily_equity(series)
    returns = series / series.shift(1) - 1.0
    if len(series):
        returns.iloc[0] = series.iloc[0] / initial - 1.0
    return returns
