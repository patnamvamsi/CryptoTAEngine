"""Legacy strategies re-run for the trial count use the 04 §4 fill and sizing model."""
from datetime import datetime

import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from tests.helpers.synth import gbm_bars
from validation.trials import run_legacy, trials_summary

COST = resolve_cost_profile("binance")


@pytest.mark.parametrize("strategy,params", [
    ("rsi", {"rsi_period": 14, "oversold": 30, "overbought": 70}),
    ("macd", {"fast_period": 12, "slow_period": 26, "signal_period": 9}),
    ("bollinger", {"period": 20, "devfactor": 2}),
])
def test_legacy_runs_all_in(strategy, params):
    bars = gbm_bars(1500, seed=2, freq="1h")
    start = datetime(2020, 1, 11)
    equity = run_legacy(strategy, bars, params, start, COST, 10_000.0, False)
    assert equity.index[0] == pd.Timestamp(start) and equity.index[-1] == bars.index[-1]
    assert equity.iloc[0] == 10_000.0                      # nothing traded before the span
    daily = equity.pct_change().abs()
    assert daily.max() > 0.003                             # all-in sized, not one unit


def test_unrunnable_share_limit():
    assert trials_summary([0.1] * 9, 10, ["x"])["na_reason"] is None
    assert trials_summary([0.1] * 8, 10, ["x", "y"])["na_reason"]
