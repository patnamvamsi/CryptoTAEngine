from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from core.exceptions import DataFetchError
from data.coverage import expected_nse_days
from data.providers import index_provider
from market import bars as bars_module
from market.bars import BarRequest, load_bars, normalise
from market.daily import daily_equity, daily_returns, to_daily
from market.timebase import bars_per_day, days_to_bars
from tests.helpers.synth import bars_from_closes


@pytest.fixture(autouse=True)
def _fresh_cache():
    bars_module.clear_cache()
    yield
    bars_module.clear_cache()


class FakeProvider:
    def __init__(self, frame):
        self.frame, self.calls = frame, []

    def fetch_ohlcv(self, **kwargs):
        self.calls.append(kwargs)
        return self.frame.copy()


def _row(ts, price, volume=1.0):
    return {"timestamp": pd.Timestamp(ts), "open": price, "high": price, "low": price,
            "close": price, "volume": volume, "trades": 3}


def test_at_02_1_days_to_bars():
    assert [days_to_bars(200, "binance", tf) for tf in ("1h", "4h", "1d")] == [4800, 1200, 200]


def test_at_02_2_minimum_one_bar():
    assert days_to_bars(0.01, "binance", "1d") == 1


def test_at_02_3_unsupported_timeframe():
    with pytest.raises(ValueError):
        days_to_bars(1, "zerodha", "4h")
    with pytest.raises(ValueError):
        bars_per_day("nyse", "1d")


def test_at_02_4_load_bars_cleans_and_bounds():
    frame = pd.DataFrame([
        _row("2020-01-01 02:00", 12.0),
        _row("2020-01-01 00:00", 10.0),
        _row("2020-01-01 00:00", 11.0),
        _row("2020-01-01 01:00", np.nan),
        _row("2020-01-01 03:00", 13.0),
    ]).set_index("timestamp")
    provider = FakeProvider(frame)
    req = BarRequest("binance", "BTCUSDT", "1h", datetime(2020, 1, 1), datetime(2020, 1, 1, 3))
    out = load_bars(req, provider)
    assert list(out.columns) == ["open", "high", "low", "close", "volume"]
    assert out.close.tolist() == [11.0, 12.0]
    assert out.attrs["dropped_rows"] == 1
    assert out.attrs["gap_bars"] == 1
    assert provider.calls[0]["end_date"] == datetime(2020, 1, 1, 2, 59)
    out.iloc[0, 0] = -1.0
    assert load_bars(req, provider).open.iloc[0] == 11.0  # cached, returned as a copy
    assert len(provider.calls) == 1


def test_open_window_is_not_cached():
    frame = pd.DataFrame([_row("2020-01-01", 10.0)]).set_index("timestamp")
    provider = FakeProvider(frame)
    req = BarRequest("binance", "BTCUSDT", "1d", datetime(2020, 1, 1), datetime(2999, 1, 1))
    load_bars(req, provider)
    load_bars(req, provider)
    assert len(provider.calls) == 2


def test_cache_keeps_four_requests():
    frame = pd.DataFrame([_row("2020-01-01", 10.0)]).set_index("timestamp")
    provider = FakeProvider(frame)
    reqs = [BarRequest("binance", s, "1d", datetime(2020, 1, 1), datetime(2020, 1, 2)) for s in "ABCDE"]
    for req in reqs:
        load_bars(req, provider)
    load_bars(reqs[0], provider)
    assert len(provider.calls) == 6


def test_empty_result_raises():
    req = BarRequest("binance", "BTCUSDT", "1d", datetime(2020, 1, 1), datetime(2020, 1, 2))
    with pytest.raises(DataFetchError):
        load_bars(req, FakeProvider(pd.DataFrame()))


def test_normalise_rejects_negative_volume_and_drops_non_positive():
    bars = bars_from_closes([10, 11, 12])
    bars.iloc[1, bars.columns.get_loc("low")] = 0.0
    assert len(normalise(bars)) == 2
    bars.iloc[0, bars.columns.get_loc("volume")] = -1.0
    with pytest.raises(DataFetchError):
        normalise(bars)


def test_normalise_converts_timezone():
    bars = bars_from_closes([10, 11])
    bars.index = bars.index.tz_localize("Asia/Kolkata")
    out = normalise(bars)
    assert out.index.tz is None and out.index[0] == pd.Timestamp("2019-12-31 18:30")


def test_at_02_5_to_daily():
    bars = bars_from_closes(np.arange(100.0, 148.0), freq="1h", spread=0.5)
    daily = to_daily(bars)
    assert len(daily) == 2
    first = bars.iloc[:24]
    assert daily.open.iloc[0] == first.open.iloc[0]
    assert daily.high.iloc[0] == first.high.max()
    assert daily.low.iloc[0] == first.low.min()
    assert daily.close.iloc[0] == first.close.iloc[-1]
    assert daily.volume.iloc[0] == 24.0


def test_at_02_6_daily_returns():
    assert daily_returns([110, 99], initial=100).tolist() == pytest.approx([0.10, -0.10])


def test_daily_equity_skips_missing_days():
    equity = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2020-01-01 00:00", "2020-01-01 23:00", "2020-01-05 00:00"]))
    assert daily_equity(equity).tolist() == [2.0, 3.0]
    assert daily_returns(equity, 1.0).tolist() == pytest.approx([1.0, 0.5])


@pytest.fixture
def index_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE nse_index_daily (time DATE, index_name TEXT, close NUMERIC)"))
        for day, close in (("2025-01-02", 2.0), ("2025-01-01", 1.0), ("2025-01-03", None)):
            conn.execute(text("INSERT INTO nse_index_daily VALUES (:t, 'Nifty 50', :c)"), {"t": day, "c": close})
    return engine


def test_fetch_index_daily(index_engine):
    out = index_provider.fetch_index_daily("NIFTY 50", date(2025, 1, 1), date(2025, 1, 3), engine=index_engine)
    assert out.tolist() == [1.0, 2.0]
    assert out.index[0] == pd.Timestamp("2025-01-01")


def test_expected_nse_days_skips_weekends_and_holidays():
    # 2025-08-14 Thu, 15 holiday, 16-17 weekend, 18 Mon
    assert expected_nse_days(datetime(2025, 8, 14), datetime(2025, 8, 18)) == 2


def test_daily_coverage_endpoint(index_engine, monkeypatch):
    from api.dependencies import get_data_provider, verify_api_key
    from api.routes import data as data_routes

    monkeypatch.setattr(index_provider, "_engine", lambda engine: index_engine)
    app = FastAPI()
    app.include_router(data_routes.router)
    app.dependency_overrides[verify_api_key] = lambda: "test"
    app.dependency_overrides[get_data_provider] = lambda: object()
    client = TestClient(app)
    base = {"symbol": "Nifty 50", "exchange": "zerodha", "table_kind": "daily", "start_date": "2025-01-01T00:00:00"}
    ok = client.get("/data/coverage", params={**base, "end_date": "2025-01-02T00:00:00"})
    assert ok.status_code == 200 and ok.json()["table_kind"] == "daily" and ok.json()["actual_bars"] == 2
    short = client.get("/data/coverage", params={**base, "end_date": "2025-01-31T00:00:00"})
    assert short.status_code == 409 and short.json()["detail"]["reason"] == "insufficient_coverage"
    bad = client.get("/data/coverage", params={**base, "exchange": "binance", "end_date": "2025-01-02T00:00:00"})
    assert bad.status_code == 422
