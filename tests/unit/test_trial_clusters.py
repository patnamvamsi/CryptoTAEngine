"""Clustered multiple-testing count (owner decision 2026-12-20)."""
import numpy as np
import pandas as pd
import pytest

from validation.stats import cluster_trials, daily_sharpe, deflated_sharpe
from validation.trials import trials_summary

DAYS = pd.date_range("2021-01-01", periods=500, tz="UTC")


def _series(rng, base=None, noise=1.0):
    r = rng.normal(0, 0.01, len(DAYS)) * noise
    return pd.Series(r if base is None else base.to_numpy() + r, index=DAYS)


def test_near_duplicates_collapse_and_distinct_ideas_stay_apart():
    rng = np.random.default_rng(1)
    a, b = _series(rng), _series(rng)
    family_a = [a] + [_series(rng, a, 0.2) for _ in range(9)]      # rho ~ 0.98
    family_b = [b] + [_series(rng, b, 0.2) for _ in range(4)]
    labels, sharpes = cluster_trials(family_a + family_b)
    assert len(set(labels)) == 2 and len(sharpes) == 2
    assert len(set(labels[:10])) == 1 and len(set(labels[10:])) == 1


def test_independent_trials_each_count():
    rng = np.random.default_rng(2)
    labels, _ = cluster_trials([_series(rng) for _ in range(12)])
    assert len(set(labels)) == 12


def test_threshold_one_keeps_every_trial():
    rng = np.random.default_rng(3)
    a = _series(rng)
    labels, _ = cluster_trials([a] + [_series(rng, a, 0.2) for _ in range(5)], corr_min=1.0)
    assert len(set(labels)) == 6


def test_flat_and_short_overlap_series_stay_apart():
    rng = np.random.default_rng(4)
    a = _series(rng)
    flat = pd.Series(0.0, index=DAYS)
    late = _series(rng, a, 0.1).iloc[-30:]                           # 30 common days < 60
    labels, sharpes = cluster_trials([a, flat, late])
    assert len(set(labels)) == 3
    assert sharpes[labels[1] - 1] == 0.0


def test_cluster_sharpe_is_equal_weight_mean():
    rng = np.random.default_rng(5)
    a = _series(rng)
    b = _series(rng, a, 0.1)
    _, sharpes = cluster_trials([a, b])
    assert sharpes == [pytest.approx(daily_sharpe(((a + b) / 2).to_numpy()))]


def test_summary_effective_n_counts_unrunnable_trials_and_lowers_the_bar():
    rng = np.random.default_rng(6)
    a = _series(rng)
    series = [a] + [_series(rng, a, 0.2) for _ in range(19)]
    sharpes = [daily_sharpe(s.to_numpy()) for s in series]
    out = trials_summary(sharpes, 21, ["one failed"], series)
    assert out["N_raw"] == 21 and out["N"] == 2                     # 1 cluster + 1 unrunnable
    raw_s0, _ = deflated_sharpe(0.1, 500, 0.0, 3.0, sharpes, n_trials=21)
    eff_s0, _ = deflated_sharpe(0.1, 500, 0.0, 3.0, out["cluster_sharpes"], n_trials=out["N"])
    assert eff_s0 < raw_s0


def test_summary_without_series_keeps_raw_count():
    out = trials_summary([0.1] * 9, 10, ["x"])
    assert out["N"] == 10 and out["cluster_sharpes"] is None


# Robust spread and small-ledger pooling (owner-delegated 2026-12-21).
from validation.stats import robust_variance


def test_robust_variance_ignores_a_few_outliers():
    rng = np.random.default_rng(7)
    core = rng.normal(0.03, 0.02, 40)
    with_losers = np.concatenate([core, [-0.4, -0.41, -0.39, -0.42]])
    assert robust_variance(with_losers) < 2 * robust_variance(core)
    assert with_losers.var() > 10 * core.var()
    assert robust_variance([0.1, 0.1, 0.1, 0.2]) == pytest.approx(np.var([0.1, 0.1, 0.1, 0.2]))


def test_symbol_uses_its_own_clusters_when_the_pool_is_not_larger():
    rng = np.random.default_rng(8)
    series = [_series(rng) for _ in range(6)]
    sharpes = [daily_sharpe(s.to_numpy()) for s in series]
    out = trials_summary(sharpes, len(series), [], series, pooled=lambda: series[:4])
    assert out["N"] == 6
    assert out["trial_variance"] == pytest.approx(robust_variance(out["cluster_sharpes"]))
    assert "this symbol" in out["variance_source"]


def test_larger_pool_sets_count_and_spread_even_above_five_clusters():
    rng = np.random.default_rng(10)
    series = [_series(rng) for _ in range(6)]
    sharpes = [daily_sharpe(s.to_numpy()) for s in series]
    pool = series + [_series(rng) for _ in range(14)]
    out = trials_summary(sharpes, 6, [], series, pooled=lambda: pool)
    assert out["N"] == 20 and "all symbols" in out["variance_source"]


def test_single_cluster_symbol_borrows_the_all_symbol_spread():
    rng = np.random.default_rng(9)
    a = _series(rng)
    series = [a] + [_series(rng, a, 0.1) for _ in range(6)]           # one idea, 7 settings
    sharpes = [daily_sharpe(s.to_numpy()) for s in series]
    pool = [_series(rng) for _ in range(20)]
    out = trials_summary(sharpes, 7, [], series, pooled=lambda: pool)
    assert out["N"] == 20 and out["trial_variance"] > 0                # the pool's 20 ideas
    assert "all symbols" in out["variance_source"]
    S0, _ = deflated_sharpe(0.05, 500, 0.0, 3.0, out["cluster_sharpes"], n_trials=out["N"],
                            variance=out["trial_variance"])
    assert S0 > 0
    out2 = trials_summary(sharpes[:3], 3, [], series[:3], pooled=lambda: [])
    assert out2["N"] == 1 and "this symbol" in out2["variance_source"]


def test_variance_override_changes_s0():
    base, _ = deflated_sharpe(0.05, 500, 0.0, 3.0, [0.0, 0.1, 0.2], n_trials=10)
    lower, _ = deflated_sharpe(0.05, 500, 0.0, 3.0, [0.0, 0.1, 0.2], n_trials=10, variance=0.0001)
    assert lower < base
