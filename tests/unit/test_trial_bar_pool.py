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
    (pooled, n1, notes1), calls_pooled = _sharpes(monkeypatch, True)
    bars_module.clear_cache()
    Counting.calls = 0
    (plain, n2, notes2), calls_plain = _sharpes(monkeypatch, False)
    assert not notes1 and not notes2 and n1 == n2 == 5
    assert sorted(pooled) == pytest.approx(sorted(plain), rel=1e-12)
    assert calls_pooled == 1 and calls_plain > calls_pooled
