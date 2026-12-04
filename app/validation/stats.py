"""Basic statistics. Sharpe ratios are daily and not annualised unless stated."""
from __future__ import annotations

import math

import numpy as np
from scipy.stats import norm

EULER_GAMMA = 0.5772
MIN_SAMPLE = 30


class InsufficientSample(ValueError):
    pass


def daily_sharpe(r) -> float:
    r = np.asarray(r, dtype="float64")
    if len(r) < 2 or np.ptp(r) == 0:
        return 0.0
    return float(r.mean() / r.std(ddof=1))


def annualised_sharpe(r, ppy) -> float:
    return daily_sharpe(r) * math.sqrt(ppy)


def max_drawdown_from_returns(r) -> float:
    """Positive fraction; equity starts at 1.0."""
    r = np.asarray(r, dtype="float64")
    if not len(r):
        return 0.0
    equity = np.concatenate(([1.0], np.cumprod(1.0 + r)))
    return float(np.max(1.0 - equity / np.maximum.accumulate(equity)))


def profit_factor(trade_rets) -> float:
    r = np.asarray(trade_rets, dtype="float64")
    gains = float(r[r > 0].sum())
    losses = float(-r[r < 0].sum())
    if losses == 0:
        return math.inf if gains > 0 else 0.0
    return gains / losses


def var_cvar(r, level: float):
    """Return quantile at (1 - level) and the mean of returns at or below it."""
    r = np.asarray(r, dtype="float64")
    if not len(r):
        return math.nan, math.nan
    var = float(np.percentile(r, (1.0 - level) * 100.0))
    return var, float(r[r <= var].mean())


def deflated_sharpe(sr_hat: float, T: int, skew: float, kurt: float, trial_srs, n_trials=None):
    """(S0, DSR). kurt is non-excess. N counts every trial, including the candidate's.

    n_trials exceeds len(trial_srs) when some counted trials could not be re-run.
    """
    trials = np.asarray(trial_srs, dtype="float64")
    N = len(trials) if n_trials is None else int(n_trials)
    if not len(trials):
        raise InsufficientSample("no trial Sharpe ratios")
    if N < 1:
        raise InsufficientSample("no trials")
    if N == 1:
        S0 = 0.0
    else:
        S0 = float(math.sqrt(trials.var(ddof=0)) * (
            (1 - EULER_GAMMA) * norm.ppf(1 - 1 / N) + EULER_GAMMA * norm.ppf(1 - 1 / (N * math.e))))
    return S0, dsr_probability(sr_hat, S0, T, skew, kurt)


def dsr_probability(sr_hat: float, S0: float, T: int, skew: float, kurt: float) -> float:
    var_sr = 1.0 - skew * sr_hat + (kurt - 1.0) / 4.0 * sr_hat ** 2
    if T < MIN_SAMPLE or not var_sr > 0:
        raise InsufficientSample(f"T={T}, var_sr={var_sr:.6g}")
    return float(norm.cdf((sr_hat - S0) * math.sqrt(T - 1) / math.sqrt(var_sr)))
