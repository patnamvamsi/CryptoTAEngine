"""us_equity venue: NYSE calendar, sessions, SQL bar labelling, split inference, wiring."""
from datetime import date, datetime

import pandas as pd
import pytest

from data import us_market as us
from data.coverage import build_session_report
from execution_sim.costs import resolve_cost_profile
from market.bars import BarRequest, _expected_bars
from market.timebase import PERIODS_PER_YEAR, bars_per_day
from strategies.signals.registry import EXCHANGE_TIMEFRAMES, SIGNAL_REGISTRY, create


@pytest.mark.parametrize("year,days", [(2019, 252), (2020, 253), (2021, 252), (2022, 251), (2023, 250), (2024, 252)])
def test_nyse_trading_days_per_year(year, days):
    d, n = date(year, 1, 1), 0
    while d.year == year:
        n += us.is_trading_day(d)
        d = d.fromordinal(d.toordinal() + 1)
    assert n == days


def test_holiday_rules():
    h = us.nyse_holidays(2024)
    assert {date(2024, 1, 15), date(2024, 3, 29), date(2024, 6, 19), date(2024, 11, 28)} <= h
    assert date(2021, 12, 24) in us.nyse_holidays(2021)          # Christmas on Saturday
    assert date(2021, 12, 31) not in us.nyse_holidays(2021)      # New Year on Saturday: not observed
    assert date(2021, 6, 18) not in us.nyse_holidays(2021)       # Juneteenth starts in 2022
    assert date(2001, 9, 12) in us.nyse_holidays(2001)
    assert date(2025, 1, 9) in us.nyse_holidays(2025)


def test_early_closes_and_session_bounds_follow_dst():
    assert us.is_early_close(date(2024, 7, 3)) and us.is_early_close(date(2024, 11, 29))
    assert us.is_early_close(date(2024, 12, 24)) and not us.is_early_close(date(2024, 12, 23))
    assert us.session_bounds_utc(date(2024, 7, 1)) == (datetime(2024, 7, 1, 13, 30), datetime(2024, 7, 1, 20, 0))
    assert us.session_bounds_utc(date(2024, 1, 2)) == (datetime(2024, 1, 2, 14, 30), datetime(2024, 1, 2, 21, 0))
    assert us.session_bounds_utc(date(2024, 11, 29))[1] == datetime(2024, 11, 29, 18, 0)


def test_expected_bars_count_sessions_and_prorate_early_closes():
    week = (datetime(2024, 7, 1), datetime(2024, 7, 8))          # Mon-Fri, 4 July closed, 3 July early
    assert us.expected_bars("1d", *week) == 4
    assert us.expected_bars("1h", *week) == 7 * 3 + 4            # early close: 09:30-13:00 = 4 buckets
    assert us.expected_bars("1m", *week) == 390 * 3 + 210
    assert _expected_bars(BarRequest("us_equity", "AAPL", "1d", *week)) == 4
    assert len(us.sessions(datetime(2024, 1, 1), datetime(2024, 12, 31, 23))) == 252


def test_bars_sql_is_regular_hours_and_session_anchored():
    sql = us.bars_sql("1h")
    assert "TIME '09:30'" in sql and "TIME '16:00'" in sql and "2000-01-03 09:30:00" in sql
    assert "lt::date" in us.bars_sql("1d") and "GROUP BY" not in us.bars_sql("1m")
    with pytest.raises(ValueError):
        us.bars_sql("2h")


def test_frame_labels_in_utc_and_drops_forming_buckets():
    rows = [(datetime(2024, 7, 1, 9, 30), 1, 2, 0.5, 1.5, 10, 60),
            (datetime(2024, 7, 1, 15, 30), 1, 2, 0.5, 1.5, 10, 30),
            (datetime(2024, 1, 2, 9, 30), 1, 2, 0.5, 1.5, 10, 60)]
    f = us.frame_from_rows(rows, "1h")
    assert list(f.index) == [pd.Timestamp("2024-07-01 13:30"), pd.Timestamp("2024-07-01 19:30"),
                             pd.Timestamp("2024-01-02 14:30")]
    cut = us.frame_from_rows(rows[:2], "1h", end=datetime(2024, 7, 1, 19, 45))
    assert len(cut) == 1                                           # 15:30 bucket ends at 20:00 UTC
    daily = us.frame_from_rows([(date(2024, 7, 1), 1, 2, 0.5, 1.5, 10, 390)], "1d")
    assert daily.index[0] == pd.Timestamp("2024-07-01")
    assert us.frame_from_rows([(date(2024, 7, 1), 1, 2, 0.5, 1.5, 10, 390)], "1d",
                              end=datetime(2024, 7, 1, 18)).empty


def test_probable_splits_both_directions_and_ignores_ordinary_gaps():
    idx = pd.date_range("2020-08-26", periods=5, freq="B")
    daily = pd.DataFrame({"open": [500, 502, 499, 127, 128], "close": [501, 500, 499.5, 128, 129]}, index=idx)
    found = us.probable_splits(daily)
    assert [(x["kind"], x["ratio"]) for x in found] == [("split", 4)]
    rev = pd.DataFrame({"open": [1.0, 1.0, 10.2], "close": [1.0, 1.02, 10.0]}, index=idx[:3])
    assert us.probable_splits(rev)[0]["kind"] == "reverse_split"
    calm = pd.DataFrame({"open": [100, 92, 101], "close": [100, 95, 100]}, index=idx[:3])
    assert us.probable_splits(calm) == []


def test_session_coverage_report():
    ok = build_session_report(table_name="us_equity_ohlcv", exchange="us_equity", symbol="AAPL",
                              start=datetime(2024, 1, 1), end=datetime(2024, 2, 1), symbol_exists=True,
                              actual_sessions=21, expected_sessions=21)
    assert ok.ok and ok.table_name == "us_equity_ohlcv[AAPL]"
    assert not build_session_report(table_name="t", exchange="us_equity", symbol="X", start=datetime(2024, 1, 1),
                                    end=datetime(2024, 2, 1), symbol_exists=False, actual_sessions=0,
                                    expected_sessions=21).ok


def test_venue_wiring():
    assert bars_per_day("us_equity", "1h") == 7 and PERIODS_PER_YEAR["us_equity"] == 252
    assert EXCHANGE_TIMEFRAMES["us_equity"] == ("1h", "4h", "1d")
    profile = resolve_cost_profile("us_equity")
    assert profile.key == "us_equity:cash" and (profile.commission_bps, profile.slippage_bps) == (1, 5)
    assert "us_equity" in SIGNAL_REGISTRY["keltner_trend"].venue_fit
    assert create("keltner_trend", None, "us_equity", "1d") is not None
    pairs = [m for m in SIGNAL_REGISTRY.values() if m.legs == 2 or not m.long_only]
    assert pairs and all("us_equity" not in m.venue_fit for m in pairs)
    order_level = [m for m in SIGNAL_REGISTRY.values() if m.venue_fit == ("binance",) and m.legs == 1]
    assert order_level
    with pytest.raises(ValueError):
        create(order_level[0].id, None, "us_equity", "1d")


def test_symbol_validation():
    assert us.norm_symbol(" brk.b ") == "BRK.B"
    for bad in ("", "AAPL;DROP", "x" * 21):
        with pytest.raises(ValueError):
            us.norm_symbol(bad)


# ---------------------------------------------------------------- corporate-action adjustment

def _daily(closes, start="2020-08-26"):
    idx = pd.DatetimeIndex([d for d in pd.bdate_range(start, periods=len(closes))], name="timestamp")
    return pd.DataFrame({"open": closes, "high": closes, "low": closes, "close": closes,
                         "volume": [100.0] * len(closes)}, index=idx)


def test_split_back_adjusts_prices_and_volume_before_ex_date():
    # AAPL 4:1 on 2020-08-31 (Mon): raw closes 500 -> 125
    df = _daily([496.0, 500.0, 499.0, 125.0, 126.0])          # Wed..Tue, ex-date is the 4th bar
    adj, applied = us.adjust_for_actions(df, [(date(2020, 8, 31), "split", 4.0, None)], datetime(2020, 9, 1))
    assert applied == [{"ex_date": "2020-08-31", "action": "split", "ratio": 4.0}]
    assert adj["close"].tolist() == [124.0, 125.0, 124.75, 125.0, 126.0]
    assert adj["volume"].tolist() == [400.0, 400.0, 400.0, 100.0, 100.0]
    assert us.probable_splits(df) and not us.probable_splits(adj)


def test_actions_after_anchor_do_not_rescale_prices():
    df = _daily([100.0, 101.0, 102.0])
    adj, applied = us.adjust_for_actions(df, [(date(2030, 1, 2), "split", 2.0, None)], df.index[-1])
    assert applied == [] and adj["close"].tolist() == [100.0, 101.0, 102.0]


def test_dividend_factor_uses_prior_close_and_later_split_units():
    df = _daily([100.0, 100.0, 99.0, 99.5])
    ex = df.index[2].date()
    # $1.00 cash in anchor units, reported by Yahoo as $0.50 after a later 2:1 split
    acts = [(ex, "dividend", None, 0.5), (date(2031, 1, 2), "split", 2.0, None)]
    adj, applied = us.adjust_for_actions(df, acts, df.index[-1])
    assert applied[0]["factor"] == 0.99
    assert adj["close"].round(6).tolist() == [99.0, 99.0, 99.0, 99.5]
    # total return across the ex-date: hold 100 -> 99 + 1 cash = 0%
    assert adj["close"].iloc[2] / adj["close"].iloc[1] == 1.0


def test_dividends_can_be_left_out_and_bad_records_are_ignored():
    df = _daily([10.0, 10.0, 10.0])
    ex = df.index[1].date()
    adj, applied = us.adjust_for_actions(df, [(ex, "dividend", None, 0.2)], df.index[-1], dividends=False)
    assert applied == [] and adj["close"].tolist() == [10.0, 10.0, 10.0]
    adj, applied = us.adjust_for_actions(df, [(ex, "dividend", None, 25.0)], df.index[-1])
    assert applied == [] and adj["close"].tolist() == [10.0, 10.0, 10.0]


def test_intraday_bars_adjust_by_session_date():
    idx = pd.DatetimeIndex(["2020-08-28 19:30", "2020-08-28 20:30", "2020-08-31 13:30"], name="timestamp")
    df = pd.DataFrame({"open": [500.0, 500.0, 127.0], "high": [500.0] * 2 + [127.0], "low": [500.0] * 2 + [127.0],
                       "close": [500.0, 499.0, 127.0], "volume": [1.0, 1.0, 1.0]}, index=idx)
    adj, _ = us.adjust_for_actions(df, [(date(2020, 8, 31), "split", 4.0, None)], datetime(2020, 8, 31, 20))
    assert adj["close"].tolist() == [125.0, 124.75, 127.0]



def _fake_fetch(splits, closes):
    """splits: [(ex_date, ratio)]; closes: {(ex_date, 'before'|'after'): close or None}."""
    def fetch(sql, params):
        if sql == us.GAP_FILL_SPLITS_SQL:
            return [(pd.Timestamp(ex).date(), r) for ex, r in splits]
        ex = next(e for e, _ in splits if abs((params["a"] - pd.Timestamp(e).tz_localize(us.NY)).days) <= 14)
        side = "before" if params["b"] <= pd.Timestamp(ex).tz_localize(us.NY) else "after"
        c = closes.get((ex, side))
        return [(c,)] if c is not None else []
    return fetch


def test_gap_fill_counts_a_split_only_where_the_gap_fill_source_shows_no_jump():
    # VUG 6:1 2026-04-21 is raw in h0d4r1 (jumps 491 -> 82); MLI 2:1 2026-07-01 is adjusted (smooth)
    fetch = _fake_fetch([("2026-04-21", 6.0), ("2026-07-01", 2.0), ("2026-09-01", 3.0)],
                        {("2026-04-21", "before"): 491.4, ("2026-04-21", "after"): 82.0,
                         ("2026-07-01", "before"): 61.1, ("2026-07-01", "after"): 57.5,
                         ("2026-09-01", "before"): 50.0})          # no bar after: does not count
    assert us.gap_fill_adjusted_splits(fetch, "X", "2026-01-01") == [(date(2026, 7, 1), 2.0)]


def test_gap_fill_splits_are_inlined_and_only_scale_earlier_gap_fill_sessions():
    sql = us.raw_minutes_sql([(date(2026, 7, 1), 2.0)])
    assert "(DATE '2026-07-01', 2.0::float8)" in sql and "s.ex_date > d" in sql
    assert "VALUES" not in us.raw_minutes_sql()            # no splits: prices kept as they are
    assert us.bars_sql("1d", [(date(2026, 7, 1), 2.0)]).count("2026-07-01") == 1
    with pytest.raises(ValueError):
        us.raw_minutes_sql([(date(2026, 7, 1), float("nan"))])
