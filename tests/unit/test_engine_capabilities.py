"""File 13: engine capabilities. C1 orders, C2 shorts, C3 units, C4 sessions."""
import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import PreflightError, resolve_cost_profile
from execution_sim.orders import resolve_bar, resolve_fill
from execution_sim.order_sim import simulate_orders
from execution_sim.session import SessionWindow, daily_session_end
from execution_sim.simulate import run_model
from market.timebase import bars_per_day
from strategies.signals.base import Order
from strategies.signals.registry import SIGNAL_REGISTRY, TARGET_IDS, create
from tests.helpers.models import OrderScript
from tests.helpers.synth import gbm_bars

FREE = resolve_cost_profile("binance", overrides={"commission_bps": 0, "slippage_bps": 0})
PERP = resolve_cost_profile("binance", "perp",
                            {"commission_bps": 0, "slippage_bps": 0, "funding_bps_per_day": 0})


def ohlc(rows, freq="1D", start="2024-01-01"):
    frame = pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype="float64")
    frame["volume"] = 1.0
    frame.index = pd.date_range(start, periods=len(rows), freq=freq, name="timestamp")
    return frame


def flat(price, n):
    return [(price, price, price, price)] * n


def buy(kind, price=None, **kw):
    return Order(kind, "enter_long", price, **kw)


def sell(kind, price=None, **kw):
    return Order(kind, "exit_long", price, **kw)


# --- AT-13.0: earlier results are untouched ---------------------------------------
@pytest.mark.parametrize("strategy", TARGET_IDS)
def test_at_13_0_order_engine_reproduces_the_reference_simulator(strategy):
    bars = gbm_bars(500, seed=11, freq="1D", daily_vol=0.03)
    model = create(strategy, None, "binance", "1d", unchecked=True)
    old = run_model(model, bars, engine="reference", cost=resolve_cost_profile("binance"))
    new = run_model(model, bars, cost=resolve_cost_profile("binance"), force_order_engine=True)
    assert new.diagnostics["engine"] == "order_sim"
    assert np.allclose(new.equity.to_numpy(), old.equity.to_numpy(), rtol=0, atol=1e-9)
    assert [(t.entry_ts, t.exit_ts, round(t.net_pnl, 9)) for t in new.trades] == \
           [(t.entry_ts, t.exit_ts, round(t.net_pnl, 9)) for t in old.trades]


# --- C1 ---------------------------------------------------------------------------
def test_at_13_1_buy_stop_fills_at_its_price_inside_the_bar():
    assert resolve_fill(buy("stop", 105), 100, 106, 99, 104) == 105


def test_at_13_2_buy_stop_gaps_to_the_open():
    assert resolve_fill(buy("stop", 105), 108, 110, 107, 109) == 108


def test_at_13_3_buy_limit_needs_a_trade_through():
    assert resolve_fill(buy("limit", 95), 100, 101, 95, 99) is None
    assert resolve_fill(buy("limit", 95), 100, 101, 94.9, 99) == 95
    assert resolve_fill(buy("limit", 95), 94, 96, 93, 95) == 94    # gap: open is better


def test_sell_side_mirrors_the_buy_side():
    assert resolve_fill(sell("stop", 95), 100, 101, 94, 96) == 95
    assert resolve_fill(sell("stop", 95), 92, 101, 90, 96) == 92
    assert resolve_fill(sell("limit", 110), 100, 110, 99, 105) is None
    assert resolve_fill(sell("limit", 110), 100, 110.1, 99, 105) == 110
    assert resolve_fill(buy("close"), 100, 101, 99, 100.5) == 100.5


def long_position_script(exits):
    # market entry decided on bar 0, fills at bar 1's open; `exits` issued on bar 1
    return {0: (buy("market"),), 1: tuple(exits)}


def run_script(script, rows, intrabar=None, cost=FREE, freq="1D", **kw):
    return simulate_orders(OrderScript(script, **kw), ohlc(rows, freq=freq), cost=cost, intrabar=intrabar)


EXIT_ROWS = flat(100, 2) + [(100, 111, 94, 100)] + flat(100, 3)


def test_at_13_4_stop_and_target_in_one_bar_assume_the_stop():
    result = run_script(long_position_script([sell("stop", 95), sell("limit", 110)]), EXIT_ROWS)
    assert len(result.trades) == 1
    assert result.trades[0].exit_fill == pytest.approx(95)
    assert result.diagnostics["ambiguous_bars"] == 1


def test_at_13_5_one_minute_replay_resolves_the_order():
    minutes = pd.DataFrame([(100, 111, 100, 110), (110, 110, 94, 95)], columns=["open", "high", "low", "close"],
                           index=pd.DatetimeIndex(["2024-01-03 00:00", "2024-01-03 00:01"]))
    result = run_script(long_position_script([sell("stop", 95), sell("limit", 110)]), EXIT_ROWS, intrabar=minutes)
    assert result.trades[0].exit_fill == pytest.approx(110)
    assert result.diagnostics["ambiguous_bars"] == 0
    reversed_minutes = minutes.iloc[::-1].copy()
    reversed_minutes.index = minutes.index
    stopped = run_script(long_position_script([sell("stop", 95), sell("limit", 110)]), EXIT_ROWS,
                         intrabar=reversed_minutes)
    assert stopped.trades[0].exit_fill == 95


def test_at_13_6_entry_with_attached_stop_in_the_same_bar():
    entry = buy("stop", 105, attach=(sell("stop", 102),))
    rows = flat(100, 2) + [(100, 106, 101, 104)] + flat(104, 3)
    result = run_script({1: (entry,)}, rows)
    t = result.trades[0]
    assert (t.entry_fill, t.bars_held) == (105, 0)
    assert t.exit_fill == pytest.approx(102)
    assert result.diagnostics["ambiguous_bars"] == 1


def test_at_13_7_orders_expire_after_one_bar():
    rows = flat(100, 2) + [(100, 104, 99, 100), (100, 110, 99, 100)] + flat(100, 2)
    result = run_script({1: (buy("stop", 105),)}, rows)
    assert result.trades == []


def test_both_entry_stops_triggering_cancel_each_other():
    rows = flat(100, 2) + [(100, 106, 94, 100)] + flat(100, 3)
    both = (buy("stop", 105), Order("stop", "enter_short", 95))
    result = run_script({1: both}, rows, cost=PERP, long_only=False)
    assert result.trades == [] and result.diagnostics["ambiguous_bars"] == 1


def test_orders_are_checked():
    with pytest.raises(ValueError):
        run_script({1: (buy("stop"),)}, flat(100, 6))
    with pytest.raises(ValueError):
        run_script({1: (Order("market", "sideways"),)}, flat(100, 6))


# --- C2 ---------------------------------------------------------------------------
def test_at_13_8_short_gains_when_price_falls():
    rows = [(100, 100, 100, 100)] * 2 + [(90, 90, 90, 90)] * 4
    script = {0: (Order("market", "enter_short"),), 1: (Order("market", "exit_short"),)}
    result = run_script(script, rows, cost=PERP, long_only=False)
    assert result.final == pytest.approx(11_000, rel=1e-6)
    assert result.trades[0].side == -1 and result.trades[0].ret == pytest.approx(0.10, rel=1e-6)


def test_at_13_9_shorts_need_funding_configuration():
    with pytest.raises(PreflightError):
        run_script({}, flat(100, 6), long_only=False)                       # spot profile
    # owner 2026-12-12 (file 15): perp defaults = spot commission/slippage + 3 bps/day funding
    partial = resolve_cost_profile("binance", "perp", {"commission_bps": 5})
    assert (partial.commission_bps, partial.slippage_bps, partial.funding_bps_per_day) == (5, 5, 3)
    spot_with_none = resolve_cost_profile("binance", "perp",
                                          {"commission_bps": 5, "slippage_bps": 5, "funding_bps_per_day": 1})
    assert spot_with_none.funding_bps_per_day == 1


def test_at_13_10_funding_is_charged_per_day_held():
    cost = resolve_cost_profile("binance", "perp", {"commission_bps": 0, "slippage_bps": 0,
                                                    "funding_bps_per_day": 3})
    script = {0: (Order("market", "enter_short"),), 10: (Order("market", "exit_short"),)}
    result = run_script(script, flat(100, 16), cost=cost, long_only=False)
    t = result.trades[0]
    assert t.bars_held == 10
    assert t.funding == pytest.approx(t.notional * 0.003, rel=1e-9)
    assert t.net_pnl == pytest.approx(-t.funding, rel=1e-9)
    assert result.final == pytest.approx(10_000 - t.funding, rel=1e-9)


def test_reversal_is_two_fills_and_two_commissions():
    cost = resolve_cost_profile("binance", "perp", {"commission_bps": 10, "slippage_bps": 0,
                                                    "funding_bps_per_day": 0})
    script = {0: (Order("market", "enter_long"),),
              1: (Order("market", "exit_long"), Order("market", "enter_short")),
              2: (Order("market", "exit_short"),)}
    result = run_script(script, flat(100, 7), cost=cost, long_only=False)
    assert [t.side for t in result.trades] == [1, -1]
    assert all(t.commission > 0 for t in result.trades)
    assert result.trades[0].exit_ts == result.trades[1].entry_ts


def test_targets_can_go_short_when_allowed():
    from tests.helpers.models import Scripted
    model = Scripted([-1, -1, 0, 0, 0, 0])
    model.long_only = False
    result = run_model(model, ohlc([(100, 100, 100, 100)] * 2 + [(90, 90, 90, 90)] * 4), cost=PERP)
    assert result.trades[0].side == -1 and result.final == pytest.approx(11_000, rel=1e-6)
    with pytest.raises(ValueError):
        run_model(Scripted([-1] * 6), ohlc(flat(100, 6)), cost=resolve_cost_profile("binance"),
                  force_order_engine=True)


# --- C3 ---------------------------------------------------------------------------
def test_at_13_11_units_scale_in_and_out_as_one_package():
    rows = [(p, p, p, p) for p in (100, 100, 110, 120, 130, 130, 130, 130)]
    script = {0: (buy("market", units=1),), 1: (buy("market", units=1),),
              2: (sell("market", units=1),), 3: (sell("market", units=1),)}
    result = run_script(script, rows, max_units=2)
    assert len(result.trades) == 1
    # an independent loop over the same rules: each unit is half of equity at its entry
    q1 = 10_000 / 2 / 100
    # half of equity would be 5,250, but only 5,000 is cash: no leverage, so the unit is capped
    q2 = 5_000 / 110
    total = q1 + q2
    out1 = total / 2
    pnl = out1 * 120 + (total - out1) * 130 - (q1 * 100 + q2 * 110)
    t = result.trades[0]
    assert t.notional == pytest.approx(q1 * 100 + q2 * 110, rel=1e-6)
    assert t.net_pnl == pytest.approx(pnl, rel=1e-6)
    assert t.ret == pytest.approx(pnl / (q1 * 100 + q2 * 110), rel=1e-6)
    assert result.final - 10_000 == pytest.approx(pnl, rel=1e-6)


def test_units_never_exceed_the_maximum():
    script = {0: (buy("market", units=1),), 1: (buy("market", units=1),), 2: (buy("market", units=1),)}
    result = run_script(script, flat(100, 8), max_units=2)
    assert len(result.trades) == 1
    assert result.trades[0].notional == pytest.approx(10_000, rel=1e-6)   # two units, not three


# --- C4 ---------------------------------------------------------------------------
def test_at_13_12_session_drops_entries_outside_the_window_but_not_exits():
    session = SessionWindow("09:30", "13:30", "UTC")
    rows = flat(100, 60)
    script = {13: (buy("market"),),                      # would fill at 14:00: outside
              33: (buy("market"),),                      # fills 10:00 next day: inside
              38: (sell("market"),)}                     # would fill at 15:00: exits are not limited
    result = run_script(script, rows, timeframe="1h", freq="1h", session=session)
    assert result.diagnostics["dropped_entries"] == 1
    t = result.trades[0]
    assert (t.entry_ts, t.exit_ts) == (pd.Timestamp("2024-01-02 10:00"), pd.Timestamp("2024-01-02 15:00"))


def test_session_window_uses_the_open_time_and_a_timezone():
    window = SessionWindow("09:30", "13:30", "UTC")
    assert window.inside("2024-01-01 09:30") and not window.inside("2024-01-01 13:30")
    ist = SessionWindow("09:15", "15:30", "Asia/Kolkata")
    assert ist.inside("2024-01-01 04:00") and not ist.inside("2024-01-01 10:30")
    with pytest.raises(ValueError):
        SessionWindow("13:30", "09:30")


def test_new_timeframes_and_daily_session_end():
    assert (bars_per_day("binance", "30m"), bars_per_day("binance", "5m")) == (48, 288)
    index = pd.date_range("2024-01-01 22:00", periods=6, freq="1h")
    assert daily_session_end(index).tolist() == [False, True, False, False, False, False]


# --- C5 shadow trades -------------------------------------------------------------
from execution_sim.order_sim import OrderEngine                        # noqa: E402
from execution_sim.shadow import ShadowBook                             # noqa: E402
from strategies.signals.base import Decision, SignalModel                # noqa: E402
from tests.helpers.models import Scripted                               # noqa: E402

SHADOW_TARGETS = [0, 1, 1, 0, 0, 1, 1, 1, 0, 0, 0, 0]
SHADOW_ROWS = [(p, p + 1, p - 1, p) for p in (100, 101, 103, 102, 99, 98, 100, 104, 103, 101, 100, 100)]


class Shadowing(SignalModel):
    """Takes the rule set's signal only if not vetoed, and keeps a shadow book of the rules."""

    id = "shadowing"

    def __init__(self, veto):
        self.veto = veto
        super().__init__({}, "binance", "1d")

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        return {"bars": bars}

    def decide(self, i, ind, pos, state):
        if "shadow" not in state:
            state["shadow"] = ShadowBook(Scripted(SHADOW_TARGETS), ind["bars"], self.run_cost)
        state["shadow"].advance(i)
        return Decision(0 if self.veto else SHADOW_TARGETS[i])


def drive(model):
    engine = OrderEngine(model, ohlc(SHADOW_ROWS), cost=FREE)
    for i in range(engine.n):
        engine.step(i)
    return engine


def test_at_13_13_shadow_book_ignores_the_live_position():
    taken, vetoed = drive(Shadowing(veto=False)), drive(Shadowing(veto=True))
    assert len(taken.trades) == 2 and vetoed.trades == []
    shadow_taken, shadow_vetoed = taken.state["shadow"], vetoed.state["shadow"]
    assert shadow_taken.trades == shadow_vetoed.trades
    assert shadow_taken.last_closed_pnl() == shadow_vetoed.last_closed_pnl() is not None
    assert shadow_taken.equity() == shadow_vetoed.equity()
    # the same fill rules and costs as a live run of those rules
    live = run_model(Scripted(SHADOW_TARGETS), ohlc(SHADOW_ROWS), cost=FREE, force_order_engine=True)
    assert [t.net_pnl for t in shadow_taken.trades] == [t.net_pnl for t in live.trades]


def test_shadow_book_is_causal():
    rows = SHADOW_ROWS

    def history(rows_used):
        book = ShadowBook(Scripted(SHADOW_TARGETS[: len(rows_used)]), ohlc(rows_used), FREE)
        for i in range(8):
            book.advance(i)
        return book.equity_history()

    changed = rows[:8] + [(500, 600, 400, 500)] * 4
    assert np.array_equal(history(rows), history(changed))
    book = ShadowBook(Scripted(SHADOW_TARGETS), ohlc(rows), FREE)
    with pytest.raises(ValueError):
        book.advance(1)


# --- C6 multi-series --------------------------------------------------------------
from execution_sim.multi import (MultiSignalModel, UniverseModel, benchmark_returns, ledger_symbol,  # noqa: E402
                                 simulate_multi, simulate_universe)


def latest(script, i):
    """The weights set by the most recent scripted bar (a model states what it wants each bar)."""
    earlier = [k for k in script if k <= i]
    return script[max(earlier)] if earlier else {}


class WeightScript(MultiSignalModel):
    id = "weight_script"

    def __init__(self, legs, script, market_neutral=False):
        self.legs, self.script, self.market_neutral = tuple(legs), script, market_neutral
        super().__init__({}, "binance", "1d")

    def warmup_days(self):
        return 0

    def prepare(self, frames):
        return {}

    def decide(self, i, ind, weights, state):
        return latest(self.script, i)


def drifting(n, step, start=100.0, skip=()):
    close = start + step * np.arange(n)
    frame = pd.DataFrame({"open": close, "high": close + 0.5, "low": close - 0.5, "close": close, "volume": 1.0},
                         index=pd.date_range("2024-01-01", periods=n, name="timestamp"))
    return frame.drop(frame.index[list(skip)])


def test_at_13_14_a_bar_missing_in_one_leg_is_skipped_and_counted():
    frames = {"A": drifting(60, 1.0), "B": drifting(60, -0.5, skip=[20])}
    model = WeightScript(["A", "B"], {2: {"A": 0.5, "B": -0.5}, 40: {}})
    result = simulate_multi(model, frames, cost=PERP)
    assert result.diagnostics["skipped_bars"] == 1
    assert len(result.equity) == 59 and pd.Timestamp("2024-01-21") not in result.equity.index
    with pytest.raises(PreflightError):
        simulate_multi(model, {"A": drifting(60, 1.0), "B": drifting(60, 1.0, skip=range(10, 20))}, cost=PERP)


def test_pair_package_trade_and_independent_pnl():
    frames = {"A": drifting(30, 1.0), "B": drifting(30, -0.5)}
    model = WeightScript(["A", "B"], {2: {"A": 0.5, "B": -0.5}, 12: {}})
    result = simulate_multi(model, frames, cost=PERP)
    assert len(result.trades) == 1
    # hand check: long A 0.5 of equity from open of bar 3 to open of bar 13, short B the same
    a_in, a_out = 103.0, 113.0
    b_in, b_out = 100 - 0.5 * 3, 100 - 0.5 * 13
    qa, qb = 0.5 * 10_000 / a_in, 0.5 * 10_000 / b_in
    expected = qa * (a_out - a_in) + qb * (b_in - b_out)
    t = result.trades[0]
    assert t.net_pnl == pytest.approx(expected, rel=1e-6)
    assert result.final - 10_000 == pytest.approx(expected, rel=1e-6)
    assert t.notional == pytest.approx(10_000, rel=1e-6)
    assert t.ret == pytest.approx(expected / 10_000, rel=1e-6)


def test_gross_exposure_and_unknown_legs_are_rejected():
    frames = {"A": drifting(30, 1.0), "B": drifting(30, 1.0)}
    for weights in ({"A": 0.8, "B": 0.4}, {"C": 0.1}):
        with pytest.raises(ValueError):
            simulate_multi(WeightScript(["A", "B"], {2: weights}), frames, cost=PERP)
    with pytest.raises(ValueError):
        simulate_multi(WeightScript(["A", "B"], {}), {"A": frames["A"]}, cost=PERP)


def test_a_short_leg_needs_funding():
    frames = {"A": drifting(30, 1.0), "B": drifting(30, 1.0)}
    model = WeightScript(["A", "B"], {2: {"A": 0.5, "B": -0.5}, 12: {}})
    with pytest.raises(PreflightError):
        simulate_multi(model, frames, cost=resolve_cost_profile("binance"))


def test_benchmark_is_the_first_leg_or_zero_for_market_neutral():
    series = {"A": pd.Series([0.01, -0.02]), "B": pd.Series([0.03, 0.03])}
    assert benchmark_returns(WeightScript(["A", "B"], {}), series).tolist() == [0.01, -0.02]
    assert benchmark_returns(WeightScript(["A", "B"], {}, market_neutral=True), series).tolist() == [0.0, -0.0]


def test_at_13_15_pair_trials_count_for_each_leg():
    from tests.helpers.db import sqlite_sessions
    from validation import ledger
    session = sqlite_sessions()()
    assert ledger_symbol(["ETHUSDT", "btcusdt"]) == "BTCUSDT|ETHUSDT"
    pair = ledger_symbol(["ETHUSDT", "BTCUSDT"])
    for symbol in (pair, "BTCUSDT", "XRPUSDT", "BTCUSDTX|ETHUSDT"):
        ledger.record_trial(session, strategy="tsmom", symbol=symbol, exchange="binance", timeframe="1d",
                            params={}, context="manual")
    assert ledger.count_trials(session, "BTCUSDT") == 2      # the pair and BTCUSDT itself
    assert ledger.count_trials(session, "ETHUSDT") == 2      # the pair and BTCUSDTX|ETHUSDT
    assert ledger.count_trials(session, "XRPUSDT") == 1
    # a pair run counts every trial touching either leg (file 15)
    assert ledger.count_trials(session, "BTCUSDT|ETHUSDT") == 3
    assert {t.symbol for t in ledger.list_trials(session, "BTCUSDT")} == {pair, "BTCUSDT"}


# --- C7 cross-section -------------------------------------------------------------
class RankingUniverse(UniverseModel):
    id = "ranking_universe"

    def __init__(self, legs, script):
        self.legs, self.script = tuple(legs), script
        super().__init__({}, "binance", "1d")

    def warmup_days(self):
        return 0

    def prepare(self, frames):
        return {}

    def decide(self, i, ind, weights, state):
        return latest(self.script, i)


def test_universe_trades_are_per_symbol_and_biases_are_reported():
    frames = {"A": drifting(40, 1.0), "B": drifting(40, -0.3), "C": drifting(40, 0.2)}
    script = {2: {"A": 0.5, "B": 0.5}, 10: {"A": 0.5, "C": 0.5}, 20: {}}
    result = simulate_universe(RankingUniverse(["A", "B", "C"], script), frames, cost=PERP)
    assert sorted(t.entry_ts.day for t in result.trades) == [4, 4, 12]       # A and B, then C
    a = next(t for t in result.trades if t.exit_ts.day == 22 and t.entry_ts.day == 4)
    assert a.bars_held == 18 and a.net_pnl > 0                               # A held through the reshuffle
    b = next(t for t in result.trades if t.exit_ts.day == 12)
    assert b.net_pnl < 0 and b.bars_held == 8
    assert result.diagnostics["biases"][0]["status"] == "FAIL"
    assert result.final - 10_000 == pytest.approx(sum(t.net_pnl for t in result.trades), abs=1e-6)


def test_universe_membership_limits_weights():
    frames = {"A": drifting(40, 1.0), "B": drifting(40, 1.0)}
    membership = pd.DataFrame({"symbol": ["A", "B"], "from": ["2024-01-01", "2024-01-15"], "to": [None, None]})
    model = RankingUniverse(["A", "B"], {2: {"A": 0.5}, 5: {"A": 0.5, "B": 0.5}, 20: {}})
    with pytest.raises(ValueError):
        simulate_universe(model, frames, membership=membership, cost=PERP)
    ok = RankingUniverse(["A", "B"], {2: {"A": 0.5}, 16: {"A": 0.5, "B": 0.5}, 25: {}})
    result = simulate_universe(ok, frames, membership=membership, cost=PERP)
    assert "biases" not in result.diagnostics and len(result.trades) == 2


# --- C9 portfolio tools -------------------------------------------------------------
from validation.portfolio import combine, correlation_flags, kelly_weights, rolling_correlation  # noqa: E402


def daily_returns_pair(n=400, seed=5):
    rng = np.random.default_rng(seed)
    index = pd.date_range("2022-01-01", periods=n)
    a = pd.Series(rng.normal(0.001, 0.01, n), index=index)
    b = pd.Series(0.5 * a + rng.normal(0.0005, 0.01, n), index=index)
    return {"A": a, "B": b}


def test_combine_matches_a_direct_calculation():
    returns = daily_returns_pair()
    result = combine(returns, {"A": 0.6, "B": 0.4})
    direct = 0.6 * returns["A"] + 0.4 * returns["B"]
    assert np.allclose(result["returns"], direct)
    assert result["sharpe"] == pytest.approx(direct.mean() / direct.std(ddof=1) * np.sqrt(365))
    equity = (1 + direct).cumprod()
    assert result["max_drawdown"] == pytest.approx(float((1 - equity / equity.cummax()).max()), rel=1e-9) \
        or result["max_drawdown"] == pytest.approx(float((equity / equity.cummax() - 1).min()), rel=1e-9)
    assert result["correlation"].loc["A", "B"] == pytest.approx(np.corrcoef(returns["A"], returns["B"])[0, 1])
    for bad in ({"A": 0.8, "B": 0.4}, {"A": -0.1}, {"C": 0.1}):
        with pytest.raises(ValueError):
            combine(returns, bad)


def test_kelly_is_half_long_only_and_capped():
    returns = daily_returns_pair()
    full = kelly_weights(returns, fraction=1.0)
    half = kelly_weights(returns)
    cov, mu = pd.DataFrame(returns).cov().to_numpy(), pd.DataFrame(returns).mean().to_numpy()
    assert np.allclose(list(full["full"].values()), np.linalg.solve(cov, mu))
    assert all(half["weights"][k] == pytest.approx(max(0.0, 0.5 * full["full"][k])) or sum(half["weights"].values()) <= 1
               for k in ("A", "B"))
    assert sum(half["weights"].values()) <= 1 + 1e-12 and min(half["weights"].values()) >= 0
    losing = {"A": returns["A"], "B": -returns["A"] * 0.5 + 0.0001}
    assert kelly_weights(losing)["weights"]["B"] == 0.0


def test_correlation_flags_a_regime_change():
    n = 300
    rng = np.random.default_rng(2)
    index = pd.date_range("2022-01-01", periods=n)
    a = pd.Series(rng.normal(0, 0.01, n), index=index)
    b = pd.Series(np.where(np.arange(n) < 200, a.to_numpy(), rng.normal(0, 0.01, n)), index=index)
    assert len(rolling_correlation({"A": a, "B": b})["A|B"].dropna()) == n - 89
    flag = correlation_flags({"A": a, "B": b})
    assert len(flag) == 1 and flag[0]["pair"] == "A|B" and flag[0]["change"] < -0.3
    steady_pair = {"A": a, "B": a + pd.Series(rng.normal(0, 0.002, n), index=index)}
    assert correlation_flags(steady_pair) == []
