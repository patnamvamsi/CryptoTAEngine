"""Seeded synthetic bar generators for tests."""
from __future__ import annotations

import numpy as np
import pandas as pd

_BARS_PER_DAY = {"1min": 1440, "1h": 24, "4h": 6, "1D": 1, "1d": 1}


def _frame(index, o, h, l, c, v) -> pd.DataFrame:
    index = pd.DatetimeIndex(index, name="timestamp")
    return pd.DataFrame(
        {"open": o, "high": h, "low": l, "close": c, "volume": v}, index=index
    ).astype("float64")


def bars_from_closes(closes, *, start="2020-01-01", freq="1D", spread=0.0, volume=None) -> pd.DataFrame:
    c = np.asarray(closes, dtype="float64")
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) + spread
    l = np.minimum(o, c) - spread
    v = np.ones(len(c)) if volume is None else np.asarray(volume, dtype="float64")
    return _frame(pd.date_range(start, periods=len(c), freq=freq), o, h, l, c, v)


def _gbm(rng, n, *, bpd, daily_vol, drift_daily, start_price):
    sigma = daily_vol / np.sqrt(bpd)
    steps = rng.normal(drift_daily / bpd - sigma**2 / 2.0, sigma, n)
    c = start_price * np.exp(np.cumsum(steps))
    o = np.concatenate(([start_price], c[:-1]))
    h = np.maximum(o, c) * (1.0 + np.abs(rng.normal(0.0, sigma / 2.0, n)))
    l = np.minimum(o, c) * (1.0 - np.abs(rng.normal(0.0, sigma / 2.0, n)))
    v = rng.lognormal(0.0, 0.5, n)
    return o, h, l, c, v


def gbm_bars(n, *, seed, freq="1h", daily_vol=0.03, drift_daily=0.0, start_price=100.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    parts = _gbm(rng, n, bpd=_BARS_PER_DAY[freq], daily_vol=daily_vol,
                 drift_daily=drift_daily, start_price=start_price)
    return _frame(pd.date_range("2020-01-01", periods=n, freq=freq), *parts)


def regime_bars(segments, *, seed, freq="1D", start_price=100.0) -> pd.DataFrame:
    """segments: [(n_days, drift_daily, vol_daily), ...] concatenated."""
    rng = np.random.default_rng(seed)
    bpd = _BARS_PER_DAY[freq]
    chunks, price = [], start_price
    for n_days, drift, vol in segments:
        part = _gbm(rng, n_days * bpd, bpd=bpd, daily_vol=vol, drift_daily=drift, start_price=price)
        price = part[3][-1]
        chunks.append(part)
    parts = [np.concatenate([chunk[k] for chunk in chunks]) for k in range(5)]
    return _frame(pd.date_range("2020-01-01", periods=len(parts[0]), freq=freq), *parts)
