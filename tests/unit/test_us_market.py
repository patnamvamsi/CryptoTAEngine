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
