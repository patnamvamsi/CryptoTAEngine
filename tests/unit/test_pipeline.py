import json

import pytest

from market import bars as bars_module
from tests.helpers.db import sqlite_sessions
from tests.helpers.provider import FrameProvider
from tests.helpers.synth import regime_bars
from tests.helpers.validation_setup import queued_run, short_profile
from validation import pipeline, trials as trials_module
from validation.ledger import list_trials, record_trial
from validation.profiles import ALL_GATES, baseline_settings
from validation.store import TrialSeriesCache, ValidationRun

SEGMENTS = [(250, 0.004, 0.03), (150, -0.004, 0.03)] * 3
REPORT_KEYS = {
    "validation_id", "strategy", "symbol", "exchange", "timeframe", "backtest_run_id", "kind", "status",
    "verdict", "verdict_by", "generated_at", "code_sha", "gates", "wfa", "benchmark", "montecarlo",
    "timescale", "multiple_testing", "sizing", "bias_disclosures", "sample_disclosure", "profile_id",
    "run_class", "profiles_seen", "candidate_params", "base_reference", "slippage_diagnostic",
}


@pytest.fixture(autouse=True)
def _fresh_cache():
    bars_module.clear_cache()
    yield


def prepare(freq="1D", **profile_changes):
    sessions = sqlite_sessions()
    session = sessions()
    profile = short_profile(session, **profile_changes)
    provider = FrameProvider(regime_bars(SEGMENTS, seed=5, freq=freq))
    return sessions, session, profile, provider


def execute(sessions, run_id, provider, **kw):
    return pipeline.run_validation(run_id, sessions, provider, engine="reference", **kw)


@pytest.fixture(scope="module")
def full_run():
    bars_module.clear_cache()
    sessions, session, profile, provider = prepare()
    run_id = queued_run(session, profile)
    stages = []
    with pytest.MonkeyPatch.context() as patch:
        # The manifest is refreshed by the causality tests; this test must not depend on test order.
        patch.setattr(pipeline, "causality_status", lambda strategy: None)
        report = execute(sessions, run_id, provider, progress=lambda s, n: stages.append(s))
    return sessions, report, stages, profile, provider


def test_at_08_15_full_report(full_run):
    sessions, report, stages, profile, _ = full_run
    assert report["status"] == "completed", report["error_message"]
    assert REPORT_KEYS <= set(report)
    assert [g["gate"] for g in report["gates"]] == ALL_GATES
    for key in REPORT_KEYS - {"backtest_run_id", "verdict_by"}:
        assert report[key] is not None, key
    na = {g["gate"]: g["na_reason"] for g in report["gates"] if g["status"] == "NA"}
    assert set(na) == {"pbo"}, na
    status = {g["gate"]: g["status"] for g in report["gates"]}
    assert status["biases"] == "PASS", report["gates"]
    assert report["verdict"] in ("rejected", "needs_review")           # exploratory never approves
    assert report["run_class"] == "exploratory" and report["profile_id"] == profile.id
    assert len(report["wfa"]["windows"]) == 4 and report["variants_tested"] == 25
    # Clustered count (owner decision 2026-12-20): 25 raw trials of one grid, fewer ideas.
    assert report["multiple_testing"]["N_raw"] == 25
    assert 1 <= report["multiple_testing"]["N"] <= 25
    assert sum(report["multiple_testing"]["cluster_sizes"]) == 25
    assert report["multiple_testing"]["sharpes_measured"] == 25
    assert report["base_reference"]["gated"] is False
    assert report["sample_disclosure"]["timings"]["wfa"] >= 0
    assert any("slippage is an assumed floor" in d for d in report["bias_disclosures"])
    assert stages[0] == "preflight" and stages.index("trials") > stages.index("timescale")
    json.dumps(report, allow_nan=False)


def test_at_08_13_trial_cache(full_run, monkeypatch):
    sessions, _, _, profile, provider = full_run
    session = sessions()
    cached = session.query(TrialSeriesCache).count()
    assert cached == 25
    monkeypatch.setattr(trials_module, "run_model", lambda *a, **k: pytest.fail("engine called"))
    again = execute(sessions, queued_run(session, profile), provider)
    assert again["status"] == "completed"
    assert next(g for g in again["gates"] if g["gate"] == "multiple_testing")["status"] != "NA"
    assert sessions().query(TrialSeriesCache).count() == cached
    assert len(list_trials(sessions(), "BTCUSDT")) == 25          # ledger rows only increase when new
    assert again["profiles_seen"] == 1


def test_at_08_12_trials_counted_after_last_insert(monkeypatch):
    sessions, session, profile, provider = prepare()
    order = []
    real_record, real_trials = pipeline.record_trial, pipeline.trial_sharpes
    monkeypatch.setattr(pipeline, "record_trial", lambda *a, **k: order.append("insert") or real_record(*a, **k))
    monkeypatch.setattr(pipeline, "trial_sharpes", lambda *a, **k: order.append("count") or real_trials(*a, **k))
    execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    assert order.count("count") == 1 and order[-1] == "count" and order.count("insert") >= 3


def test_at_08_14_failing_stage_does_not_stop_the_run(monkeypatch):
    sessions, session, profile, provider = prepare()

    def boom(*a, **k):
        raise RuntimeError("injected")

    monkeypatch.setattr(pipeline, "block_bootstrap", boom)
    report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    assert report["status"] == "completed"
    gates = {g["gate"]: g for g in report["gates"]}
    assert gates["montecarlo"]["status"] == "NA" and "injected" in gates["montecarlo"]["na_reason"]
    assert gates["sizing"]["status"] == "NA"
    assert report["verdict"] in ("needs_review", "rejected") and len(gates) == 16


def test_all_three_timescales_and_legacy_trials():
    sessions, session, profile, provider = prepare(
        freq="1h", **{"timescale.frames": ["1h", "4h", "1d"], "timescale.min_positive": 2})
    record_trial(session, strategy="rsi", symbol="BTCUSDT", exchange="binance", timeframe="4h",
                 params={}, context="manual")
    report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    assert report["status"] == "completed", report["error_message"]
    assert all("error" not in row for row in report["timescale"].values()), report["timescale"]
    contexts = {(t.strategy, t.timeframe) for t in list_trials(sessions(), "BTCUSDT")}
    assert {("tsmom", "1h"), ("tsmom", "4h"), ("tsmom", "1d"), ("rsi", "4h"),
            ("donchian_breakout", "1d")} <= contexts
    assert report["multiple_testing"]["notes"] == []
    assert report["multiple_testing"]["sharpes_measured"] == report["multiple_testing"]["N_raw"]


def test_too_many_unrunnable_trials_make_dsr_na():
    sessions, session, profile, provider = prepare()
    for i, tf in enumerate(("1h", "4h")):          # daily source cannot serve these
        record_trial(session, strategy="tsmom", symbol="BTCUSDT", exchange="binance", timeframe=tf,
                     params={}, context="manual")
    report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    gate = next(g for g in report["gates"] if g["gate"] == "multiple_testing")
    assert gate["status"] == "NA" and "could not be re-run" in gate["na_reason"]
    assert len(report["multiple_testing"]["notes"]) == 2


@pytest.mark.parametrize("over,reason", [
    ({"end": "2021-06-30"}, "insufficient_span"),                 # AT-08.4 through preflight
    ({"end": "2026-12-31"}, "coverage"),
    ({"strategy": "rsi"}, "unknown_strategy"),
])
def test_preflight_failures(over, reason):
    sessions, session, profile, provider = prepare()
    report = execute(sessions, queued_run(session, profile, **over), provider)
    assert report["status"] == "failed" and reason in report["error_message"]
    assert report["verdict"] is None


def test_runtime_ceiling():
    sessions, session, profile, provider = prepare(**{"wfa.runtime_ceiling_s": 0.000001})
    report = execute(sessions, queued_run(session, profile), provider)
    assert report["status"] == "failed" and "runtime" in report["error_message"]


@pytest.mark.parametrize("kind,filled,empty", [
    ("wfa", ["wfa"], ["gates", "montecarlo", "timescale", "sizing"]),
    ("montecarlo", ["wfa", "montecarlo"], ["gates", "timescale", "sizing"]),
    ("timescale", ["wfa", "timescale", "base_reference"], ["gates", "montecarlo", "sizing"]),
    ("gates", ["wfa", "gates", "montecarlo", "timescale"], ["sizing"]),
])
def test_partial_kinds_store_no_verdict(kind, filled, empty):
    sessions, session, profile, provider = prepare()
    report = execute(sessions, queued_run(session, profile, strategy="tsmom", kind=kind), provider)
    assert report["status"] == "completed", report["error_message"]
    assert report["verdict"] is None
    assert all(report[k] for k in filled) and not any(report[k] for k in empty)
    if kind == "gates":
        assert [g["gate"] for g in report["gates"]] == [g for g in ALL_GATES if g != "sizing"]


def test_determinism():                                            # INV-6
    def once():
        bars_module.clear_cache()
        sessions, session, profile, provider = prepare()
        report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
        for key in ("validation_id", "profile_id", "generated_at", "created_at", "finished_at",
                    "sample_disclosure"):
            report.pop(key)
        report["wfa"].pop("timing_probe")
        return report

    assert once() == once()


def test_stale_causality_pass_fails_biases(monkeypatch):
    monkeypatch.setattr(pipeline, "causality_status", lambda strategy: "causality pass is stale")
    sessions, session, profile, provider = prepare()
    report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    gate = next(g for g in report["gates"] if g["gate"] == "biases")
    assert gate["status"] == "FAIL" and "stale" in gate["detail"]
    assert report["verdict"] == "rejected"


# --- 1m replay in validation (order-level strategies) ------------------------------------
class MinuteProvider(FrameProvider):
    """Serves the hourly source as the '1m' series, so a replay can be checked cheaply."""

    def fetch_ohlcv(self, symbol, timeframe, start_date, end_date, exchange):
        if timeframe == "1m":
            self.calls.append((symbol, timeframe, start_date, end_date))
            return self.bars[(self.bars.index >= start_date) & (self.bars.index <= end_date)]
        return super().fetch_ohlcv(symbol, timeframe, start_date, end_date, exchange)


def _spy_run_model(monkeypatch):
    from validation import runner
    seen = []
    real = runner.run_model

    def spy(model, bars, **kw):
        seen.append((model.id, kw.get("intrabar") is not None))
        return real(model, bars, **kw)
    monkeypatch.setattr(runner, "run_model", spy)
    return seen


def test_order_level_validation_replays_minute_bars(monkeypatch):
    sessions, session, profile, _ = prepare()
    provider = MinuteProvider(regime_bars(SEGMENTS, seed=5, freq="1h"))
    seen = _spy_run_model(monkeypatch)
    monkeypatch.setattr(pipeline, "causality_status", lambda strategy: None)
    report = execute(sessions, queued_run(session, profile, strategy="momentum_surge"), provider)
    assert report["status"] == "completed", report["error_message"]
    assert any(c[1] == "1m" for c in provider.calls)
    ours = [used for strategy, used in seen if strategy == "momentum_surge"]
    assert ours and all(ours)                     # every run of the strategy got the 1m series
    replay = report["sample_disclosure"]["intrabar_replay"]
    assert replay["frame"] == "1m" and replay["minute_bars"] > 0
    assert replay["unreplayed_bars"] == 0


def test_target_strategy_validation_loads_no_minute_bars(monkeypatch):
    sessions, session, profile, _ = prepare()
    provider = MinuteProvider(regime_bars(SEGMENTS, seed=5, freq="1h"))
    seen = _spy_run_model(monkeypatch)
    report = execute(sessions, queued_run(session, profile, strategy="tsmom"), provider)
    assert report["status"] == "completed", report["error_message"]
    assert not any(c[1] == "1m" for c in provider.calls)
    assert not any(used for _, used in seen)
    assert report["sample_disclosure"]["intrabar_replay"] is None


def test_concurrent_trial_cache_insert_is_ignored():
    """Two validations computing the same trial series must not fail the trials stage."""
    from datetime import date
    sessions = sqlite_sessions()
    session = sessions()
    key = (7, date(2020, 1, 1), date(2021, 1, 1), "abc", "v1")
    trials_module._cache_insert(session, key, 0.1, 100, b"a")
    trials_module._cache_insert(sessions(), key, 0.1, 100, b"a")   # the other worker, same key
    rows = session.query(TrialSeriesCache).all()
    assert len(rows) == 1 and rows[0].daily_sharpe == 0.1 and rows[0].returns == b"a"


def test_cache_row_without_returns_is_rerun_and_completed():
    """Rows written before the returns column are re-run once and filled in place."""
    import pandas as pd
    from datetime import date
    from validation.store import decode_returns, encode_returns
    sessions = sqlite_sessions()
    key = (7, date(2020, 1, 1), date(2021, 1, 1), "abc", "v1")
    session = sessions()
    session.add(TrialSeriesCache(trial_id=7, span_start=key[1], span_end=key[2], cost_hash="abc",
                                 code_version="v1", daily_sharpe=0.3, n_days=3))
    session.commit()
    returns = pd.Series([0.01, -0.02, 0.005], index=pd.date_range("2020-01-01", periods=3, tz="UTC"))
    trials_module._cache_insert(session, key, 0.1, 3, encode_returns(returns))
    row = sessions().query(TrialSeriesCache).one()
    assert row.daily_sharpe == 0.1
    back = decode_returns(row.returns)
    assert list(back.to_numpy()) == list(returns.to_numpy())
    assert list(back.index) == list(pd.date_range("2020-01-01", periods=3))
