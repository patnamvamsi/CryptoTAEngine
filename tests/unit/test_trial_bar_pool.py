"""Trials stage loads each shared series once (BarPool) and gets the same Sharpes."""
from datetime import datetime

import pandas as pd
import pytest

from execution_sim.costs import resolve_cost_profile
from market import bars as bars_module
from market.bars import BarPool, BarRequest, load_bars
from tests.helpers.db import sqlite_sessions
from tests.helpers.provider import FrameProvider
from tests.helpers.synth import gbm_bars
from validation import trials as trials_module
from validation.ledger import record_trial
from validation.store import TrialSeriesCache


class Counting(FrameProvider):
    calls = 0

    def fetch_ohlcv(self, *a, **k):
        type(self).calls += 1
        return super().fetch_ohlcv(*a, **k)


@pytest.fixture(autouse=True)
def _fresh():
    bars_module.clear_cache()
    Counting.calls = 0
    yield


def test_pool_slice_equals_a_direct_load():
    provider = FrameProvider(gbm_bars(4000, seed=2, freq="4h"))
    pool = BarPool(provider)
    narrow = BarRequest("binance", "BTCUSDT", "4h", datetime(2020, 6, 1), datetime(2021, 6, 1))
    pool.plan(BarRequest("binance", "BTCUSDT", "4h", datetime(2020, 1, 15), datetime(2021, 6, 1)))
    pd.testing.assert_frame_equal(pool.load(narrow), load_bars(narrow, provider))
    assert pool.load(narrow).attrs["gap_bars"] == load_bars(narrow, provider).attrs["gap_bars"]


def _ledger(session):
    for name, params in [("ma_cross", {"fast_days": 5, "slow_days": 20}),
                         ("ma_cross", {"fast_days": 10, "slow_days": 40}),
                         ("momentum_80", {"lookback_days": 80}),
                         ("donchian_breakout", {}),
                         ("ma_single", {"n_days": 100})]:
        record_trial(session, strategy=name, symbol="BTCUSDT", exchange="binance", timeframe="1d",
                     params=params, context="manual")


def _sharpes(monkeypatch, pooled):
    sessions = sqlite_sessions()
    session = sessions()
    _ledger(session)
    if not pooled:
        monkeypatch.setattr(trials_module, "BarPool", lambda provider: None)
    provider = Counting(gbm_bars(2500, seed=9, freq="1D"))
    span = (pd.Timestamp("2021-01-01"), pd.Timestamp("2025-06-01"))
    cost = resolve_cost_profile("binance", "spot")
    out = trials_module.trial_sharpes(session, "BTCUSDT", "binance", span, cost, provider, engine="reference")
    return out, Counting.calls


def test_trials_load_each_series_once_and_match_unpooled(monkeypatch):
    (pooled, n1, notes1, _), calls_pooled = _sharpes(monkeypatch, True)
    bars_module.clear_cache()
    Counting.calls = 0
    (plain, n2, notes2, _), calls_plain = _sharpes(monkeypatch, False)
    assert not notes1 and not notes2 and n1 == n2 == 5
    assert sorted(pooled) == pytest.approx(sorted(plain), rel=1e-12)
    assert calls_pooled == 1 and calls_plain > calls_pooled


def test_trials_added_by_a_parallel_run_do_not_count_as_unrunnable(monkeypatch):
    sessions = sqlite_sessions()
    session = sessions()
    _ledger(session)
    real = trials_module._trial_returns
    added = []

    def returns_then_record(row, *a, **k):
        if not added:                       # another validation writes a trial mid-stage
            added.append(record_trial(session, strategy="ma_single", symbol="BTCUSDT", exchange="binance",
                                      timeframe="1d", params={"n_days": 50}, context="manual"))
        return real(row, *a, **k)

    monkeypatch.setattr(trials_module, "_trial_returns", returns_then_record)
    span = (pd.Timestamp("2021-01-01"), pd.Timestamp("2025-06-01"))
    sharpes, n, notes, _ = trials_module.trial_sharpes(
        session, "BTCUSDT", "binance", span, resolve_cost_profile("binance", "spot"),
        FrameProvider(gbm_bars(2500, seed=9, freq="1D")), engine="reference")
    assert added and not notes and n == len(sharpes) == 5


class MinuteTableProvider:
    """Mimics SharedTimescaleProvider.fetch_ohlcv: 1m range query, then its own aggregation."""

    def __init__(self, minutes):
        from data.providers.shared_timescale_provider import SharedTimescaleProvider
        self.minutes = minutes
        self._agg = SharedTimescaleProvider._aggregate_ohlcv
        self._get_timeframe_minutes = SharedTimescaleProvider._get_timeframe_minutes.__get__(self)
        self.queries = []

    def _aggregate_ohlcv(self, df_1m, timeframe):
        return self._agg(self, df_1m, timeframe)

    def fetch_ohlcv(self, symbol, timeframe, start_date=None, end_date=None, exchange="binance", limit=None):
        self.queries.append(timeframe)
        lo, hi = pd.Timestamp(start_date), pd.Timestamp(end_date)
        if self.minutes.index.tz is not None:
            lo, hi = lo.tz_localize("UTC"), hi.tz_localize("UTC")
        part = self.minutes[(self.minutes.index >= lo) & (self.minutes.index <= hi)].copy()
        return part if timeframe == "1m" else self._aggregate_ohlcv(part, timeframe)


def test_one_minute_query_feeds_every_timeframe():
    minutes = gbm_bars(60 * 24 * 40, seed=11, freq="1min")
    direct = MinuteTableProvider(minutes)
    shared = MinuteTableProvider(minutes)
    pool = BarPool(shared)
    end = minutes.index[-1].to_pydatetime().replace(hour=0, minute=0)
    reqs = [BarRequest("binance", "BTCUSDT", tf, minutes.index[0].to_pydatetime().replace(hour=0) + pd.Timedelta(days=d), end)
            for tf, d in [("1h", 3), ("4h", 1), ("1d", 0), ("30m", 5), ("5m", 2), ("1h", 7)]]
    for req in reqs:
        pool.plan(req)
    pooled = [pool.load(req) for req in reqs]
    bars_module.clear_cache()                 # the direct loads must not see the pooled frames
    for req, got in zip(reqs, pooled):
        bars_module.clear_cache()
        pd.testing.assert_frame_equal(got, load_bars(req, direct))
    assert len(direct.queries) == len(reqs)
    assert shared.queries == ["1m"] and pool.provider.minute_loads == 1


def test_one_minute_sharing_with_a_utc_index():
    minutes = gbm_bars(60 * 24 * 10, seed=12, freq="1min")
    minutes.index = minutes.index.tz_localize("UTC")
    direct, shared = MinuteTableProvider(minutes), MinuteTableProvider(minutes)
    pool = BarPool(shared)
    start = datetime(*minutes.index[0].timetuple()[:3])
    reqs = [BarRequest("binance", "BTCUSDT", tf, start + pd.Timedelta(days=d), start + pd.Timedelta(days=9))
            for tf, d in [("1h", 2), ("4h", 1)]]
    for req in reqs:
        pool.plan(req)
    pooled = [pool.load(req) for req in reqs]
    for req, got in zip(reqs, pooled):
        bars_module.clear_cache()
        pd.testing.assert_frame_equal(got, load_bars(req, direct))
    assert shared.queries == ["1m"]
