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


def deflated_sharpe(sr_hat: float, T: int, skew: float, kurt: float, trial_srs, n_trials=None,
                    variance=None):
    """(S0, DSR). kurt is non-excess. N counts every trial, including the candidate's.

    n_trials exceeds len(trial_srs) when some counted trials could not be re-run.
    ``variance`` replaces the population variance of trial_srs (robust or pooled estimate).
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
        var = float(trials.var(ddof=0)) if variance is None else float(variance)
        S0 = float(math.sqrt(var) * (
            (1 - EULER_GAMMA) * norm.ppf(1 - 1 / N) + EULER_GAMMA * norm.ppf(1 - 1 / (N * math.e))))
    return S0, dsr_probability(sr_hat, S0, T, skew, kurt)


def dsr_probability(sr_hat: float, S0: float, T: int, skew: float, kurt: float) -> float:
    var_sr = 1.0 - skew * sr_hat + (kurt - 1.0) / 4.0 * sr_hat ** 2
    if T < MIN_SAMPLE or not var_sr > 0:
        raise InsufficientSample(f"T={T}, var_sr={var_sr:.6g}")
    return float(norm.cdf((sr_hat - S0) * math.sqrt(T - 1) / math.sqrt(var_sr)))


# Owner decision 2026-12-20 (deviation from spec 08's raw count): the multiple-testing gate
# counts distinct signal ideas. Trials whose daily returns correlate at or above this level
# (average linkage) count as one effective trial (Lopez de Prado & Lewis 2019, clustered DSR).
CLUSTER_CORR_MIN = 0.7
CLUSTER_MIN_OVERLAP = 60


def cluster_trials(series, corr_min: float = CLUSTER_CORR_MIN):
    """(labels, cluster daily Sharpes) for a list of daily return series.

    Distance sqrt((1 - rho) / 2), average linkage, cut at corr_min. Pairs with fewer than
    CLUSTER_MIN_OVERLAP common days, or a flat series, count as uncorrelated, which keeps
    them apart (the stricter choice). A cluster's Sharpe is that of the equal-weight mean of
    its members' returns."""
    import pandas as pd
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import squareform

    n = len(series)
    if n == 0:
        return [], []
    frame = pd.concat([pd.Series(s, dtype="float64") for s in series], axis=1, keys=range(n))
    if n == 1:
        labels = np.array([1])
    else:
        corr = frame.corr(min_periods=CLUSTER_MIN_OVERLAP).to_numpy()
        corr = np.nan_to_num(corr, nan=0.0)
        np.fill_diagonal(corr, 1.0)
        dist = np.sqrt(np.clip((1.0 - corr) / 2.0, 0.0, 1.0))
        dist = (dist + dist.T) / 2.0
        np.fill_diagonal(dist, 0.0)
        cut = math.sqrt((1.0 - corr_min) / 2.0)
        labels = fcluster(linkage(squareform(dist, checks=False), method="average"),
                          t=cut + 1e-12, criterion="distance")
    sharpes = []
    for label in sorted(set(labels)):
        members = frame.loc[:, [i for i in range(n) if labels[i] == label]]
        mean = members.mean(axis=1, skipna=True).dropna()
        sharpes.append(daily_sharpe(mean.to_numpy()))
    return [int(x) for x in labels], sharpes


# Owner-delegated choices 2026-12-21: the trial Sharpe spread is estimated robustly so a few
# cost-dominated losers do not set the bar, and symbols with fewer than MIN_OWN_CLUSTERS
# clusters borrow the spread of every symbol's clusters (otherwise one cluster gives S0 = 0).
MIN_OWN_CLUSTERS = 5


def robust_variance(values) -> float:
    """(1.4826 * MAD)^2, a normal-consistent variance that ignores outliers; the plain
    population variance when the MAD is 0 (most values identical)."""
    x = np.asarray(values, dtype="float64")
    if len(x) < 2:
        return 0.0
    mad = float(np.median(np.abs(x - np.median(x))))
    return (1.4826 * mad) ** 2 if mad > 0 else float(x.var(ddof=0))
