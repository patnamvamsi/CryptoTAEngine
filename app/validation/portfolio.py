"""Read-only portfolio tools (file 13 C9). Nothing here trades or changes a verdict.

PF-01/02 ``combine``: Sharpe, drawdown and correlations of weighted daily return series.
PF-03 ``kelly_weights``: w = inverse(covariance) @ mean, reported at half, long only, gross <= 1.
PF-04 ``correlation_flags``: rolling 90-day correlation between strategies, flagged on change.

The portfolio is rebalanced to its weights every day (daily returns are weighted sums).
Sharpe follows DEC-07: risk-free 0, sample standard deviation, annualised with 365 (crypto) or
252 (NSE) periods.
"""
from __future__ import annotations

from typing import Mapping, Optional

import numpy as np
import pandas as pd

from validation.stats import annualised_sharpe, max_drawdown_from_returns

CORRELATION_WINDOW = 90
CORRELATION_CHANGE = 0.3


def _frame(returns: Mapping[str, pd.Series]) -> pd.DataFrame:
    frame = pd.DataFrame(dict(returns)).dropna()
    if frame.empty or frame.shape[1] < 1:
        raise ValueError("no overlapping daily returns")
    return frame


def combine(returns: Mapping[str, pd.Series], weights: Mapping[str, float],
            periods_per_year: int = 365) -> dict:
    """Weighted daily returns -> Sharpe, maximum drawdown and the correlation matrix."""
    frame = _frame(returns)
    missing = set(weights) - set(frame.columns)
    if missing:
        raise ValueError(f"no returns for {sorted(missing)}")
    w = pd.Series({k: float(v) for k, v in weights.items()}).reindex(frame.columns).fillna(0.0)
    if (w < 0).any() or not np.isfinite(w).all():
        raise ValueError("weights must be finite and not negative")
    if w.sum() > 1.0 + 1e-9:
        raise ValueError("gross weight above 1.0")
    series = frame @ w
    return {
        "weights": w.to_dict(),
        "returns": series,
        "sharpe": annualised_sharpe(series.to_numpy(), periods_per_year),
        "max_drawdown": max_drawdown_from_returns(series.to_numpy()),
        "correlation": frame.corr(),
        "days": int(len(series)),
    }


def kelly_weights(returns: Mapping[str, pd.Series], fraction: float = 0.5) -> dict:
    """Kelly weights w = inv(cov) @ mean on daily returns, scaled by ``fraction`` (half),
    clipped at zero (long only) and scaled down so the gross is at most 1."""
    frame = _frame(returns)
    if len(frame) < 2 * frame.shape[1]:
        raise ValueError("too few days for the number of series")
    mu, cov = frame.mean().to_numpy(), frame.cov().to_numpy()
    full = np.linalg.pinv(cov) @ mu
    w = np.clip(fraction * full, 0.0, None)
    if w.sum() > 1.0:
        w = w / w.sum()
    return {"full": dict(zip(frame.columns, full)), "weights": dict(zip(frame.columns, w)),
            "fraction": fraction}


def rolling_correlation(returns: Mapping[str, pd.Series], window: int = CORRELATION_WINDOW) -> dict:
    """Rolling correlation of every pair, keyed "A|B" (names sorted)."""
    frame = _frame(returns)
    names = sorted(frame.columns)
    return {f"{a}|{b}": frame[a].rolling(window).corr(frame[b])
            for i, a in enumerate(names) for b in names[i + 1:]}


def correlation_flags(returns: Mapping[str, pd.Series], window: int = CORRELATION_WINDOW,
                      threshold: float = CORRELATION_CHANGE) -> list:
    """Pairs whose latest rolling correlation differs from the one a full window earlier
    (the previous, non-overlapping window) by more than ``threshold``."""
    flags = []
    for pair, series in rolling_correlation(returns, window).items():
        valid = series.dropna()
        if len(valid) <= window:
            continue
        now, before = float(valid.iloc[-1]), float(valid.iloc[-1 - window])
        if abs(now - before) > threshold:
            flags.append({"pair": pair, "now": now, "before": before, "change": now - before})
    return flags
