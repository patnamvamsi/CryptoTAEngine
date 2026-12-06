"""File 13 C8 components: each on a hand-computed fixture, then causality (AT-13.16)."""
import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from execution_sim.order_sim import OrderEngine, simulate_orders
from strategies.signals.base import Decision, Position, SignalModel
from strategies.signals.components import (COMPONENTS, EX01, EX02, EX03, EX04, EX05, EX07, FL01, FL02, FL03,
                                           FL04, FL05, FL06, OV12, VariantModel, make_variant, parse_variant)
from strategies.signals.registry import create
from tests.helpers.synth import gbm_bars

FREE = resolve_cost_profile("binance", overrides={"commission_bps": 0, "slippage_bps": 0})


class LongFrom(SignalModel):
    """Wants to be long from bar START on."""

    id = "long_from"
    START = 25

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        return {}

    def decide(self, i, ind, pos, state):
        return Decision(1 if i >= self.START else 0)


def base(start=25, exchange="binance", timeframe="1d"):
    cls = type("LongFromN", (LongFrom,), {"START": start})
    return cls({}, exchange, timeframe)


def steady(n, freq="1D"):
    """Every bar 99-101 around 100: true range 2, so ATR is exactly 2."""
    frame = pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1.0},
                         index=pd.date_range("2024-01-01", periods=n, freq=freq, name="timestamp"))
    return frame


def put(frame, **bars):
    """put(frame, b27=(open, high, low, close))"""
    for key, (o, h, l, c) in bars.items():
        frame.iloc[int(key[1:])] = [o, h, l, c, 1.0]
    return frame


def run(model, frame):
    return simulate_orders(model, frame, cost=FREE)


def fills(result):
    """(entry day, entry fill, exit day, exit fill) per trade, floats rounded."""
    return [(t.entry_ts.day, round(t.entry_fill, 6), t.exit_ts.day, round(t.exit_fill, 6)) for t in result.trades]


def variant(component, **kw):
    return make_variant(base(**kw), [component])


# --- exits --------------------------------------------------------------------------
def test_ex01_exit_when_the_close_is_two_atr_below_entry():
    # entry fills at the open of bar 26 (100); ATR there is 2, so the line is 96
    frame = put(steady(45), b30=(100, 100, 95.9, 95.9), b31=(95, 96, 94, 95))
    t = run(variant(EX01(m=2)), frame).trades[0]
    assert (t.entry_ts, t.exit_ts) == (frame.index[26], frame.index[31]) and round(t.exit_fill, 6) == 95
    on_the_line = put(steady(45), b30=(100, 100, 96, 96))
    result = run(variant(EX01(m=2)), on_the_line)
    assert len(result.trades) == 1 and result.trades[0].exit_ts == on_the_line.index[-1]   # 96 is not below 96


def test_ex02_profit_target_then_five_day_block():
    frame = put(steady(45), b28=(100, 106.5, 99, 106))
    result = run(variant(EX02(m=3)), frame)
    first, second = result.trades[0], result.trades[1]
    assert (first.exit_ts, round(first.exit_fill, 6)) == (frame.index[28], 106)       # 100 + 3 * 2
    assert second.entry_ts == frame.index[33]                              # exit bar 28 + 5 days


def test_ex03_adds_a_unit_on_each_further_extreme_up_to_the_maximum():
    frame = steady(70)
    for i, p in zip(range(47, 52), (101, 102, 103, 104, 105)):
        put(frame, **{f"b{i}": (p - 1, p, p - 1, p)})
    engine = OrderEngine(variant(EX03(days=40, max_units=3), start=45), frame, cost=FREE)
    units = []
    for i in range(engine.n):
        engine.step(i)
        units.append(engine.units)
    assert units[46] == 1 and units[47] == 1 and units[48] == 2 and units[49] == 3 and units[52] == 3
    assert len(engine.trades) == 1                                          # one package


def stop_target_frame(bar):
    return put(steady(45), b27=bar)


def test_ex04_bracket_stop_target_and_gap():
    stop = run(variant(EX04()), stop_target_frame((100, 101, 97, 98))).trades[0]
    assert (round(stop.exit_fill, 6), stop.bars_held) == (98, 1)                      # 100 - 1 * 2
    target = run(variant(EX04()), stop_target_frame((100, 106.5, 99, 106))).trades[0]
    assert round(target.exit_fill, 6) == 106                                          # 100 + 3 * 2
    gap = run(variant(EX04()), stop_target_frame((96, 97, 95, 96))).trades[0]
    assert round(gap.exit_fill, 6) == 96                                              # gapped through the stop
    both = run(variant(EX04()), stop_target_frame((100, 107, 97, 100)))
    assert round(both.trades[0].exit_fill, 6) == 98 and both.diagnostics["ambiguous_bars"] == 1


def test_ex05_initial_stop_then_trail_from_the_best_price():
    initial = run(variant(EX05()), put(steady(45), b27=(100, 101, 93.5, 94))).trades[0]
    assert round(initial.exit_fill, 6) == 94                                          # 100 - 3 * 2
    frame = put(steady(45), b27=(100, 110, 99, 109), b28=(108, 111, 105, 110))
    trail = run(variant(EX05()), frame).trades[0]
    # best 110 is 10 = 5 ATR in profit, so the stop moves to 110 - 2 * 2 = 106
    assert (trail.exit_ts, round(trail.exit_fill, 6)) == (frame.index[28], 106)
    not_yet = put(steady(45), b27=(100, 109.9, 99, 109), b28=(108, 111, 93, 94))
    assert round(run(variant(EX05()), not_yet).trades[0].exit_fill, 6) == 94          # 9.9 < 10: still the first stop


def above_entry(n=45):
    """Steady until the entry fill (bar 26), then trading above the entry price of 100."""
    frame = steady(n)
    frame.iloc[27:] = [101, 102, 100.5, 101, 1.0]
    return frame


def test_ex07_breakeven_stop_starts_after_n_days():
    early = put(above_entry(), b31=(101, 101, 99.5, 100.6))
    assert run(variant(EX07(N=5)), early).trades[0].exit_ts == early.index[-1]    # no stop yet
    late = put(above_entry(), b32=(100.5, 101, 99.5, 100))
    t = run(variant(EX07(N=5)), late).trades[0]
    assert (t.exit_ts, round(t.exit_fill, 6)) == (late.index[32], 100)


# --- filters ------------------------------------------------------------------------
def bars_with(n=60, **overrides):
    frame = steady(n)
    for key, (h, l) in overrides.items():
        frame.iloc[int(key[1:]), frame.columns.get_loc("high")] = h
        frame.iloc[int(key[1:]), frame.columns.get_loc("low")] = l
    return frame


def vetoed(component, frame, i, side=1):
    model = base()
    ind = component.prepare(model, frame)
    return component.veto_entry(model, ind, i, Position(), side, None)


def test_fl01_high_more_recent_than_low():
    assert vetoed(FL01(days=20), bars_with(b40=(110, 99), b35=(101, 90)), 45) is False       # 5 < 10
    assert vetoed(FL01(days=20), bars_with(b35=(110, 99), b40=(101, 90)), 45) is True        # 10 > 5
    assert vetoed(FL01(days=20), bars_with(b35=(110, 99), b40=(101, 90)), 45, side=-1) is False
    assert vetoed(FL01(days=20), bars_with(), 45) is True                                    # tie: not strictly more recent
    assert vetoed(FL01(days=20), bars_with(b40=(110, 99), b35=(101, 90)), 10) is True        # not enough history


def test_fl02_range_expanding():
    expanding = bars_with(b40=(105, 99))                    # last 10 days (36..45): range 6; days 16..25: range 2
    assert vetoed(FL02(), expanding, 45) is False
    assert vetoed(FL02(), bars_with(b20=(105, 99)), 45) is True        # older range 6 > recent 2
    assert vetoed(FL02(), bars_with(b20=(105, 99), b40=(105, 99)), 45) is True   # equal is not greater


def test_fl03_share_of_prior_bars_containing_the_close():
    def frame(k):
        f = steady(101)
        f[["open", "high", "low", "close"]] = [55, 60, 50, 55]
        f.iloc[:k, f.columns.get_loc("high")] = 101
        f.iloc[:k, f.columns.get_loc("low")] = 99
        f.iloc[100] = [100, 101, 99, 100, 1.0]              # today's close is 100
        return f
    assert vetoed(FL03(), frame(14), 100) is False           # 14 / 100 = 0.14 < 0.15
    assert vetoed(FL03(), frame(15), 100) is True            # 0.15 is not below 0.15
    assert vetoed(FL03(), frame(0), 100) is False
    assert vetoed(FL03(), frame(14), 50) is True             # fewer than 100 prior bars


def test_fl04_adx_threshold():
    n = 80
    close = 100.0 + np.arange(n)
    rising = pd.DataFrame({"open": np.r_[100.0, close[:-1]], "high": close + 0.5, "low": close - 0.5,
                           "close": close, "volume": 1.0}, index=pd.date_range("2024-01-01", periods=n))
    model = base()
    ind = FL04(a=25).prepare(model, rising)
    assert ind["adx"][70] == pytest.approx(100.0, abs=1e-6)    # +DI only: dx = 100 every day
    assert vetoed(FL04(a=25), rising, 70) is False
    assert vetoed(FL04(a=101), rising, 70) is True
    assert vetoed(FL04(a=25), steady(n), 70) is True            # no directional movement: ADX 0


def test_fl05_entry_window_outside_hours_is_dropped():
    frame = steady(72, freq="1h")
    model = make_variant(base(start=0, timeframe="1h"), [FL05(start="09:30", end="13:30", tz="UTC")])
    result = run(model, frame)
    assert result.trades[0].entry_ts == pd.Timestamp("2024-01-01 10:00")
    assert result.diagnostics["dropped_entries"] == 9          # fills at 01:00 ... 09:00
    assert model.dof == 4 and model.id.endswith("+FL-05(start=09:30,end=13:30,tz=UTC)")


class ScriptBase(SignalModel):
    id = "script_base"
    SCRIPT = [0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 0]

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        return {}

    def decide(self, i, ind, pos, state):
        return Decision(self.SCRIPT[i])


def flat_price_frame(prices):
    frame = pd.DataFrame({"open": prices, "high": prices, "low": prices, "close": prices, "volume": 1.0},
                         index=pd.date_range("2024-01-01", periods=len(prices), name="timestamp"))
    return frame.astype(float)


def test_fl06_only_after_a_losing_shadow_trade():
    # shadow trades: 100 -> 96 (loses), 96 -> 101 (wins), 101 -> 105 (wins)
    prices = [100, 100, 100, 98, 96, 96, 96, 99, 101, 101, 101, 103, 105, 105]
    model = make_variant(ScriptBase({}, "binance", "1d"), [FL06()])
    result = run(model, flat_price_frame(prices))
    assert fills(result) == [(7, 96, 9, 101)]


def test_ov12_trades_only_while_shadow_equity_has_risen():
    prices = [100, 100, 102, 104, 106, 105, 103, 101, 103, 106, 109, 109, 109]
    model = make_variant(base(start=0), [OV12(lookback_days=3)])
    result = run(model, flat_price_frame(prices))
    assert fills(result) == [(5, 106, 8, 101), (11, 109, 13, 109)]


# --- variants -----------------------------------------------------------------------
def test_variant_ids_parameters_and_dof():
    model = create("donchian_breakout+EX-01(m=3)+FL-04(a=20)", None, "binance", "1d")
    assert isinstance(model, VariantModel)
    assert model.id == "donchian_breakout+FL-04(adx_days=14,a=20)+EX-01(m=3)"     # filters first
    assert model.dof == 64 + 2 + 3 and model.needs_order_engine      # donchian 64, EX-01 2, FL-04 3
    assert create("donchian_breakout+EX-01", None, "binance", "1d").id == "donchian_breakout+EX-01(m=2)"
    assert parse_variant("tsmom+EX-02(m=2.5)+OV-12") == ("tsmom", [("EX-02", {"m": 2.5}), ("OV-12", {})])
    for bad in ("tsmom+EX-99", "tsmom+EX-01(x=1)", "tsmom+EX-01(m=a)", "tsmom+EX-01(m=0)", "tsmom+EX-01+EX-01"):
        with pytest.raises(ValueError):
            create(bad, None, "binance", "1d")
    assert EX01(m=2).wrap(create("tsmom", None, "binance", "1d")).id == "tsmom+EX-01(m=2)"


def test_a_variant_runs_on_real_looking_data_and_keeps_the_base_trades_when_it_never_triggers():
    bars = gbm_bars(500, seed=3, freq="1D", daily_vol=0.03)
    plain = create("donchian_breakout", None, "binance", "1d", unchecked=True)
    never = create("donchian_breakout+EX-01(m=1000)", None, "binance", "1d", unchecked=True)
    a = simulate_orders(plain, bars, cost=resolve_cost_profile("binance"))
    b = simulate_orders(never, bars, cost=resolve_cost_profile("binance"))
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert np.allclose(a.equity.to_numpy(), b.equity.to_numpy(), atol=1e-9)


# --- causality (AT-13.16) -----------------------------------------------------------
VARIANTS = ["tsmom+EX-01", "tsmom+EX-02", "tsmom+EX-03", "tsmom+EX-04", "tsmom+EX-05", "tsmom+EX-07",
            "tsmom+FL-01", "tsmom+FL-02", "tsmom+FL-03", "tsmom+FL-04", "tsmom+FL-06", "tsmom+OV-12",
            "donchian_breakout+EX-05+FL-02+OV-12"]


def trace(model, bars, upto):
    engine = OrderEngine(model, bars, cost=resolve_cost_profile("binance"))
    seen = []
    for i in range(upto):
        engine.step(i)
        seen.append((list(engine.pending), float(engine.equity[i]), engine.units))
    return seen


@pytest.mark.parametrize("text", VARIANTS)
def test_at_13_16_components_never_use_future_bars(text):
    bars = gbm_bars(400, seed=8, freq="1D", daily_vol=0.04)
    future = bars.copy()
    cut = 300
    future.iloc[cut:] = future.iloc[cut:] * np.random.default_rng(1).uniform(0.2, 5.0, (len(bars) - cut, 5))
    future.iloc[cut:, future.columns.get_loc("high")] = future.iloc[cut:][["open", "high", "low", "close"]].max(axis=1)
    future.iloc[cut:, future.columns.get_loc("low")] = future.iloc[cut:][["open", "high", "low", "close"]].min(axis=1)
    one = create(text, None, "binance", "1d", unchecked=True)
    two = create(text, None, "binance", "1d", unchecked=True)
    assert trace(one, bars, cut) == trace(two, future, cut)
    assert COMPONENTS and len(trace(one, bars, cut)) == cut
