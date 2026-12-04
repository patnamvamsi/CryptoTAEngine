"""'Daily' indicators on intraday bars: rolling daily bars ending at t, by phase (DEC-04)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from indicators import core


def rolling_daily_ohlcv(bars: pd.DataFrame, bpd: int) -> pd.DataFrame:
    """Row t covers bars t-bpd+1..t; NaN before bpd-1. Positions are bar counts."""
    return pd.DataFrame(
        {
            "open": core.lag(bars["open"].to_numpy(), bpd - 1),
            "high": core.rolling_max(bars["high"].to_numpy(), bpd),
            "low": core.rolling_min(bars["low"].to_numpy(), bpd),
            "close": np.where(np.arange(len(bars)) >= bpd - 1, bars["close"].to_numpy(dtype="float64"), np.nan),
            "volume": core._rolling(bars["volume"].to_numpy(), bpd, lambda w: w.sum(axis=1)),
        },
        index=bars.index,
    )


def apply_daily(fn, bars: pd.DataFrame, bpd: int):
    """Run fn on each phase's pure daily series and put results back in place."""
    daily = rolling_daily_ohlcv(bars, bpd)
    positions = np.arange(bpd - 1, len(bars))
    outputs = None
    is_tuple = False
    for phase in range(bpd):
        idx = positions[positions % bpd == phase]
        if not len(idx) and (outputs is not None or phase < bpd - 1):
            continue
        result = fn(daily.iloc[idx])
        is_tuple = isinstance(result, tuple)
        parts = result if is_tuple else (result,)
        if outputs is None:
            outputs = [np.full(len(bars), np.nan) for _ in parts]
        for out, part in zip(outputs, parts):
            out[idx] = part
    return tuple(outputs) if is_tuple else outputs[0]
