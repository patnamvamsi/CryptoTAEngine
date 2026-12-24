"""Bull and bear days from a 200-day average, and the trades made in each."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from market.daily import day_labels

from indicators import core
from validation.stats import profit_factor

SMA_DAYS = 200
_MAX_END_GAP = pd.Timedelta(days=7)


@dataclass(frozen=True)
class RegimeStats:
    bull_days: int = 0
    bear_days: int = 0
    bull_trades: int = 0
    bear_trades: int = 0
    bull_pf: Optional[float] = None
    bear_pf: Optional[float] = None
    regime_cycles: int = 0
    na_reason: Optional[str] = None


def regime_labels(daily_close: pd.Series) -> pd.Series:
    """+1 if the close is above its 200-day average, else -1; NaN during warm-up."""
    close = daily_close.to_numpy(dtype="float64")
    average = core.sma(close, SMA_DAYS)
    labels = np.where(np.isnan(average), np.nan, np.where(close > average, 1.0, -1.0))
    return pd.Series(labels, index=daily_close.index, name="regime")


def split_by_regime(daily_close: pd.Series, span, trades, exchange: Optional[str] = None) -> RegimeStats:
    """A trade takes the label of the last completed day before its entry date."""
    start, end = pd.Timestamp(span[0]), pd.Timestamp(span[1])
    labels = regime_labels(daily_close)
    inside = labels[(labels.index >= start) & (labels.index < end)]
    if inside.empty or end - inside.index[-1] > _MAX_END_GAP or inside.index[0] - start > _MAX_END_GAP:
        return RegimeStats(na_reason="regime series does not cover the span")
    if inside.isna().any():
        return RegimeStats(na_reason=f"fewer than {SMA_DAYS} days of history before part of the span")
    returns = {1.0: [], -1.0: []}
    for trade in trades:
        position = labels.index.searchsorted(day_labels([trade.entry_ts], exchange)[0], side="left") - 1
        if position < 0 or np.isnan(labels.iloc[position]):
            return RegimeStats(na_reason=f"no regime label before the trade of {trade.entry_ts}")
        returns[labels.iloc[position]].append(trade.ret)
    values = inside.to_numpy()
    return RegimeStats(
        bull_days=int((values == 1).sum()), bear_days=int((values == -1).sum()),
        bull_trades=len(returns[1.0]), bear_trades=len(returns[-1.0]),
        bull_pf=profit_factor(returns[1.0]), bear_pf=profit_factor(returns[-1.0]),
        regime_cycles=int((values[1:] != values[:-1]).sum()),
    )
