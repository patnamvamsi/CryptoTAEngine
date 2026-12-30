"""File 16 calendar rules: SE-01 seasonal_index, SE-02 day_of_week, SE-04 day_of_month,
SE-05 last_bar_of_month. AT-S (a)-(f) plus each entry's check; AT-16.1 / AT-16.2.

(c) parity: seasonal_index (target model) reference vs backtrader; the other three use close or
stop orders and run on the order-level reference simulator only (DEC-15), as wave 4.
"""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from execution_sim.order_sim import OrderEngine, simulate_orders
from execution_sim.simulate import decision_trace, run_model
from strategies.signals import calendar_rules as cr
from strategies.signals.registry import SIGNAL_REGISTRY, create, grid
from tests.helpers.synth import gbm_bars

CALENDAR16_IDS = ["seasonal_index", "day_of_week", "day_of_month", "last_bar_of_month"]
FREE = resolve_cost_profile("binance", overrides={"commission_bps": 0, "slippage_bps": 0})


def model(name, params=None, exchange="binance", tf=None):
    return create(name, params or {}, exchange, tf or SIGNAL_REGISTRY[name].timeframes[0], unchecked=True)


def frame(closes, start, freq="1D", opens=None, index=None):
    c = np.asarray(closes, dtype="float64")
    o = np.r_[c[0], c[:-1]] if opens is None else np.asarray(opens, dtype="float64")
    idx = index if index is not None else pd.date_range(start, periods=len(c), freq=freq, name="timestamp")
    out = pd.DataFrame({"open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c,
                        "volume": 1.0}, index=pd.DatetimeIndex(idx, name="timestamp"))
    out.attrs["tick_size"] = 0.01
    return out


# --- calendar -------------------------------------------------------------------------

def test_next_session_follows_each_venue_calendar():
    assert cr.next_session(date(2024, 1, 12), "us_equity") == date(2024, 1, 16)   # MLK Monday
    assert cr.next_session(date(2024, 1, 12), "us_futures") == date(2024, 1, 16)
    assert cr.next_session(date(2024, 1, 12), "binance") == date(2024, 1, 13)
    assert cr.next_session(date(2024, 1, 12), "zerodha") == date(2024, 1, 15)
    assert cr.next_session(date(2024, 1, 25), "zerodha") == date(2024, 1, 29)     # Republic Day Friday


# --- (a) SE-02 day_of_week ---------------------------------------------------------------

def test_day_of_week_holds_monday_and_wednesday_close_to_close_on_crypto():
    bars = frame(np.linspace(100, 120, 21), "2024-01-01")            # Monday 1 Jan .. Sunday 21 Jan
    trades = simulate_orders(model("day_of_week"), bars, cost=FREE).trades
    spans = [(t.entry_ts.strftime("%a %d"), t.exit_ts.strftime("%a %d")) for t in trades]
    # orders start on bar 0 (Mon 1st): the first close it can buy is Tue 2nd, before Wed 3rd
    assert spans[:4] == [("Tue 02", "Wed 03"), ("Sun 07", "Mon 08"), ("Tue 09", "Wed 10"), ("Sun 14", "Mon 15")]
    for t in trades[:4]:
        assert t.entry_fill == pytest.approx(bars.loc[t.entry_ts, "close"])
        assert t.exit_fill == pytest.approx(bars.loc[t.exit_ts, "close"])


def test_day_of_week_buys_the_close_before_a_monday_holiday_wednesday_us():
    days = pd.bdate_range("2024-01-08", "2024-01-26")
    days = days[days != pd.Timestamp("2024-01-15")]                    # MLK: no session
    bars = frame(np.linspace(100, 110, len(days)), None, index=days)
    trades = simulate_orders(model("day_of_week", exchange="us_equity"), bars,
                             cost=resolve_cost_profile("us_equity", overrides={"commission_bps": 0,
                                                                                "slippage_bps": 0})).trades
    spans = [(t.entry_ts.strftime("%a %d"), t.exit_ts.strftime("%a %d")) for t in trades]
    # week of the 15th: no Monday, so only Tue 16th close -> Wed 17th close
    assert ("Fri 12", "Mon 15") not in spans
    assert spans[:4] == [("Tue 09", "Wed 10"), ("Tue 16", "Wed 17"), ("Fri 19", "Mon 22"), ("Tue 23", "Wed 24")]


# --- (a) SE-04 day_of_month --------------------------------------------------------------

def test_day_of_month_holds_the_27th_to_the_5th():
    bars = frame(np.linspace(100, 130, 45), "2024-01-15")              # 15 Jan .. 28 Feb (leap year)
    trades = simulate_orders(model("day_of_month"), bars, cost=FREE).trades
    spans = [(t.entry_ts.date(), t.exit_ts.date()) for t in trades]
    # bought on the close of the 26th (the session before the 27th), sold on the close of the 5th
    assert spans[0] == (date(2024, 1, 26), date(2024, 2, 5))
    assert len(spans) == 2 and spans[1][0] == date(2024, 2, 26)       # still open at the end


# --- (a) SE-01 seasonal_index ------------------------------------------------------------

def brute_index(dates, close, forward, min_years, i):
    """Independent loop form of the docstring rule, for bar i."""
    y, first = dates[i].year, min(k for k, d in enumerate(dates) if d.year == dates[i].year)
    by_key = {}
    for j, d in enumerate(dates):
        if d.year < y and j + forward < first:
            by_key.setdefault(cr.season_key(d), []).append((d.year, close[j + forward] / close[j] - 1.0))
    v = {}
    for k, rows in by_key.items():
        if len({yr for yr, _ in rows}) >= min_years:
            r = np.array([x for _, x in rows])
            v[k] = r.mean() * (r > 0).mean()
    scale = max(abs(x) for x in v.values())
    k = cr.season_key(dates[i])
    return v[k] / scale if k in v else np.nan


def test_seasonal_index_matches_the_loop_form_and_uses_earlier_years_only():
    bars = gbm_bars(6 * 365, seed=5, freq="1D")
    dates = [ts.date() for ts in bars.index]
    close = bars["close"].to_numpy()
    idx = cr.seasonal_index(dates, close, 5, 4)
    first_with = min(k for k, d in enumerate(dates) if d.year == dates[0].year + 4)
    assert np.isnan(idx[:first_with]).all()                            # fewer than 4 earlier years
    for i in (first_with, first_with + 40, first_with + 400, len(dates) - 1):
        assert idx[i] == pytest.approx(brute_index(dates, close, 5, 4, i), rel=1e-12)
    assert np.nanmax(np.abs(idx)) <= 1.0 + 1e-12


def test_seasonal_index_key_folds_29_february():
    assert cr.season_key(date(2024, 2, 29)) == cr.season_key(date(2023, 2, 28)) == 228


def test_seasonal_index_enters_below_level_under_the_ma_and_holds_five_bars(monkeypatch):
    bars = gbm_bars(6 * 365, seed=5, freq="1D")
    m = model("seasonal_index")
    ind = dict(m.prepare(bars))
    ind["index"] = np.where(np.arange(len(bars)) == 2000, -0.5, 0.0)
    ind["close"] = np.where(np.arange(len(bars)) == 2000, 1.0, ind["close"])   # below its sma
    from strategies.signals.base import Position
    assert m.decide(2000, ind, Position(), {}).target == 1
    assert m.decide(1999, ind, Position(), {}).target == 0
    held = Position(side=1, entry_index=2001, entry_price=1.0, units=1)
    assert [m.decide(i, ind, held, {}).target for i in range(2001, 2007)] == [1, 1, 1, 1, 0, 0]


# --- (a) SE-05 last_bar_of_month ---------------------------------------------------------

def month_turn_bars(day_closes, start="2024-01-29", feb1_dip=True):
    """Hourly crypto bars; each UTC day moves linearly to its listed close. On 1 Feb the price
    drops through the day (close < open) when ``feb1_dip``."""
    idx = pd.date_range(start, periods=24 * len(day_closes), freq="1h", name="timestamp")
    closes, prev = [], day_closes[0]
    for k, target in enumerate(day_closes):
        closes += list(np.linspace(prev, target, 25)[1:])
        prev = target
    return frame(closes, None, index=idx)


def test_last_bar_of_month_buys_the_first_day_close_after_a_down_day_and_exits_on_day_5():
    # 29 Jan 100, 30 Jan 101, 31 Jan 100 (-0.99%), 1 Feb 99 (down candle), then up
    closes = [100, 101, 100, 99, 100, 101, 102, 103, 104, 105]
    bars = month_turn_bars(closes)
    # ATR2: the fixture has three days before 1 Feb (the default ATR20 needs twenty)
    trades = simulate_orders(model("last_bar_of_month", {"atr_days": 2}), bars, cost=FREE).trades
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_ts == pd.Timestamp("2024-02-01 23:00") and t.entry_fill == pytest.approx(99.0)
    assert t.exit_ts == pd.Timestamp("2024-02-06 00:00")                 # open of the 5th day after
    assert t.exit_fill == pytest.approx(bars.loc[t.exit_ts, "open"])


def test_last_bar_of_month_needs_both_the_down_day_and_the_down_candle():
    up_day = month_turn_bars([100, 100, 100.1, 99, 100, 101, 102, 103, 104, 105])   # 31 Jan +0.1%
    up_candle = month_turn_bars([100, 101, 100, 101, 102, 103, 104, 105, 106, 107])  # 1 Feb closes up
    m = lambda: model("last_bar_of_month", {"atr_days": 2})
    assert not simulate_orders(m(), up_day, cost=FREE).trades
    assert not simulate_orders(m(), up_candle, cost=FREE).trades


def test_last_bar_of_month_stop_is_three_atr20_below_entry(monkeypatch):
    closes = [100, 101, 100, 99, 80, 79, 78, 77, 76, 75]
    bars = month_turn_bars(closes)
    m = model("last_bar_of_month", {"atr_days": 2})
    ind = m.prepare(bars)
    k = bars.index.get_loc(pd.Timestamp("2024-02-01 22:00"))
    atr = ind["atr"][k]                         # ATR2 of the days before 1 Feb
    assert atr == pytest.approx(np.mean([1.0, 1.0]))      # 30 Jan range 1, 31 Jan range 1
    trades = simulate_orders(m, bars, cost=FREE).trades
    stop = 99.0 - 3.0 * atr
    # 2 Feb falls from 99 to 80: the sell stop at 96 fills inside the first bar below it, day 1
    # after entry, long before the day-5 exit
    assert trades[0].exit_fill == pytest.approx(stop)
    assert trades[0].exit_ts.date() == date(2024, 2, 2)


# --- (d) invalid parameters ---------------------------------------------------------------

@pytest.mark.parametrize("name,params", [
    ("seasonal_index", {"forward_days": 6}),
    ("seasonal_index", {"entry_level": 0.3}),
    ("last_bar_of_month", {"stop_atr": 2.0}),
    ("last_bar_of_month", {"move_pct": 0.5}),
    ("day_of_week", {"days": 1}),
    ("day_of_month", {"mid_month": 1}),
])
def test_invalid_parameters(name, params):
    with pytest.raises(ValueError):
        create(name, params, "binance", SIGNAL_REGISTRY[name].timeframes[0])


def test_timeframes_and_venues():
    with pytest.raises(ValueError):
        create("day_of_week", {}, "binance", "1h")
    with pytest.raises(ValueError):
        create("last_bar_of_month", {}, "binance", "1d")
    with pytest.raises(ValueError):
        create("last_bar_of_month", {}, "zerodha", "1d")
    create("day_of_week", {}, "us_futures", "1d")
    create("last_bar_of_month", {}, "us_futures", "1h")


def test_grids_are_single_defaults():
    assert [len(grid(SIGNAL_REGISTRY[n])) for n in CALENDAR16_IDS] == [1, 1, 1, 1]


# --- (b)/(f) causality --------------------------------------------------------------------

def test_seasonal_index_causality():
    fresh = lambda: create("seasonal_index", {}, "binance", "1d")
    bars = gbm_bars(7 * 365, seed=1, freq="1D")
    cut = 6 * 365 + 100
    full = decision_trace(fresh(), bars)
    np.testing.assert_array_equal(decision_trace(fresh(), bars.iloc[:cut]), full[:cut])
    altered = bars.copy()
    altered.iloc[cut:] = altered.iloc[cut:] * 3.0
    np.testing.assert_array_equal(decision_trace(fresh(), altered)[:cut], full[:cut])
    ind, partial = fresh().prepare(bars), fresh().prepare(bars.iloc[:cut])
    for key in ind:
        np.testing.assert_allclose(partial[key], ind[key][:cut], rtol=1e-12, atol=1e-9, equal_nan=True)
    assert (full[:cut] == 1).any(), "the trace must contain entries"
    from validation.manifest import record_pass
    record_pass("seasonal_index")


def engine_trace(m, bars, upto):
    eng = OrderEngine(m, bars, cost=resolve_cost_profile("binance"))
    seen = []
    for i in range(upto):
        eng.step(i)
        seen.append((list(eng.pending), float(eng.equity[i]), eng.units))
    return seen


@pytest.mark.parametrize("name,freq,n,cut", [("day_of_week", "1D", 400, 300),
                                             ("day_of_month", "1D", 400, 300),
                                             ("last_bar_of_month", "1h", 24 * 400, 24 * 300)])
def test_order_model_causality(name, freq, n, cut):
    bars = gbm_bars(n, seed=4, freq=freq)
    bars.attrs["tick_size"] = 0.01
    future = bars.copy()
    rng = np.random.default_rng(9)
    future.iloc[cut:, :4] = future.iloc[cut:, :4].to_numpy() * rng.uniform(0.5, 2.0, (n - cut, 1))
    base = engine_trace(model(name), bars, cut)
    assert base == engine_trace(model(name), future, cut)
    assert base == engine_trace(model(name), bars.iloc[:cut + 30].copy(), cut)
    assert any(p for p, _, _ in base), "the trace must contain orders"
    from validation.manifest import record_pass
    record_pass(name)


def test_last_bar_of_month_trades_on_synthetic_data():
    result = simulate_orders(model("last_bar_of_month"), gbm_bars(24 * 900, seed=4, freq="1h"),
                             cost=resolve_cost_profile("binance"))
    assert result.trades
    assert result.equity.iloc[-1] - result.initial == pytest.approx(sum(t.net_pnl for t in result.trades), abs=1e-6)
    for t in result.trades:
        assert t.entry_ts.hour == 23 and t.entry_ts.day <= 4


# --- (c) parity (target model only) -------------------------------------------------------

def test_seasonal_index_parity():
    bars = gbm_bars(8 * 365, seed=3, freq="1D")
    built = lambda: create("seasonal_index", {}, "binance", "1d")
    start = bars.index[SIGNAL_REGISTRY["seasonal_index"].warmup_days + 10]
    a = run_model(built(), bars, engine="reference", trade_start=start)
    b = run_model(built(), bars, engine="backtrader", trade_start=start)
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert b.final == pytest.approx(a.final, rel=1e-6)
    assert a.trades, "parity must compare real trades"


# --- AT-16.1 / AT-16.2 --------------------------------------------------------------------

def test_at_16_1_built_ids_carry_catalogue_ids():
    expected = {"seasonal_index": "SE-01", "day_of_week": "SE-02", "day_of_month": "SE-04",
                "last_bar_of_month": "SE-05"}
    assert {n: SIGNAL_REGISTRY[n].catalogue_id for n in CALENDAR16_IDS} == expected


def test_at_16_2_unbuilt_ids_are_absent():
    for unbuilt in ("day_of_month_mid", "seasonal_index_bond", "k_data_time_line", "january_effect"):
        assert unbuilt not in SIGNAL_REGISTRY
