"""Trade-order shuffle for drawdown; block bootstrap for wealth and edge."""
from __future__ import annotations

import math

import numpy as np

from validation.stats import InsufficientSample, max_drawdown_from_returns

CHUNK = 1000
MIN_DAYS = 30


def shuffle_mdd(trade_rets, n_iter: int, seed: int) -> dict:
    r = np.asarray(trade_rets, dtype="float64")
    if not len(r):
        raise InsufficientSample("no trades")
    rng = np.random.default_rng(seed)
    out = np.empty(n_iter)
    for first in range(0, n_iter, CHUNK):
        size = min(CHUNK, n_iter - first)
        paths = rng.permuted(np.tile(r, (size, 1)), axis=1)
        equity = np.concatenate([np.ones((size, 1)), np.cumprod(1.0 + paths, axis=1)], axis=1)
        out[first:first + size] = np.max(1.0 - equity / np.maximum.accumulate(equity, axis=1), axis=1)
    p50, p90, p95, p99 = np.percentile(out, [50, 90, 95, 99])
    return {"mdd_p50": float(p50), "mdd_p90": float(p90), "mdd_p95": float(p95), "mdd_p99": float(p99),
            "mdd_max": float(out.max()), "observed_mdd": max_drawdown_from_returns(r),
            "n_iter": int(n_iter), "seed": int(seed)}


def block_len(holding_days, n: int) -> int:
    """Median holding period in days, clamped to [5, max(5, 10% of the sample)]."""
    if not len(holding_days):
        raise InsufficientSample("no trades")
    upper = max(5, math.floor(0.10 * n))
    return int(min(max(round(float(np.median(holding_days))), 5), upper))


def block_bootstrap(daily_rets, block: int, n_iter: int, seed: int, initial: float = 10_000.0) -> dict:
    r = np.asarray(daily_rets, dtype="float64")
    n = len(r)
    if n < MIN_DAYS or block < 1 or block > n:
        raise InsufficientSample(f"{n} daily returns, block {block}")
    rng = np.random.default_rng(seed)
    per_path = math.ceil(n / block)
    offsets = np.arange(block)
    wealth = np.empty(n_iter)
    for first in range(0, n_iter, CHUNK):
        size = min(CHUNK, n_iter - first)
        starts = rng.integers(0, n - block + 1, size=(size, per_path))
        index = (starts[:, :, None] + offsets).reshape(size, -1)[:, :n]
        wealth[first:first + size] = initial * np.prod(1.0 + r[index], axis=1)
    w05, w50, w95 = (float(v) for v in np.percentile(wealth, [5, 50, 95]))
    return {"pnl_p05": w05 - initial, "pnl_p50": w50 - initial, "pnl_p95": w95 - initial,
            "wealth_p05": w05, "wealth_p50": w50, "wealth_p95": w95,
            "prob_profit": float(np.mean(wealth > initial)), "block_len": int(block),
            "n_iter": int(n_iter), "seed": int(seed), "initial": float(initial)}
