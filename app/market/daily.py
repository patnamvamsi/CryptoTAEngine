"""Daily series. Days without a bar are skipped.

A bar's day is its UTC calendar date, except on us_futures, where it is the CME trade date
(the session opening 18:00 New York belongs to the next trading day). Without that, an
intraday futures session would be split at UTC midnight and the Sunday-evening open would
make a day of its own. Daily futures bars are already labelled 00:00 UTC of the trade date,
so both rules give the same days on them.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

_AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def day_labels(index, exchange: Optional[str] = None) -> pd.DatetimeIndex:
    """00:00 (naive UTC) of each bar's day."""
    index = pd.DatetimeIndex(index)
    if exchange == "us_futures":
        from data import us_futures
        return us_futures.trade_date_index(index)
    return index.normalize()


def period_edge(ts, exchange: Optional[str] = None) -> pd.Timestamp:
    """Where a period that starts on the day of ``ts`` begins in bar time. us_futures: the
    session open of that trade date (18:00 New York the evening before), so a boundary at
    00:00 UTC does not cut a session in two; elsewhere ``ts`` itself."""
    ts = pd.Timestamp(ts)
    if exchange != "us_futures":
        return ts
    from data import us_futures
    naive = ts.tz_convert("UTC").tz_localize(None) if ts.tzinfo is not None else ts
    day = us_futures.next_trading_day(naive.date()) if naive == naive.normalize() else us_futures.trade_date(naive)
    return pd.Timestamp(us_futures.session_bounds_utc(day)[0])


def to_daily(bars: pd.DataFrame, exchange: Optional[str] = None) -> pd.DataFrame:
    out = bars.groupby(day_labels(bars.index, exchange)).agg(_AGG)
    out.index.name = "timestamp"
    return out


def daily_equity(equity: pd.Series, exchange: Optional[str] = None) -> pd.Series:
    """Last value of each day."""
    return equity.groupby(day_labels(equity.index, exchange)).last()


def daily_returns(equity, initial: float, exchange: Optional[str] = None) -> pd.Series:
    series = pd.Series(equity, dtype="float64")
    if isinstance(series.index, pd.DatetimeIndex):
        series = daily_equity(series, exchange)
    returns = series / series.shift(1) - 1.0
    if len(series):
        returns.iloc[0] = series.iloc[0] / initial - 1.0
    return returns
