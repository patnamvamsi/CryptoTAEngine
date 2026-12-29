"""US index futures venue: trade dates, roll detection and adjustment, futures account."""
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from data import us_futures as uf
from execution_sim.costs import PreflightError, resolve_cost_profile
from execution_sim.simulate import run_model
from market.timebase import bars_per_day
from tests.helpers.models import Scripted

NY = uf.NY


def _utc(local: str) -> datetime:
    """Naive UTC from a New York wall-clock string."""
    return pd.Timestamp(local).tz_localize(NY).tz_convert("UTC").tz_localize(None).to_pydatetime()


# ---------------------------------------------------------------- calendar

def test_trade_date_sunday_evening_and_friday_close():
    assert uf.trade_date(_utc("2024-03-10 18:00")) == date(2024, 3, 11)      # Sunday open -> Monday
    assert uf.trade_date(_utc("2024-03-08 16:59")) == date(2024, 3, 8)
    assert uf.trade_date(_utc("2024-03-11 17:59")) == date(2024, 3, 11)


def test_holiday_session_joins_next_trading_day():
    # MLK day 2024-01-15: Sunday-evening and Monday minutes belong to Tuesday
    assert uf.trade_date(_utc("2024-01-14 18:00")) == date(2024, 1, 16)
    assert uf.trade_date(_utc("2024-01-15 12:00")) == date(2024, 1, 16)


def test_sessions_and_expected_bars():
    days = uf.sessions(datetime(2024, 3, 4), datetime(2024, 3, 8, 23))
    assert days == [date(2024, 3, d) for d in range(4, 9)]
    assert uf.expected_bars("1h", datetime(2024, 3, 4), datetime(2024, 3, 9)) == 5 * 23
    assert bars_per_day("us_futures", "1d") == 1 and bars_per_day("us_futures", "1h") == 23


def test_quarterly_expiries_are_third_fridays():
    assert uf.quarterly_expiries(date(2024, 1, 1), date(2024, 12, 31)) == [
        date(2024, 3, 15), date(2024, 6, 21), date(2024, 9, 20), date(2024, 12, 20)]


def test_specs_micros_are_default_and_trade_mini_prices():
    assert uf.DEFAULT_SYMBOLS == ("MES", "MNQ")
    assert uf.spec_for("mes").data_root == "ES" and uf.spec_for("MES").multiplier == 5
    assert uf.spec_for("NQ").tick_value == 5.0
    with pytest.raises(ValueError):
        uf.spec_for("GC")


# ---------------------------------------------------------------- adjustment

def test_segment_factors_multiply_later_ratios():
    assert uf.segment_factors([1.01, 1.02]) == pytest.approx([1.0302, 1.02, 1.0])
    assert uf.segment_factors([]) == [1.0]


def test_daily_bucket_straddling_a_roll_joins_adjusted_parts():
    # trade date 2019-06-14: old contract until 00:00 UTC (20:00 ET Thu), then new (+0.2%)
    rows = [  # bucket, seg, open, high, low, close, volume, n, t0
        (date(2019, 6, 13), 0, 2890.0, 2900.0, 2885.0, 2894.5, 100, 1, None),
        (date(2019, 6, 14), 0, 2894.0, 2896.0, 2890.0, 2891.0, 10, 1, None),
        (date(2019, 6, 14), 1, 2895.0, 2899.0, 2880.0, 2886.0, 90, 1, None),
    ]
    out = uf.frame_from_rows(rows, "1d", ratios=[1.002])
    d13, d14 = out.loc["2019-06-13"], out.loc["2019-06-14"]
    assert d13["close"] == pytest.approx(2894.5 * 1.002)          # earlier bar scaled by the roll
    assert d14["open"] == pytest.approx(2894.0 * 1.002) and d14["close"] == 2886.0
    assert d14["high"] == pytest.approx(2896.0 * 1.002) and d14["low"] == 2880.0 and d14["volume"] == 100


def test_roll_ratio_is_new_over_old():
    roll = uf.Roll(date(2024, 3, 15), datetime(2024, 3, 11), 61.9, 1.21, 1.24, 20.0, date(2024, 3, 11))
    assert roll.ratio == pytest.approx(1.0121)


def test_daily_bucket_on_holiday_joins_next_trading_day():
    rows = [(date(2024, 1, 15), 0, 100.0, 101.0, 99.0, 100.5, 5, 1, None),
            (date(2024, 1, 16), 0, 100.5, 103.0, 100.0, 102.0, 7, 1, None)]
    out = uf.frame_from_rows(rows, "1d")
    assert list(out.index) == [pd.Timestamp("2024-01-16")]
    assert out.iloc[0]["open"] == 100.0 and out.iloc[0]["high"] == 103.0 and out.iloc[0]["volume"] == 12


def test_bars_sql_buckets_by_trade_date_and_segment():
    sql = uf.bars_sql("1d")
    assert "INTERVAL '6 hours'" in sql and "width_bucket(time, CAST(:rolls AS timestamptz[]))" in sql
    assert "TIMESTAMP '2000-01-02 18:00:00'" in uf.bars_sql("4h")


# ---------------------------------------------------------------- roll detection

def _market(roll_at: datetime, gap: float, expiry: date, seed: int = 1):
    """Minute futures and ETF series over the detection window; the future trades at
    10 x ETF + carry, jumping by ``gap`` points at ``roll_at``."""
    a, b = uf.window_for(expiry)
    idx = pd.date_range(a, b, freq="1min")
    local = idx.tz_localize("UTC").tz_convert(NY)
    t = local.hour * 60 + local.minute
    globex = ~(((local.weekday == 4) & (t >= 17 * 60)) | (local.weekday == 5) |
               ((local.weekday == 6) & (t < 18 * 60)) | (t >= 17 * 60) & (t < 18 * 60))
    rth = (t >= 570) & (t < 960) & (local.weekday < 5)
    rng = np.random.default_rng(seed)
    etf = 500.0 * np.exp(np.cumsum(rng.normal(0, 0.0002, len(idx))))
    fut = 10.0 * etf + 5.0 + np.where(idx >= roll_at, gap, 0.0)
    f = pd.DataFrame({"open": fut, "close": fut}, index=idx)[np.asarray(globex)]
    f["open"] = f["close"]          # minute opens equal closes except across a gap
    f.loc[f.index >= roll_at, "open"] = f["close"]
    first_new = f.index[f.index >= roll_at][0]
    e = pd.Series(etf, index=idx)[np.asarray(rth)]
    return f, e, first_new


@pytest.mark.parametrize("when", ["sunday_open", "utc_midnight"])
def test_detect_roll_finds_time_and_gap(when):
    expiry = date(2024, 3, 15)
    roll_at = _utc("2024-03-10 18:00") if when == "sunday_open" else datetime(2024, 3, 8, 0, 0)
    fut, etf, first_new = _market(roll_at, 60.0, expiry)
    roll = uf.detect_roll(expiry, fut, etf, {})
    assert roll is not None and roll.time == first_new
    assert roll.gap == pytest.approx(60.0, abs=1.0)
    assert roll.confidence > 3


def test_detect_roll_finds_a_mid_session_switch():
    # Yahoo's series switched NQ contracts at about 11:00 ET on the Monday of expiry week
    expiry = date(2024, 3, 15)
    roll_at = _utc("2024-03-11 11:07")
    fut, etf, first_new = _market(roll_at, 60.0, expiry)
    roll = uf.detect_roll(expiry, fut, etf, {})
    assert roll is not None and roll.time == first_new
    assert roll.gap == pytest.approx(60.0, abs=1.0)
    assert roll.roll_day == date(2024, 3, 11)


def test_detect_roll_removes_etf_dividend():
    expiry = date(2024, 3, 15)
    roll_at = _utc("2024-03-10 18:00")
    fut, etf, _ = _market(roll_at, 40.0, expiry)
    ex = date(2024, 3, 11)
    etf_div = etf.copy()
    etf_div[etf_div.index >= _utc("2024-03-11 09:30")] -= 2.0   # ETF drops by a $2 dividend on Monday
    fut_div = fut.copy()
    roll = uf.detect_roll(expiry, fut_div, etf_div, {ex: 2.0})
    assert roll.gap == pytest.approx(40.0, abs=2.0)


# ---------------------------------------------------------------- terms

def test_roll_flags_mark_the_bar_holding_the_roll():
    idx = pd.DatetimeIndex(["2024-03-07", "2024-03-08", "2024-03-11", "2024-03-12"])
    terms = uf.FuturesTerms(uf.spec_for("MES"), rolls=(_utc("2024-03-10 18:00"), datetime(2024, 3, 8, 0, 0)))
    flags = terms.roll_flags(idx, timedelta(days=1))
    assert flags.tolist() == [False, True, True, False]


def test_daily_rates_forward_fill_percent_to_fraction():
    terms = uf.FuturesTerms(uf.spec_for("MES"), rates=((date(2024, 3, 7), 5.0), (date(2024, 3, 11), 4.0)))
    idx = pd.DatetimeIndex(["2024-03-07", "2024-03-08", "2024-03-11"])
    assert terms.daily_rates(idx).tolist() == pytest.approx([0.05, 0.05, 0.04])


# ---------------------------------------------------------------- account

def _bars(prices, start="2024-03-04", rolls=(), rates=(), symbol="MES", leverage=1.0):
    idx = pd.bdate_range(start, periods=len(prices))
    p = np.asarray(prices, dtype="float64")
    bars = pd.DataFrame({"open": p, "high": p, "low": p, "close": p, "volume": 1.0}, index=idx)
    bars.attrs["futures"] = uf.FuturesTerms(uf.spec_for(symbol), rolls=tuple(rolls), rates=tuple(rates),
                                            leverage=leverage)
    return bars


def _cost(scale=1.0):
    return resolve_cost_profile("us_futures", overrides={"contract_cost_scale": scale})


def test_cost_profile_is_per_contract():
    cost = resolve_cost_profile("us_futures")
    assert cost.key == "us_futures:futures" and cost.per_contract and cost.charged
    assert cost.commission_bps == 0 and cost.funding_bps_per_day == 0
    assert not _cost(0.0).charged


def test_long_pnl_is_points_times_multiplier_minus_contract_costs():
    bars = _bars([5000, 5000, 5100, 5100, 5100])
    model = Scripted([1, 1, 0, 0, 0], exchange="us_futures")
    run = run_model(model, bars, initial=60_000.0, cost=_cost())
    trade = run.trades[0]
    spec = uf.spec_for("MES")
    contracts = 2      # 60k / (5000.5 x 5) -> 2
    assert trade.qty == contracts * spec.multiplier
    # entry at bar 1 open 5000 + 2 ticks (daily bars open overnight), exit at bar 2's... bar 3 open
    entry = 5000 + 2 * spec.tick
    exit_ = 5100 - 2 * spec.tick
    expected = contracts * spec.multiplier * (exit_ - entry) - 2 * contracts * spec.commission
    assert trade.net_pnl == pytest.approx(expected)
    assert run.diagnostics["futures"]["contract"] == "MES"


def test_short_futures_need_no_funding_and_profit_from_falls():
    bars = _bars([5000, 5000, 4900, 4900, 4900])
    model = Scripted([-1, -1, 0, 0, 0], exchange="us_futures")
    model.long_only = False
    run = run_model(model, bars, initial=60_000.0, cost=_cost())
    assert run.trades[0].side == -1 and run.trades[0].net_pnl > 0


def test_roll_carried_costs_one_extra_round_trip():
    bars = _bars([5000] * 6)
    roll_bar = bars.index[3]
    model = Scripted([1, 1, 1, 1, 0, 0], exchange="us_futures")
    no_roll = run_model(model, bars, initial=60_000.0, cost=_cost())
    bars_r = _bars([5000] * 6, rolls=(roll_bar.to_pydatetime(),))
    rolled = run_model(Scripted([1, 1, 1, 1, 0, 0], exchange="us_futures"), bars_r, initial=60_000.0, cost=_cost())
    spec = uf.spec_for("MES")
    per_contract = 2 * spec.commission + 2 * spec.tick_value
    assert no_roll.trades[0].net_pnl - rolled.trades[0].net_pnl == pytest.approx(2 * per_contract)
    assert rolled.trades[0].funding == pytest.approx(2 * per_contract)
    assert rolled.diagnostics["futures"]["rolls_carried"] == 1


def test_interest_credited_on_equity_when_flat():
    bars = _bars([5000] * 6, rates=((date(2024, 3, 1), 5.0),))
    run = run_model(Scripted([0] * 6, exchange="us_futures"), bars, initial=100_000.0, cost=_cost())
    days = (bars.index[-1] - bars.index[0]).days
    assert run.final == pytest.approx(100_000.0 * (1 + 0.05 / 365) ** days, rel=1e-6)
    assert run.diagnostics["futures"]["interest"] > 0


def test_capital_below_one_contract_skips_entries():
    bars = _bars([5000] * 5)
    run = run_model(Scripted([1, 1, 1, 0, 0], exchange="us_futures"), bars, initial=10_000.0, cost=_cost())
    assert not run.trades
    assert run.diagnostics["futures"]["entries_below_one_contract"] >= 1


def test_margin_call_liquidates_at_next_open():
    # 2x leverage and a 60% crash: equity falls below maintenance margin and is liquidated
    bars = _bars([5000, 5000, 5000, 2000, 1900, 1800, 1800], leverage=2.0)
    model = Scripted([1, 1, 1, 1, 1, 1, 0], exchange="us_futures")
    run = run_model(model, bars, initial=60_000.0, cost=_cost())
    assert run.diagnostics["futures"]["margin_calls"] == 1
    assert run.trades and run.trades[0].exit_ts == bars.index[4]


def test_futures_bars_without_terms_are_refused():
    bars = _bars([5000] * 4)
    bars.attrs.pop("futures")
    with pytest.raises(PreflightError):
        run_model(Scripted([1, 1, 0, 0], exchange="us_futures"), bars, initial=60_000.0, cost=_cost())


def test_benchmark_with_interest_adds_accrual():
    from validation.benchmark import with_interest
    idx = pd.DatetimeIndex(["2024-03-07", "2024-03-08", "2024-03-11"])
    daily = pd.Series([0.0, 0.01, 0.0], index=idx)
    terms = uf.FuturesTerms(uf.spec_for("MES"), rates=((date(2024, 3, 1), 3.65),))
    out = with_interest(daily, terms)
    assert out.iloc[1] == pytest.approx(1.01 * (1 + 0.0365 / 365) - 1)
    assert out.iloc[2] == pytest.approx((1 + 0.0365 * 3 / 365) - 1)


def test_registry_offers_single_series_strategies_on_daily_futures():
    from strategies.signals.registry import EXCHANGE_TIMEFRAMES, SIGNAL_REGISTRY, STRICT_VENUES
    assert EXCHANGE_TIMEFRAMES["us_futures"] == ("1h", "4h", "1d") and "us_futures" in STRICT_VENUES
    fits = [m for m in SIGNAL_REGISTRY.values() if "us_futures" in m.venue_fit]
    assert fits and all(m.legs == 1 and m.window_unit == "days" for m in fits)


def test_sizing_counts_whole_contracts():
    from validation.profiles import Profile, baseline_settings
    from validation.sizing import size_from_stats
    profile = Profile(id="t", name="t", settings=baseline_settings(), status="baseline", created_by="test")
    out = size_from_stats(p=0.5, W=0.04, L=0.02, L_max=0.05, mdd_p95=0.2, equity=100_000.0, price=6000.0,
                          profile=profile, exchange="us_futures", n_trades=40, multiplier=5.0)
    assert out["qty"] == float(int(out["notional"] / (6000.0 * 5.0))) and out["qty_unit"] == "contracts"


# ------------------------------------------------------------------ intraday days (2026-12-24)

def test_trade_date_index_groups_sunday_evening_with_monday():
    from market.daily import day_labels
    # Fri 2024-03-08 20:00 UTC (15:00 ET), Sun 22:00 UTC (18:00 EDT open), Mon 14:00 UTC, Mon 22:00 UTC
    index = pd.DatetimeIndex(["2024-03-08 20:00", "2024-03-10 22:00", "2024-03-11 14:00", "2024-03-11 22:00"])
    days = day_labels(index, "us_futures")
    assert list(days.strftime("%Y-%m-%d")) == ["2024-03-08", "2024-03-11", "2024-03-11", "2024-03-12"]
    assert list(day_labels(index).strftime("%Y-%m-%d")) == ["2024-03-08", "2024-03-10", "2024-03-11", "2024-03-11"]


def test_trade_date_index_skips_holiday_into_next_session():
    from market.daily import day_labels
    # Good Friday 2024-03-29: Thursday-evening minutes join Monday 2024-04-01
    days = day_labels(pd.DatetimeIndex(["2024-03-28 23:00"]), "us_futures")
    assert days[0] == pd.Timestamp("2024-04-01")


def test_daily_returns_of_hourly_futures_equity_use_sessions():
    from market.daily import daily_returns
    index = pd.date_range("2024-03-10 22:00", periods=46, freq="h")   # Sun open .. two sessions
    index = index[[uf.trade_date(t).weekday() < 5 for t in index]]
    equity = pd.Series(100.0, index=index)
    out = daily_returns(equity, 100.0, "us_futures")
    assert all(d.weekday() < 5 for d in out.index) and len(out) == len(set(uf.trade_date(t) for t in index))


def test_period_edge_is_session_open():
    from market.daily import period_edge
    # Monday 2024-03-11 starts Sunday 18:00 EDT = 22:00 UTC; other venues unchanged
    assert period_edge(pd.Timestamp("2024-03-11"), "us_futures") == pd.Timestamp("2024-03-10 22:00")
    assert period_edge(pd.Timestamp("2024-01-08"), "us_futures") == pd.Timestamp("2024-01-07 23:00")
    assert period_edge(pd.Timestamp("2024-03-11"), "binance") == pd.Timestamp("2024-03-11")
    # a weekend date starts the next session
    assert period_edge(pd.Timestamp("2024-03-09"), "us_futures") == pd.Timestamp("2024-03-10 22:00")


def test_intraday_frame_labels_real_open_and_merges_fall_back_hour():
    t = datetime(2024, 3, 11, 10, 0)                                 # 10:00 local bucket
    rows = [(t, 0, 100.0, 101.0, 99.0, 100.5, 10.0, 60, None),
            (datetime(2024, 11, 3, 1, 0), 0, 50.0, 51.0, 49.0, 50.5, 5.0, 120, None)]
    f = uf.frame_from_rows(rows, "1h")
    assert list(f.index) == [pd.Timestamp("2024-03-11 14:00"), pd.Timestamp("2024-11-03 05:00")]


def test_session_end_on_futures_is_trade_date_boundary():
    from execution_sim.session import daily_session_end
    index = pd.DatetimeIndex(["2024-03-11 19:00", "2024-03-11 20:00", "2024-03-11 22:00", "2024-03-12 01:00"])
    assert list(daily_session_end(index, "us_futures")) == [False, True, False, False]
    assert list(daily_session_end(index)) == [False, False, True, False]


def test_daily_rates_on_hourly_bars():
    terms = uf.FuturesTerms(spec=uf.SPECS["MES"], rates=((date(2024, 3, 8), 5.0), (date(2024, 3, 11), 4.0)))
    index = pd.DatetimeIndex(["2024-03-08 14:00", "2024-03-08 15:00", "2024-03-10 22:00", "2024-03-11 14:00"])
    assert list(terms.daily_rates(index)) == [0.05, 0.05, 0.05, 0.04]
