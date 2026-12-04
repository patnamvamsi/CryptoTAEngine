import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from execution_sim.records import to_legacy
from execution_sim.simulate import decision_trace, run_model
from tests.helpers.models import Scripted
from tests.helpers.synth import bars_from_closes, gbm_bars

ENGINES = ["reference", "backtrader"]
COST = resolve_cost_profile("binance")
FREE = resolve_cost_profile("binance", overrides={"commission_bps": 0, "slippage_bps": 0})


def golden_bars():
    o = [100, 100, 110, 120, 120, 120]
    c = [100, 105, 115, 120, 120, 120]
    frame = pd.DataFrame({"open": o, "close": c}, index=pd.date_range("2024-01-01", periods=6, name="timestamp"))
    frame["high"] = frame[["open", "close"]].max(axis=1)
    frame["low"] = frame[["open", "close"]].min(axis=1)
    frame["volume"] = 1.0
    return frame[["open", "high", "low", "close", "volume"]].astype(float)


def run(targets, bars, engine, cost=COST, **kw):
    return run_model(Scripted(targets), bars, cost=cost, engine=engine, **kw)


def assert_identities(result):
    for t in result.trades:
        assert t.net_pnl == pytest.approx(t.gross_pnl - t.slippage_cost - t.commission, abs=1e-9)
        assert t.ret == pytest.approx(t.gross_ret - t.cost_ret, abs=1e-12)
    assert result.final - result.initial == pytest.approx(sum(t.net_pnl for t in result.trades), abs=1e-6)


@pytest.mark.parametrize("engine", ENGINES)  # AT-04.1 reference, AT-04.2 backtrader
def test_at_04_1_and_2_golden_fill(engine):
    result = run([1, 1, 0, 0, 0, 0], golden_bars(), engine)
    assert len(result.trades) == 1
    t = result.trades[0]
    assert (t.entry_ts, t.exit_ts, t.bars_held) == (pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-04"), 2)
    assert t.entry_fill == pytest.approx(100.05, abs=1e-6)
    assert t.exit_fill == pytest.approx(119.94, abs=1e-6)
    assert t.qty == pytest.approx(99.8501747128, abs=1e-6)
    assert t.net_pnl == pytest.approx(1964.0539, abs=1e-3)
    assert result.final == pytest.approx(11964.0539, abs=1e-3)
    assert (result.in_market_bars, result.total_bars) == (2, 6)
    assert_identities(result)


@pytest.mark.parametrize("engine", ENGINES)
def test_at_04_3_flat_exit_bar_fills_outside_range(engine):
    bars = golden_bars()
    bars.iloc[3] = [120, 120, 120, 120, 1]
    result = run([1, 1, 0, 0, 0, 0], bars, engine)
    assert result.trades[0].exit_fill == pytest.approx(120 * (1 - 0.0005), abs=1e-9)


@pytest.mark.parametrize("engine", ENGINES)
def test_at_04_4_gap_up_entry_fills(engine):
    bars = golden_bars()
    bars.iloc[1] = [120, 150, 120, 150, 1]  # open +20%, and closes far above the fill
    result = run([1, 1, 0, 0, 0, 0], bars, engine)
    assert result.trades[0].entry_fill == pytest.approx(120 * 1.0005, abs=1e-9)
    assert_identities(result)


@pytest.mark.parametrize("engine", ENGINES)
def test_at_04_5_forced_exit_at_last_open(engine):
    bars = bars_from_closes(np.arange(100.0, 110.0))
    result = run([1] * 10, bars, engine)
    assert len(result.trades) == 1
    assert result.trades[0].entry_ts == bars.index[1]
    assert result.trades[0].exit_ts == bars.index[9]
    assert_identities(result)


@pytest.mark.parametrize("engine", ENGINES)
def test_at_04_6_trade_start(engine):
    bars = bars_from_closes(np.arange(100.0, 112.0))
    result = run([1] * 12, bars, engine, trade_start=bars.index[5])
    assert result.trades[0].entry_ts == bars.index[5]
    assert result.equity.index[0] == bars.index[5]
    assert result.total_bars == 7


def random_targets(n, seed):
    rng = np.random.default_rng(seed)
    flips = rng.random(n) < 0.05
    return (np.cumsum(flips) % 2).tolist()


@pytest.mark.parametrize("seed", range(20))  # AT-04.7 identities, AT-04.8 parity
def test_at_04_7_and_8_parity(seed):
    bars = gbm_bars(2000, seed=seed)
    targets = random_targets(2000, seed)
    start = bars.index[100]
    a = run(targets, bars, "reference", trade_start=start)
    b = run(targets, bars, "backtrader", trade_start=start)
    assert len(a.trades) > 5
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert b.final == pytest.approx(a.final, rel=1e-6)
    np.testing.assert_allclose(a.equity.values, b.equity.values, rtol=1e-6)
    assert a.in_market_bars == b.in_market_bars
    assert_identities(a)
    assert_identities(b)


@pytest.mark.parametrize("engine", ENGINES)
def test_whole_share_lots(engine):
    result = run([1, 1, 0, 0, 0, 0], golden_bars(), engine, lot_integer=True)
    assert result.trades[0].qty == 99.0
    assert_identities(result)
    poor = run([1, 1, 0, 0, 0, 0], golden_bars(), engine, lot_integer=True, initial=50.0)
    assert poor.trades == [] and poor.final == 50.0


def test_at_04_9_cost_profiles():
    assert (COST.commission_bps, COST.slippage_bps) == (10, 5)
    assert resolve_cost_profile("zerodha").key == "zerodha:delivery"
    assert resolve_cost_profile("zerodha", "fno").commission_bps == 30
    with pytest.raises(ValueError):
        resolve_cost_profile("binance", overrides={"commission_bps": -1})
    with pytest.raises(ValueError):
        resolve_cost_profile("nyse")


@pytest.mark.parametrize("engine", ENGINES)
def test_at_04_10_zero_costs(engine):
    t = run([1, 1, 0, 0, 0, 0], golden_bars(), engine, cost=FREE).trades[0]
    assert t.net_pnl == pytest.approx(t.gross_pnl, abs=1e-9)
    assert t.slippage_cost == 0 and t.commission == 0


def test_doubling_costs_never_helps():  # INV-4
    bars = gbm_bars(2000, seed=5)
    double = resolve_cost_profile("binance", overrides={"commission_bps": 20, "slippage_bps": 10})
    targets = random_targets(2000, 5)
    assert run(targets, bars, "reference", cost=double).final < run(targets, bars, "reference").final


def test_invalid_inputs():
    with pytest.raises(ValueError):
        run([2] * 6, golden_bars(), "reference")
    with pytest.raises(ValueError):
        run([1] * 6, golden_bars(), "vectorised")
    with pytest.raises(ValueError):
        run([1] * 6, golden_bars(), "reference", trade_start="2030-01-01")


def test_decision_trace_has_no_window_overrides():
    assert decision_trace(Scripted([1] * 6), golden_bars()).tolist() == [1] * 6


def test_to_legacy_shape():
    out = to_legacy(run([1, 1, 0, 0, 0, 0], golden_bars(), "backtrader"), symbol="BTCUSDT")
    assert set(out["trades"][0]) == {"entry_date", "exit_date", "symbol", "side", "entry_price", "exit_price",
                                     "quantity", "pnl", "pnl_percent", "commission", "status"}
    assert out["equity_curve"][0] == {"ts": "2024-01-01T00:00:00", "value": 10000.0}
    assert out["final_capital"] == pytest.approx(11964.0539, abs=1e-3)
    assert out["metrics"]["total_return"] == pytest.approx(19.640539, abs=1e-5)
    assert out["metrics"]["total_trades"] == 1
