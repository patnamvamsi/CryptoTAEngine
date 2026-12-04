import math

import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from tests.helpers.gate_fixtures import trade
from validation.benchmark import benchmark_vs_buyhold, buy_and_hold
from validation.montecarlo import block_bootstrap, block_len, shuffle_mdd
from validation.profiles import baseline_profile
from validation.regime import regime_labels, split_by_regime
from validation.sizing import size_from_stats, size_position
from validation.stats import (InsufficientSample, annualised_sharpe, daily_sharpe, deflated_sharpe,
                              max_drawdown_from_returns, profit_factor, var_cvar)

TR = np.linspace(-0.05, 0.05, 100)
RETS = [.05, -.02, .03, -.01, .10, -.04]


@pytest.mark.parametrize("sr,skew,kurt,trials,s0,dsr", [
    (0.12, 0, 3, TR, 0.0737862630, 0.9272270283),     # AT-07.1
    (0.08, 0, 3, TR, 0.0737862630, 0.5777277360),     # AT-07.2
    (0.08, 0, 3, [0.08], 0.0, 0.9942071941),          # AT-07.3
    (0.12, -1, 8, TR, 0.0737862630, 0.9138638489),    # AT-07.4
])
def test_at_07_1_to_4_deflated_sharpe(sr, skew, kurt, trials, s0, dsr):
    got = deflated_sharpe(sr, 1000, skew, kurt, trials)
    assert got == (pytest.approx(s0, abs=1e-6), pytest.approx(dsr, abs=1e-6))


@pytest.mark.parametrize("n,s0", [(25, 1.957), (100, 2.531), (500, 3.053)])
def test_at_07_5_expected_maximum(n, s0):
    trials = [-1, 1] * (n // 2) + [0] * (n % 2)
    assert deflated_sharpe(0.0, 100, 0, 3, trials)[0] == pytest.approx(s0, abs=1e-3)


def test_deflated_sharpe_insufficient():
    with pytest.raises(InsufficientSample):
        deflated_sharpe(0.1, 29, 0, 3, TR)
    with pytest.raises(InsufficientSample):
        deflated_sharpe(1.0, 100, 5, 3, TR)


def test_unrunnable_trials_still_count():
    few = deflated_sharpe(0.1, 500, 0, 3, TR[::2])[0]
    assert deflated_sharpe(0.1, 500, 0, 3, TR[::2], n_trials=500)[0] > few


def test_basic_statistics():
    assert daily_sharpe([0.01]) == 0 and daily_sharpe([0.01] * 5) == 0
    assert daily_sharpe([0.01, 0.03]) == pytest.approx(0.02 / np.std([0.01, 0.03], ddof=1))
    assert annualised_sharpe([0.01, 0.03], 365) == pytest.approx(daily_sharpe([0.01, 0.03]) * math.sqrt(365))
    assert profit_factor(RETS) == pytest.approx(2.5714285714, abs=1e-9)     # AT-07.9
    assert max_drawdown_from_returns(RETS) == pytest.approx(0.04, abs=1e-12)
    assert profit_factor([0.1]) == math.inf and profit_factor([]) == 0
    assert max_drawdown_from_returns([-0.1]) == pytest.approx(0.1)
    var, cvar = var_cvar(np.arange(-50, 50) / 1000, 0.95)
    assert cvar <= var < 0


B = [.01, -.02, .03, -.01, .02, 0, -.015, .025]
S = [0.5 * b + e for b, e in zip(B, [.002, .001, .003, 0, .002, .001, .002, .001])]


def series(values):
    return pd.Series(values, index=pd.date_range("2021-01-01", periods=len(values)), dtype=float)


def test_at_07_6_benchmark():
    r = benchmark_vs_buyhold(series(S), series(B), [], 365)
    assert r.beta == pytest.approx(0.5254901961, abs=1e-5)
    assert r.alpha_ann == pytest.approx(0.5009803922, abs=1e-5)
    assert r.t_alpha == pytest.approx(4.9285605922, abs=1e-5)
    assert r.ir_ann == pytest.approx(33.2905935, abs=1e-5)
    assert r.na_reason is None


def test_at_07_7_and_8_benchmark_na():
    same = benchmark_vs_buyhold(series(B), series(B), [], 365)
    assert same.beta == pytest.approx(1) and same.na_reason and same.alpha_ann is None
    flat = benchmark_vs_buyhold(series([0.0] * 8), series(B), [], 365)
    assert flat.na_reason and flat.bh_total_return != 0 and flat.bh_mdd > 0


def test_benchmark_needs_coverage():
    with pytest.raises(ValueError):
        benchmark_vs_buyhold(series(S), series(B[:6]), [], 365)


def test_buy_and_hold_costs_on_first_and_last_day():
    bars = pd.DataFrame({"open": [100.0, 110, 120], "close": [110.0, 120, 130]},
                        index=pd.date_range("2021-01-01", periods=3))
    cost = resolve_cost_profile("binance")
    r = buy_and_hold(bars, ("2021-01-01", "2021-01-04"), cost)
    expected = 130 * 0.9995 * 0.999 / (100 * 1.0005 * 1.001)
    assert np.prod(1 + r) == pytest.approx(expected, rel=1e-12)
    assert r.iloc[1] == pytest.approx(120 / 110 - 1)


def test_at_07_10_shuffle():
    a = shuffle_mdd(RETS, 10_000, 42)
    assert a["mdd_p50"] <= a["mdd_p95"] <= a["mdd_p99"] <= a["mdd_max"]
    assert a["mdd_max"] <= 1 - 0.99 * 0.98 * 0.96 + 1e-12
    assert a["observed_mdd"] == pytest.approx(0.04)
    assert a == shuffle_mdd(RETS, 10_000, 42)
    with pytest.raises(InsufficientSample):
        shuffle_mdd([], 100, 1)


def test_at_07_11_and_12_bootstrap():
    losing = block_bootstrap(np.random.default_rng(0).normal(-0.003, 0.01, 500), 5, 2000, 42)
    assert losing["pnl_p05"] < 0
    winning = block_bootstrap([0.001] * 500, 5, 2000, 42)
    assert winning["pnl_p05"] > 0 and winning["prob_profit"] == 1
    assert winning["wealth_p50"] == pytest.approx(10_000 * 1.001 ** 500)
    assert winning == block_bootstrap([0.001] * 500, 5, 2000, 42)
    with pytest.raises(InsufficientSample):
        block_bootstrap([0.001] * 29, 5, 100, 1)


def test_at_07_14_block_length():
    assert block_len([40] * 5, 1000) == 40
    assert block_len([1] * 5, 1000) == 5
    assert block_len([300], 1000) == 100
    assert block_len([300], 30) == 5
    with pytest.raises(InsufficientSample):
        block_len([], 100)


def sizing(**over):
    args = dict(p=0.52, W=0.032, L=0.023, L_max=0.08, mdd_p95=0.28, equity=10_000.0, price=100.0,
                profile=baseline_profile())
    args.update(over)
    return size_from_stats(**args)


def test_at_07_15_sizing():
    s = sizing()
    assert s["f_risk"] == pytest.approx(0.125)
    assert s["half_kelly"] == pytest.approx(3.8043478, abs=1e-6)
    assert s["f_dd"] == pytest.approx(0.8928571, abs=1e-6)
    assert (s["f"], s["binding"]) == (pytest.approx(0.125), "risk")
    assert s["notional"] == pytest.approx(1250) and s["qty"] == pytest.approx(12.5)
    assert s["kill_line"] == pytest.approx(0.035) and s["risk_per_trade_worst"] == pytest.approx(0.01)
    assert sizing(exchange="zerodha")["qty"] == 12


def test_at_07_16_negative_edge():
    s = sizing(p=0.45, W=0.023)
    assert s["half_kelly"] == 0 and s["f"] == 0 and s["binding"] == "kelly"


def test_at_07_17_exact_kelly():
    p, b = 0.6, 2.0
    assert sizing(p=p, W=b, L=1.0)["half_kelly"] == pytest.approx(0.5 * (p * b - (1 - p)) / b)


def test_sizing_edge_cases():
    wins = size_position([0.1, 0.2], 0.0, 10_000, 100, baseline_profile())
    assert wins["f"] == 1.0 and wins["binding"] == "leverage_cap" and "no_losing_trades" in wins["flags"]
    losses = size_position([-0.1, -0.2], 0.3, 10_000, 100, baseline_profile())
    assert losses["f"] == 0 and "no_winning_trades" in losses["flags"]
    mixed = size_position([0.05, -0.02, -0.04, 0.0], 0.2, 10_000, 100, baseline_profile())
    assert mixed["L"] == pytest.approx(0.02) and mixed["L_max"] == 0.04 and mixed["L_median"] == pytest.approx(0.03)
    assert not mixed["kelly_reliable"]
    with pytest.raises(InsufficientSample):
        size_position([], 0.2, 1, 1, baseline_profile())


def regime_series():
    # 200 flat days, 100 above the average, 100 far below it
    values = [100.0] * 200 + [120.0] * 100 + [50.0] * 100
    return pd.Series(values, index=pd.date_range("2020-01-01", periods=400))


def test_regime_labels_and_split():
    close = regime_series()
    labels = regime_labels(close)
    assert labels.iloc[:199].isna().all() and labels.iloc[250] == 1 and labels.iloc[350] == -1
    flip = close.index[300]
    span = (close.index[200], close.index[-1] + pd.Timedelta(days=1))
    # AT-07.23: entered on the day the label flips, so it takes the previous day's label
    on_flip = split_by_regime(close, span, [trade(0.1, ts=flip), trade(-0.1, ts=flip + pd.Timedelta(days=1))])
    assert (on_flip.bull_trades, on_flip.bear_trades) == (1, 1)
    assert on_flip.bull_pf == math.inf and on_flip.bear_pf == 0
    assert (on_flip.bull_days, on_flip.bear_days, on_flip.regime_cycles) == (100, 100, 1)


def test_regime_unavailable():
    close = regime_series()
    end = close.index[-1] + pd.Timedelta(days=1)
    assert split_by_regime(close, (close.index[100], end), []).na_reason
    assert split_by_regime(close.iloc[:300], (close.index[200], end), []).na_reason
