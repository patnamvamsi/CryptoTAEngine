"""Cross-cutting invariants (20 §3).

Covered here: INV-2 to INV-5, for every target-based strategy (order-level strategies
fill inside bars; their invariants are in test_strategies_wave4). The others live next to the code:
INV-1 test_strategies_v1 (causality), INV-6 test_pipeline (determinism), INV-7
test_walk_forward and test_pipeline (ledger), INV-8 test_walk_forward (leak tests),
INV-9 test_gates (verdict), INV-10 test_pipeline and test_api_validation, INV-11 the
parent-workspace goldens.
"""
import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import CostProfile
from execution_sim.simulate import decision_trace, run_model
from strategies.signals.registry import TARGET_IDS, create
from tests.helpers.synth import regime_bars

COST = CostProfile("test", 10.0, 5.0)
DOUBLE = CostProfile("test2", 20.0, 10.0)
BARS = regime_bars([(250, 0.004, 0.03), (150, -0.004, 0.03)] * 4, seed=11, freq="1D")


def run(name, cost, engine):
    return run_model(create(name, {}, "binance", "1d"), BARS, cost=cost, initial=10_000.0, engine=engine)


@pytest.fixture(scope="module", params=[(n, e) for n in TARGET_IDS
                                        for e in ("reference", "backtrader")], ids=lambda p: "-".join(p))
def case(request):
    name, engine = request.param
    result = run(name, COST, engine)
    assert result.trades, "the series must make every strategy trade"
    return name, engine, result


def test_inv_2_fills_are_at_a_later_bar_open(case):
    name, _, result = case
    targets = decision_trace(create(name, {}, "binance", "1d"), BARS)
    for t in result.trades:
        for ts, price, sign in ((t.entry_ts, t.entry_fill, 1), (t.exit_ts, t.exit_fill, -1)):
            i = BARS.index.get_loc(ts)
            assert i > 0
            assert price == pytest.approx(BARS["open"].iloc[i] * (1 + sign * COST.slippage), rel=1e-9)
        # the entry follows a long decision on the previous bar
        assert targets[BARS.index.get_loc(t.entry_ts) - 1] == 1


def test_inv_3_pnl_adds_up(case):
    _, _, result = case
    assert result.equity.iloc[-1] - result.initial == pytest.approx(sum(t.net_pnl for t in result.trades), abs=1e-6)


def test_inv_4_doubling_costs_never_helps(case):
    name, engine, result = case
    assert run(name, DOUBLE, engine).equity.iloc[-1] <= result.equity.iloc[-1] + 1e-9


def test_inv_5_exposure_never_above_one(case):
    _, _, result = case
    cash = result.initial
    previous_exit = pd.Timestamp.min
    for t in result.trades:
        assert t.entry_ts >= previous_exit                       # one position at a time
        assert t.qty * t.entry_fill <= cash * (1 + 1e-9)        # never more than the cash held
        cash += t.net_pnl
        previous_exit = t.exit_ts
