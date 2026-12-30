from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from execution_sim.costs import resolve_cost_profile
from execution_sim.simulate import decision_trace, run_model
from tests.helpers.synth import bars_from_closes, gbm_bars
from strategies.signals.registry import SIGNAL_REGISTRY, create, grid
from validation.manifest import causality_status, record_pass
from test_strategies_wave2 import WAVE2_IDS
from test_strategies_wave3 import WAVE3_IDS
from test_strategies_wave4 import WAVE4_IDS
from test_strategies_wave5 import WAVE5_IDS
from test_strategies_trend16 import TREND16_IDS
from test_strategies_calendar16 import CALENDAR16_IDS

IDS = ["donchian_breakout", "ma_cross", "tsmom", "kestner_volume_reversal", "oscillator_regime"]
CLOSES = [10, 11, 12, 11, 13, 14, 13, 12, 11, 15]


def model(name, params=None, tf="1d"):
    return create(name, params or {}, "binance", tf, unchecked=True)


def trace(name, params, bars, tf="1d"):
    return decision_trace(model(name, params, tf), bars).tolist()


def test_at_05_1_donchian():
    assert trace("donchian_breakout", {"entry_days": 3, "exit_days": 2},
                 bars_from_closes(CLOSES)) == [0, 0, 0, 0, 1, 1, 1, 0, 0, 1]


def test_at_05_2_ma_cross():
    assert trace("ma_cross", {"fast_days": 2, "slow_days": 4},
                 bars_from_closes(CLOSES)) == [0, 0, 0, 1, 1, 1, 1, 0, 0, 1]


def test_at_05_3_tsmom():
    assert trace("tsmom", {"lookback_days": 3},
                 bars_from_closes(CLOSES)) == [0, 0, 0, 1, 1, 1, 1, 0, 0, 1]


VOL_CLOSES = [100, 101, 100, 101, 100, 101, 100, 101, 100, 101, 100,
              99, 97, 95, 93, 91, 92, 93, 94, 95, 96, 97, 98]
VOL_PARAMS = {"move_days": 5, "sigma_days": 10, "hold_days": 5, "k": 1, "relvol_max": 0.75}


def test_at_05_4_volume_reversal():
    bars = bars_from_closes(VOL_CLOSES, volume=[100] * 11 + [50] * 5 + [100] * 7)
    out = trace("kestner_volume_reversal", VOL_PARAMS, bars)
    assert out == [1 if 13 <= i <= 17 else 0 for i in range(23)]
    ind = model("kestner_volume_reversal", VOL_PARAMS).prepare(bars)
    assert ind["move"][13] == pytest.approx(-0.05, abs=1e-12)
    assert ind["sigma"][13] == pytest.approx(0.0118333448, abs=1e-9)
    assert ind["vol_ratio"][13] == pytest.approx(0.70, abs=1e-12)


def test_at_05_5_constant_volume():
    bars = bars_from_closes(VOL_CLOSES, volume=[100] * 23)
    assert trace("kestner_volume_reversal", VOL_PARAMS, bars) == [0] * 23


def oscillator_bars(drift):
    returns = np.full(400, drift)
    returns[300:306] = -0.03
    return bars_from_closes(100 * np.cumprod(1 + returns))


def changes(targets):
    t = np.concatenate(([0], targets))
    return np.flatnonzero(np.diff(t) == 1).tolist(), np.flatnonzero(np.diff(t) == -1).tolist()


def test_at_05_6_oscillator():
    bars = oscillator_bars(0.003)
    entries, exits = changes(trace("oscillator_regime", {}, bars))
    assert (entries, exits) == ([302, 313], [312, 323])


def test_at_05_7_oscillator_below_trend():
    assert trace("oscillator_regime", {}, oscillator_bars(-0.003)) == [0] * 400


def test_at_05_8_grid_sizes():
    assert [len(grid(SIGNAL_REGISTRY[i])) for i in IDS] == [25, 19, 2, 9, 5]
    first = grid(SIGNAL_REGISTRY["ma_cross"])[:2]
    assert first == [{"fast_days": 5, "slow_days": 20}, {"fast_days": 5, "slow_days": 30}]


@pytest.mark.parametrize("name", IDS)
def test_every_grid_point_constructs_within_warmup(name):
    meta = SIGNAL_REGISTRY[name]
    for combo in grid(meta):
        built = create(name, combo, "binance", "1h")
        assert built.warmup_days() == meta.warmup_days
        ind = built.prepare(gbm_bars((meta.warmup_days + 2) * 24, seed=1))
        for key, values in ind.items():
            assert not np.isnan(values[-1]), (combo, key)


@pytest.mark.parametrize("name", IDS)
def test_at_05_9_causality(name):
    """Truncating (AT-05.9) or altering (INV-1) the future changes no past decision.

    A pass is written to the manifest that the biases gate reads.
    """
    fresh = lambda: create(name, {}, "binance", "4h")
    bars = gbm_bars(5000, seed=1, freq="4h")
    full = decision_trace(fresh(), bars)
    np.testing.assert_array_equal(decision_trace(fresh(), bars.iloc[:3000]), full[:3000])
    altered = bars.copy()
    altered.iloc[3000:] = altered.iloc[3000:] * 3.0
    np.testing.assert_array_equal(decision_trace(fresh(), altered)[:3000], full[:3000])
    ind, partial = fresh().prepare(bars), fresh().prepare(bars.iloc[:3000])
    for key in ind:
        np.testing.assert_allclose(partial[key], ind[key][:3000], rtol=1e-12, atol=1e-9, equal_nan=True)
    record_pass(name)


@pytest.mark.parametrize("name", IDS)
def test_at_05_10_parity(name):
    bars = gbm_bars(6000, seed=3, freq="4h")
    built = lambda: create(name, {}, "binance", "4h")
    start = bars.index[1500]
    a = run_model(built(), bars, engine="reference", trade_start=start)
    b = run_model(built(), bars, engine="backtrader", trade_start=start)
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert b.final == pytest.approx(a.final, rel=1e-6)
    if name != "oscillator_regime":
        assert a.trades, "parity must compare real trades"


def test_at_05_11_invalid_parameters():
    for args in ({"nope": 1}, {"fast_days": 50, "slow_days": 40}):
        with pytest.raises(ValueError):
            create("ma_cross", args, "binance", "1d", unchecked=True)
        with pytest.raises(ValueError):
            create("ma_cross", args, "binance", "1d")
    with pytest.raises(ValueError):
        create("donchian_breakout", {"entry_days": 61}, "binance", "1d")
    with pytest.raises(ValueError):
        create("donchian_breakout", {"entry_days": 40.5}, "binance", "1d")
    with pytest.raises(ValueError):
        create("donchian_breakout", {}, "zerodha", "1h")
    with pytest.raises(ValueError):
        create("nope", {}, "binance", "1d")
    assert create("donchian_breakout", {"entry_days": 45}, "binance", "1d").params["entry_days"] == 45
    assert create("tsmom", {}, "zerodha", "1d").params == {"lookback_days": 126}


def test_at_05_12_timescale_identity():
    daily = gbm_bars(600, seed=4, freq="1D")
    fine = bars_from_closes(np.repeat(daily.close.values, 6), freq="4h")
    a = trace("tsmom", {"lookback_days": 63}, daily, "1d")
    b = trace("tsmom", {"lookback_days": 63}, fine, "4h")
    assert b[5::6] == a
    assert sum(a) > 0


def api_client(**overrides):
    from api.dependencies import get_backtest_cache, get_data_provider, get_db, verify_api_key
    from api.routes.backtest import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_api_key] = lambda: "test"
    app.dependency_overrides[get_data_provider] = lambda: overrides.get("provider", object())
    app.dependency_overrides[get_backtest_cache] = lambda: overrides.get("cache", object())
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_at_05_13_strategy_listing():
    listed = api_client().get("/backtest/strategies").json()["strategies"]
    assert [s["id"] for s in listed] == ["rsi", "macd", "bollinger"] + IDS + WAVE2_IDS + WAVE3_IDS + WAVE4_IDS + WAVE5_IDS + TREND16_IDS + CALENDAR16_IDS
    assert set(listed[0]) == {"id", "name", "parameters"}  # legacy entries unchanged
    for entry in listed[3:]:
        assert {"id", "name", "parameters", "param_ranges", "dof", "rationale", "book_refs", "venue_fit",
                "regime", "long_only", "timeframes", "window_unit", "engine"} <= set(entry)
        assert entry["engine"] == "signal"


def request_body(**over):
    body = {"strategy": "tsmom", "symbol": "BTCUSDT", "exchange": "binance", "timeframe": "1d",
            "start_date": "2021-01-01T00:00:00", "end_date": "2021-12-31T00:00:00"}
    body.update(over)
    return body


@pytest.mark.parametrize("over", [{"strategy": "grid"}, {"parameters": {"lookback_days": 5}},
                                  {"timeframe": "15m"}, {"strategy": "rv_rsi"}])
def test_run_rejects_invalid_requests(over):
    assert api_client().post("/backtest/run", json=request_body(**over)).status_code == 422


class FakeProvider:
    def __init__(self, bars):
        self.bars, self.calls = bars, []

    def fetch_ohlcv(self, **kw):
        self.calls.append(kw)
        return self.bars[(self.bars.index >= kw["start_date"]) & (self.bars.index <= kw["end_date"])]


def test_manual_signal_backtest():
    from backtesting.signal_run import run_signal_backtest
    from core.models import BacktestResult
    from market import bars as bars_module

    bars_module.clear_cache()
    provider = FakeProvider(gbm_bars(900, seed=9, freq="1D", drift_daily=0.002))
    start, end = datetime(2021, 1, 1), datetime(2022, 1, 1)
    out = run_signal_backtest(job_id="j1", strategy="tsmom", symbol="BTCUSDT", exchange="binance",
                              timeframe="1d", start=start, end=end, initial_capital=10_000.0,
                              commission=0.0001, parameters={}, provider=provider)
    assert provider.calls[0]["start_date"] == datetime(2020, 8, 28)  # start - 126 days
    assert out["job_id"] == "j1" and out["engine"] == "signal"
    assert out["costs"]["commission_bps"] == 10 and "raised" in out["cost_note"]
    assert out["warmup"]["available_bars"] == 126
    assert out["equity_curve"][0]["ts"] == "2021-01-01T00:00:00"
    assert all(t["entry_date"] >= "2021-01-01" for t in out["trades"]) and out["trades"]
    BacktestResult(**{**out, "start_date": start, "end_date": end, "timeframe": "1d"})

    high = run_signal_backtest(job_id="j2", strategy="tsmom", symbol="BTCUSDT", exchange="binance",
                               timeframe="1d", start=start, end=end, initial_capital=10_000.0,
                               commission=0.002, parameters={}, provider=provider)
    assert high["costs"]["commission_bps"] == pytest.approx(20) and high["cost_note"] is None
    assert high["final_capital"] < out["final_capital"]


def test_cache_key_separates_runs():
    from utils.cache import BacktestCache

    base = ("tsmom", "BTCUSDT", "a", "b", {})
    keys = {
        BacktestCache.generate_cache_key(*base, exchange="binance", timeframe="1d", commission=0.001),
        BacktestCache.generate_cache_key(*base, exchange="binance", timeframe="4h", commission=0.001),
        BacktestCache.generate_cache_key(*base, exchange="zerodha", timeframe="1d", commission=0.001),
        BacktestCache.generate_cache_key(*base, exchange="binance", timeframe="1d", commission=0.002),
    }
    assert len(keys) == 4


def test_task_runs_signal_strategy(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from backtesting import tasks
    from data.coverage import build_report
    from data.storage.database import BacktestRun
    from market import bars as bars_module
    from validation.ledger import list_trials
    from validation.store import create_validation_tables

    bars_module.clear_cache()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    BacktestRun.__table__.create(engine)
    create_validation_tables(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(BacktestRun(id="j3", strategy="tsmom", symbol="BTCUSDT", timeframe="1d", status="submitted",
                            start_date=datetime(2021, 1, 1), end_date=datetime(2021, 12, 31),
                            initial_capital=10_000.0, commission=0.001, parameters={}))
    session.commit()

    class Provider(FakeProvider):
        def assess_coverage(self, exchange, symbol, start, end):
            return build_report(table_name="t", exchange=exchange, symbol=symbol, start=start, end=end,
                                table_exists=True, actual_bars=10**9)

    provider = Provider(gbm_bars(900, seed=9, freq="1D"))
    cached = []
    monkeypatch.setattr(tasks, "_session", Session)
    monkeypatch.setattr(tasks, "SharedTimescaleProvider", lambda: provider)
    monkeypatch.setattr(tasks.backtest_cache, "cache_backtest_result", lambda **kw: cached.append(kw))
    tasks.run_backtest_task.run("j3", "tsmom", "BTCUSDT", "binance", "2021-01-01T00:00:00",
                                "2021-12-31T00:00:00", "1d", 10_000.0, 0.001, {})
    row = Session().query(BacktestRun).filter_by(id="j3").one()
    assert row.status == "completed" and row.final_capital > 0
    assert row.full_results["job_id"] == "j3"
    assert cached[0]["timeframe"] == "1d"
    # AT-06.6: one manual trial with canonical parameters
    trials = list_trials(Session(), "btcusdt")
    assert [(t.context, t.params, t.first_run_id) for t in trials] == [("manual", {"lookback_days": 126}, "j3")]
    assert trials[0].sharpe_net is not None


def test_manifest_goes_stale_when_code_changes(tmp_path):
    path = tmp_path / "manifest.json"
    assert "no causality" in causality_status("tsmom", path)
    record_pass("tsmom", path)
    assert causality_status("tsmom", path) is None
    path.write_text('{"tsmom": "old"}')
    assert "stale" in causality_status("tsmom", path)
