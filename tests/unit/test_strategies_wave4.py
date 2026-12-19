"""Wave 4 strategies (file 14): order-level, parameters in bars.

Mandatory tests (file 11 §0): (a) hand-computed fixtures AT-14.1-14.8, (b) causality on the
order engine (pending orders, equity and units before T unchanged when bars after T change),
(c) parity: not applicable — these models run on the order-level reference simulator only
(DEC-15); AT-14.9 instead compares 1-minute replay with bar-only resolution, (d) invalid
parameters, (e) listing, (f) causality manifest, (g) manual backtests (run separately).
"""
import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from execution_sim.order_sim import CASH_BUFFER, OrderEngine, simulate_orders
from execution_sim.simulate import run_model
from strategies.signals.base import Position
from strategies.signals.registry import SIGNAL_REGISTRY, create, grid
from strategies.signals.turtle import TurtleS1Rules
from tests.helpers.db import sqlite_sessions
from tests.helpers.synth import gbm_bars
from validation import ledger
from validation.ga import EvaluationLimit, GeneSpace, GeneticSearch, ledger_recorder

WAVE4_IDS = ["donchian_slope", "turtle_s1", "turtle_s2", "momentum_surge", "luxor", "narrow_range_day"]
FREE = resolve_cost_profile("binance", overrides={"commission_bps": 0, "slippage_bps": 0})
TICK = 0.01


def frame(rows, start="2024-01-01", freq="1D"):
    """rows: (open, high, low, close)."""
    out = pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype="float64",
                       index=pd.date_range(start, periods=len(rows), freq=freq, name="timestamp"))
    out["volume"] = 1.0
    out.attrs["tick_size"] = TICK
    return out


def model(name, params=None, tf=None):
    return create(name, params or {}, "binance", tf or SIGNAL_REGISTRY[name].timeframes[0], unchecked=True)


def engine_for(m, bars, cost=FREE):
    eng = OrderEngine(m, bars, cost=cost)
    eng.fills = []
    original = eng._fill

    def record(i, bf):
        eng.fills.append((i, bf.order.tag, round(bf.raw, 6), bf.order.units))
        original(i, bf)
    eng._fill = record
    return eng


def step_to(eng, last):
    for i in range(last + 1):
        eng.step(i)
    return eng


# --- (a) fixtures ---------------------------------------------------------------------
def surge_bars():
    flat = [(100, 105, 95, 100)] * 4                         # H - L = 10, close 100
    return frame(flat + [(101, 110, 100, 105), (104, 109, 99, 100), (99, 100, 92, 93), (93, 94, 92, 93)])


def test_at_14_1_momentum_surge_entry():
    eng = step_to(engine_for(model("momentum_surge"), surge_bars()), 4)
    assert eng.fills[0] == (4, "entry:surge", 105.5, 1)      # close 100 + 0.55 * 10; open 101, high 110


def test_at_14_2_momentum_surge_exit():
    eng = step_to(engine_for(model("momentum_surge"), surge_bars()), 6)
    # bar 4 closes at 105 -> stop 97.5, bar 5 low 99 holds; bar 5 closes at 100 -> stop 92.5, bar 6 low 92
    assert eng.fills[1] == (6, "exit:surge", 92.5, 1)


def turtle_bars(low=90.0, n=40):
    rows = [(100, 101, low, 100)] * 25 + [(100, 103, 99, 102)] + [(102, 103, 101, 102)] * (n - 26)
    return frame(rows)


def test_at_14_3_turtle_s1_breakout_and_money_stop():
    eng = step_to(engine_for(model("turtle_s1"), turtle_bars()), 25)
    assert eng.fills[0] == (25, "entry:breakout", 101.01, 1)  # 20-bar high 101 + one tick
    stop = eng.pending[0]
    assert stop.tag == "exit:money"
    # qty = capital / entry (less the cash buffer), so the money stop is a 2% move: 0.98 x entry
    assert stop.price == pytest.approx(101.01 - 0.02 * 101.01 / CASH_BUFFER, rel=1e-12)
    assert stop.price == pytest.approx(0.98 * 101.01, rel=1e-8)
    tight = step_to(engine_for(model("turtle_s1"), turtle_bars(low=99.5)), 25)
    # 10-bar lowest low is the breakout bar's 99: channel 98.99 is above the money stop 98.9898
    assert tight.pending[0].tag == "exit:channel" and tight.pending[0].price == pytest.approx(98.99)


def ltlf_closes():
    closes = [100.0] * 25
    closes += [101 + k for k in range(16)]                    # 25-40: breakout to 116 (trade 1 wins)
    closes += [115, 112, 108, 104]                            # 41-44: channel exit
    closes += [104] * 5                                       # 45-49
    closes += [106, 108, 110, 112, 114, 116, 117]             # 50-56: breakout above 116.2 at 116.21
    closes += [116, 113, 112]                                 # 57-59: money stop 0.98 x 116.21 (trade 2 loses)
    closes += [112] * 10 + [114, 116, 118, 120, 122] + [122] * 5   # 72: breakout above 117.2 (trade 3)
    return closes


def ltlf_bars():
    closes = ltlf_closes()
    opens = [closes[0]] + closes[:-1]
    return frame([(o, max(o, c) + 0.2, min(o, c) - 0.2, c) for o, c in zip(opens, closes)])


def test_at_14_4_turtle_s1_skips_the_trade_after_a_winner():
    bars = ltlf_bars()
    rules = simulate_orders(TurtleS1Rules({}, "binance", "1d"), bars, cost=FREE).trades
    assert len(rules) == 3 and rules[0].net_pnl > 0 and rules[1].net_pnl < 0
    real = simulate_orders(model("turtle_s1"), bars, cost=FREE).trades
    assert [t.entry_ts for t in real] == [rules[0].entry_ts, rules[2].entry_ts]   # second one shadowed


def test_at_14_5_turtle_s2_no_filter_and_tighter_exit():
    rows = [(100, 101, 90, 100)] * 60 + [(100, 103, 99, 102)] + [(102, 103, 101, 102)] * 5
    eng = step_to(engine_for(model("turtle_s2"), frame(rows)), 60)
    assert eng.fills[0] == (60, "entry:breakout", 101.01, 1)
    assert eng.pending[0].tag == "exit:money"                 # 20-bar low 90 - tick is looser
    rows = [(100, 101, 99.5, 100)] * 60 + [(100, 103, 99.5, 102)] + [(102, 103, 101, 102)] * 5
    eng = step_to(engine_for(model("turtle_s2"), frame(rows)), 60)
    assert eng.pending[0].tag == "exit:channel" and eng.pending[0].price == pytest.approx(99.49)
    assert not model("turtle_s2").filtered


def slope_bars(n=40, step=0.01):
    closes = 100 + step * np.arange(n)
    opens = np.r_[closes[0], closes[:-1]]
    return frame(list(zip(opens, closes + 1, closes - 1, closes)))


def test_at_14_6_donchian_slope_no_order_on_a_falling_slope():
    eng = engine_for(model("donchian_slope"), slope_bars(step=-0.01))
    for i in range(eng.n - 2):
        eng.step(i)
        assert eng.pending == []


def test_at_14_6_donchian_slope_trail_arms_exactly_at_five_atr():
    bars = slope_bars()
    m = model("donchian_slope")
    ind = m.prepare(bars)
    entry_bar = 20                                            # first order (bar 19) fills on bar 20
    level = ind["channel"][19]
    atr = ind["atr"][entry_bar]

    def stop_after(best_high):
        b = bars.copy()
        b.iloc[entry_bar] = [level, level + 0.5, level - 0.5, level, 1.0]   # open at the stop: fill = level
        b.iloc[entry_bar + 1] = [level, best_high, level - 0.5, level, 1.0]
        eng = step_to(engine_for(model("donchian_slope"), b), entry_bar + 1)
        assert eng.fills[0][:3] == (entry_bar, "entry:channel", round(level, 6))
        a = m.prepare(b)["atr"][entry_bar]
        return eng.pending[0], a

    _, a_exact = stop_after(level + 5 * atr)                  # ATR at the entry bar of the altered bars
    armed, a = stop_after(level + 5 * a_exact)
    assert armed.tag == "exit:trail" and armed.price == pytest.approx(level + 5 * a - 2 * a)
    below, a = stop_after(level + 5 * a_exact - 1e-6)
    assert below.tag == "exit:stop" and below.price == pytest.approx(level - 3 * a)


def luxor_bars(cross_at="2024-01-03 10:00", fall_after=None):
    """30m bars at 100; a jump to 101 at `cross_at` makes sma(1) cross sma(3)."""
    index = pd.date_range("2024-01-01", periods=48 * 5, freq="30min", name="timestamp")
    close = pd.Series(100.0, index=index)
    k = index.get_loc(pd.Timestamp(cross_at))
    close.iloc[k:] = 101.0
    if fall_after is not None:
        close.iloc[k + fall_after:] = 99.0
    rows = []
    for j, c in enumerate(close):
        o = close.iloc[j - 1] if j else c
        rows.append((o, max(o, c) + 0.1, min(o, c) - 0.1, c))
    out = frame(rows, freq="30min")
    return out, k


def luxor_orders(bars):
    m = model("luxor", {"fast": 1, "slow": 3})
    ind, state, out = m.prepare(bars), m.new_state(), []
    for i in range(len(bars)):
        out.append(m.decide(i, ind, Position(), state).orders)
    return out


def test_at_14_7_luxor_order_inside_window():
    bars, k = luxor_bars()
    orders = luxor_orders(bars)
    assert orders[k][0].kind == "stop" and orders[k][0].price == pytest.approx(101.1 + TICK)
    assert orders[k][0].attach[0].price == pytest.approx((101.1 + TICK) * 0.997)
    assert orders[k][0].attach[1].price == pytest.approx((101.1 + TICK) * 1.019)


def test_at_14_7_luxor_no_order_outside_window_or_after_cancel():
    bars, k = luxor_bars(cross_at="2024-01-03 20:00")
    assert all(not o for o in luxor_orders(bars)[k:k + 20])   # 20:00 to 06:00: outside the window
    bars, k = luxor_bars(cross_at="2024-01-03 10:00", fall_after=1)
    orders = luxor_orders(bars)
    assert orders[k] and all(not o for o in orders[k + 1:])   # fast < slow from k+1: setup cancelled


def nr_day(open_, high, low, close):
    return [(open_, high, low, close)] + [(close, close, close, close)] * 287


def narrow_range_bars(variant):
    days = []
    days += [(100, 100, 100, 100)] * 288                      # day 0
    days += [(100, 110, 90, 100)] + [(100, 100, 100, 100)] * 287   # day 1: TR 20
    days += [(100, 102, 99, 101)] + [(101, 101, 101, 101)] * 287   # day 2: TR 3, close up
    day3 = [(101, 101, 101, 101),                              # first bar: open 101 -> stop 103.3
            (101, 104, 101, 103.5),                            # entry at 103.3, 2 units
            (104, 107, 104, 106.5),                            # high 107 > 103.3 + 2.875: armed
            (106, 106, 104, 104.5)]                            # 1 unit out at 107 - 2.875 = 104.125
    if variant == "breakeven":
        day3 += [(104, 104, 103, 103.2)] + [(103.2,) * 4] * 100 + [(103.2, 110, 103.2, 105)] + [(105,) * 4] * 181
    else:
        day3 += [(104.5,) * 4] * 283 + [(104.5, 104.6, 104.4, 104.6)]
    days += day3
    days += [(104.6,) * 4] * 288                               # day 4
    return frame(days, freq="5min")


@pytest.mark.parametrize("variant", ["breakeven", "day_close"])
def test_at_14_8_narrow_range_day(variant):
    bars = narrow_range_bars(variant)
    m = model("narrow_range_day", {"tr_days": 2})
    eng = engine_for(m, bars)
    for i in range(eng.n):
        eng.step(i)
    first = 3 * 288
    rng = (20 + 3) / 2
    assert eng.fills[0] == (first + 1, "entry:narrow", round(101 + 0.2 * rng, 6), 2)
    assert eng.fills[1] == (first + 3, "exit:scale", round(107 - 0.25 * rng, 6), 1)
    if variant == "breakeven":
        assert eng.fills[2] == (first + 4, "exit:breakeven", round(101 + 0.2 * rng, 6), 1)
    else:
        assert eng.fills[2] == (first + 287, "exit:day_close", 104.6, 1)
    assert len(eng.fills) == 3 and len(eng.trades) == 1       # one entry per day; day 4 not narrow


# --- (b)/(f) causality on the order engine -------------------------------------------
CAUSAL_FREQ = {"1d": ("1D", 400, 300), "30m": ("30min", 48 * 30, 48 * 22), "5m": ("5min", 288 * 40, 288 * 32)}


def synth(freq, n, seed):
    bpd = {"1D": 1, "30min": 48, "5min": 288}[freq]
    rng = np.random.default_rng(seed)
    sigma = 0.03 / np.sqrt(bpd)
    c = 100 * np.exp(np.cumsum(rng.normal(0, sigma, n)))
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, sigma / 2, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, sigma / 2, n)))
    out = pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": 1.0},
                       index=pd.date_range("2024-01-01", periods=n, freq=freq, name="timestamp"))
    out.attrs["tick_size"] = TICK
    return out


def trace(m, bars, upto):
    eng = OrderEngine(m, bars, cost=resolve_cost_profile("binance"))
    seen = []
    for i in range(upto):
        eng.step(i)
        seen.append((list(eng.pending), float(eng.equity[i]), eng.units))
    return seen


@pytest.mark.parametrize("name", WAVE4_IDS)
def test_wave4_causality(name):
    freq, n, cut = CAUSAL_FREQ[SIGNAL_REGISTRY[name].timeframes[0]]
    bars = synth(freq, n, seed=4)
    future = bars.copy()
    rng = np.random.default_rng(9)
    future.iloc[cut:, :4] = future.iloc[cut:, :4].to_numpy() * rng.uniform(0.5, 2.0, (n - cut, 1))
    base = trace(model(name), bars, cut)
    assert base == trace(model(name), future, cut)
    assert base == trace(model(name), bars.iloc[:cut + 5].copy(), cut)   # +5: clear of the end-of-data exit
    assert any(p for p, _, _ in base), "the trace must contain orders"
    from validation.manifest import record_pass
    record_pass(name)


# --- invariants for order-level strategies (INV-3, INV-5 forms) ----------------------
@pytest.mark.parametrize("name", WAVE4_IDS)
def test_wave4_money_adds_up_and_never_exceeds_cash(name):
    freq, n, _ = CAUSAL_FREQ[SIGNAL_REGISTRY[name].timeframes[0]]
    result = simulate_orders(model(name), synth(freq, n, seed=12), cost=resolve_cost_profile("binance"))
    assert result.trades
    assert result.equity.iloc[-1] - result.initial == pytest.approx(sum(t.net_pnl for t in result.trades), abs=1e-6)
    cash, previous_exit = result.initial, pd.Timestamp.min
    for t in result.trades:
        assert t.entry_ts >= previous_exit
        assert t.qty * t.entry_fill <= cash * (1 + 1e-9)
        cash += t.net_pnl
        previous_exit = t.exit_ts


# --- AT-14.9: 1-minute replay against bar-only resolution ----------------------------
def minute_and_bars(rule, days, seed):
    minutes = gbm_bars(days * 1440, seed=seed, freq="1min", daily_vol=0.04)
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    bars = minutes.resample(rule).agg(agg).dropna()
    for frame_ in (minutes, bars):
        frame_.attrs["tick_size"] = TICK
    return minutes, bars


REPLAY = {"1d": ("1D", 120), "30m": ("30min", 20), "5m": ("5min", 20)}


@pytest.mark.parametrize("name", WAVE4_IDS)
def test_at_14_9_minute_replay_against_bar_only(name):
    tf = SIGNAL_REGISTRY[name].timeframes[0]
    rule, days = REPLAY[tf]
    params = {"tr_days": 3} if name == "narrow_range_day" else ({"fast": 1, "slow": 21} if name == "luxor" else {})
    minutes, bars = minute_and_bars(rule, days, seed=6)
    cost = resolve_cost_profile("binance")
    bar_only = run_model(model(name, params), bars, cost=cost)
    replay = run_model(model(name, params), bars, cost=cost, intrabar=minutes)
    assert bar_only.diagnostics["intrabar"] is False and replay.diagnostics["intrabar"] is True
    # A replay can still be ambiguous inside one minute (an entry and its attached exit), so
    # the counts are reported; when neither run is ambiguous they must agree trade for trade.
    if bar_only.diagnostics["ambiguous_bars"] == 0 and replay.diagnostics["ambiguous_bars"] == 0:
        assert [(t.entry_ts, t.exit_ts) for t in bar_only.trades] == [(t.entry_ts, t.exit_ts) for t in replay.trades]
    print(f"{name}: bar-only {len(bar_only.trades)} trades, final {bar_only.final:.2f}, "
          f"ambiguous {bar_only.diagnostics['ambiguous_bars']}; replay {len(replay.trades)} trades, "
          f"final {replay.final:.2f}, ambiguous {replay.diagnostics['ambiguous_bars']}")


# --- AT-14.10: GA harness ----------------------------------------------------------------
SPACE = GeneSpace({"fast": (1, 2, 3), "slow": tuple(range(21, 45))})


def toy_fitness(params):
    return -abs(params["slow"] - 33) - 0.1 * params["fast"]


def test_at_14_10_same_seed_same_result():
    a = GeneticSearch(SPACE, toy_fitness, seed=7).run()
    b = GeneticSearch(SPACE, toy_fitness, seed=7).run()
    assert (a.best, a.best_score, a.evaluations, a.history) == (b.best, b.best_score, b.evaluations, b.history)
    assert a.best == {"fast": 1, "slow": 33}


def test_at_14_10_the_501st_evaluation_is_refused():
    big = GeneSpace({f"g{k}": tuple(range(10)) for k in range(4)})
    search = GeneticSearch(big, lambda p: sum(p.values()), seed=1, population=50, generations=100, mutation=1.0)
    result = search.run()
    assert result.evaluations == 500
    unseen = next(key for key in np.ndindex(10, 10, 10, 10) if key not in search.scores)
    with pytest.raises(EvaluationLimit):
        search.evaluate({f"g{k}": v for k, v in enumerate(unseen)})
    seen = next(iter(search.scores))
    assert search.evaluate({f"g{k}": v for k, v in enumerate(seen)}) == sum(seen)   # repeats are free
    with pytest.raises(ValueError):
        GeneticSearch(big, sum, seed=1, max_evaluations=501)


def test_at_14_10_ledger_count_equals_distinct_evaluations():
    session = sqlite_sessions()()
    record = ledger_recorder(session, strategy="luxor", symbol="BTCUSDT", exchange="binance", timeframe="30m")
    result = GeneticSearch(SPACE, toy_fitness, seed=3, record=record).run()
    rows = ledger.list_trials(session, "BTCUSDT")
    assert len(rows) == result.evaluations and {r.context for r in rows} == {"wfa_is"}


# --- (d) invalid parameters, grids, listing ----------------------------------------------
@pytest.mark.parametrize("name,params", [
    ("donchian_slope", {"slope_len": 1}),
    ("donchian_slope", {"channel": 0}),
    ("turtle_s1", {"money_stop": 1.5}),
    ("turtle_s2", {"entry_len": 2.5}),
    ("momentum_surge", {"entry_mult": -1}),
    ("luxor", {"fast": 44, "slow": 21}),
    ("luxor", {"stop_pct": 1.0}),
    ("narrow_range_day", {"unknown": 1}),
])
def test_wave4_invalid_parameters(name, params):
    with pytest.raises(ValueError):
        model(name, params)


def test_wave4_grids_timeframes_and_venues():
    assert [len(grid(SIGNAL_REGISTRY[i])) for i in WAVE4_IDS] == [1, 1, 1, 1, 8, 1]
    for name in WAVE4_IDS:
        meta = SIGNAL_REGISTRY[name]
        assert meta.window_unit == "bars" and meta.venue_fit == ("binance",)
        with pytest.raises(ValueError):
            create(name, None, "binance", "4h")               # one timeframe only
        assert create(name, None, "binance", meta.timeframes[0]).needs_order_engine


def test_tick_size_comes_from_the_symbol():
    bars = turtle_bars()
    del bars.attrs["tick_size"]
    with pytest.raises(ValueError, match="no symbol"):
        model("turtle_s1").prepare(bars)
    bars.attrs["symbol"] = "XRPUSDT"
    assert model("turtle_s1").prepare(bars)["entry"][25] == pytest.approx(103 + 0.0001)
    bars.attrs["symbol"] = "NOPEUSDT"
    with pytest.raises(ValueError, match="not known"):
        model("turtle_s1").prepare(bars)


# --- Intrabar index: same sub-bars as a pandas slice -------------------------------------
@pytest.mark.parametrize("tz", [None, "UTC"])
def test_intrabar_window_matches_pandas_slice(tz):
    from datetime import timedelta
    from execution_sim.order_sim import Intrabar
    minutes, bars = minute_and_bars("30min", 2, seed=3)
    if tz:
        minutes = minutes.tz_localize(tz) if minutes.index.tz is None else minutes
        bars = bars.tz_localize(tz) if bars.index.tz is None else bars
    ib = Intrabar(minutes)
    span = timedelta(minutes=30)
    for start in bars.index:
        sub = minutes.loc[start: start + span - timedelta(microseconds=1)]
        want = list(zip(sub["open"], sub["high"], sub["low"], sub["close"]))
        assert ib.window(start, start + span) == want
    assert ib.window(bars.index[-1] + span * 10, bars.index[-1] + span * 11) is None


def test_missing_minute_bars_are_counted():
    minutes, bars = minute_and_bars("30min", 20, seed=6)
    cost = resolve_cost_profile("binance")
    params = {"fast": 1, "slow": 21}
    full = run_model(model("luxor", params), bars, cost=cost, intrabar=minutes)
    assert full.diagnostics["unreplayed_bars"] == 0
    half = minutes[minutes.index < minutes.index[len(minutes) // 2]]
    part = run_model(model("luxor", params), bars, cost=cost, intrabar=half)
    assert part.diagnostics["unreplayed_bars"] > 0


def test_turtle_money_stop_follows_equity_at_entry():
    """Owner 2026-12-20: the 2% money stop uses the equity at entry, so it stays a ~2% move
    after the account has grown (with the initial capital it shrank to ~0.2%)."""
    bars = ltlf_bars()
    eng = OrderEngine(TurtleS1Rules({}, "binance", "1d"), bars, cost=FREE)
    stops = []
    for i in range(eng.n):
        eng.step(i)
        pos = eng.position()
        if pos.side and eng.pending and eng.pending[0].tag == "exit:money":
            stops.append((pos.entry_equity, eng.pending[0].price / pos.entry_price))
    grown = [s for s in stops if s[0] > 10_000 * 1.05]
    assert grown, "the second trade must start with more than the initial capital"
    for _, ratio in stops:
        assert ratio == pytest.approx(0.98, abs=1e-6)
