import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from api.dependencies import get_data_provider, get_db
from api.routes import validation as routes
from market import bars as bars_module
from tests.helpers.db import sqlite_sessions
from tests.helpers.provider import FrameProvider
from tests.helpers.synth import regime_bars
from tests.helpers.validation_setup import SHORT
from validation import tasks
from validation.recording import record_manual_run
from validation.store import ValidationAudit, ValidationRun

KEY = {"X-API-Key": "test-key"}
SEGMENTS = [(250, 0.004, 0.03), (150, -0.004, 0.03)] * 3


class Env:
    def __init__(self, monkeypatch):
        monkeypatch.setenv("SERVICE_API_KEY", "test-key")
        from main import app

        self.sessions = sqlite_sessions()
        self.provider = FrameProvider(regime_bars(SEGMENTS, seed=5))
        self.queued = []

        def db():
            session = self.sessions()
            try:
                yield session
            finally:
                session.close()

        monkeypatch.setitem(app.dependency_overrides, get_db, db)
        monkeypatch.setitem(app.dependency_overrides, get_data_provider, lambda: self.provider)
        monkeypatch.setattr(tasks, "_sessions", self.sessions)
        monkeypatch.setattr(tasks, "SharedTimescaleProvider", lambda: self.provider)
        self.delay = lambda *args: self.queued.append(args)
        monkeypatch.setattr(tasks.run_validation_task, "delay", lambda *a: self.delay(*a))
        self.client = TestClient(app, headers=dict(KEY))      # the client mutates it

    def profile(self, name="short", **changes):
        made = self.client.post("/validation/profiles",
                                json={"name": name, "changes": {**SHORT, **changes}, "actor": "test"})
        assert made.status_code == 201, made.text
        return made.json()["id"]

    def body(self, **over):
        body = {"strategy": "tsmom", "symbol": "BTCUSDT", "exchange": "binance", "timeframe": "1d",
                "start": "2020-01-01", "end": "2023-03-31"}
        body.update(over)
        return body

    def row(self, run_id, **fields):
        session = self.sessions()
        session.add(ValidationRun(id=run_id, strategy="tsmom", symbol="BTCUSDT", exchange="binance",
                                  timeframe="1d", kind="full", status="completed", profile_id="baseline",
                                  run_class="baseline", request={}, bias_disclosures=[], **fields))
        session.commit()


@pytest.fixture
def env(monkeypatch):
    bars_module.clear_cache()
    return Env(monkeypatch)


def test_at_09_1_run_then_poll(env):
    made = env.client.post("/validation/run", json=env.body(profile_id=env.profile()))
    assert made.status_code == 202, made.text
    run_id = made.json()["validation_id"]
    assert made.json()["status"] == "queued" and env.queued == [(run_id,)]
    assert env.client.get(f"/validation/{run_id}/status").json()["status"] == "queued"
    json.dumps(env.queued[0])                                           # AT-09.13
    out = tasks.run_validation_task.run(*env.queued[0])
    assert out == {"validation_id": run_id, "status": "completed"}
    json.dumps(out)
    status = env.client.get(f"/validation/{run_id}/status").json()
    assert status["status"] == "completed" and status["finished_at"], status
    report = env.client.get(f"/validation/{run_id}").json()
    assert report["verdict"] and len(report["gates"]) == 16
    listed = env.client.get("/validation", params={"symbol": "btcusdt"}).json()
    assert listed["total"] == 1 and listed["items"][0]["validation_id"] == run_id
    assert env.client.get("/validation", params={"verdict": "approved"}).json()["total"] == 0
    assert tasks.run_validation_task.run(run_id)["status"] == "completed"   # redelivery is a no-op
    text = env.client.get("/metrics").text
    assert f'validation_runs_total{{status="completed",verdict="{report["verdict"]}"}} 1' in text
    assert 'trial_ledger_rows_total{symbol="BTCUSDT"}' in text
    assert 'validation_stage_seconds_count{stage="wfa"} 1' in text and "gate_failures_total{" in text


def test_at_09_2_duplicate_in_flight(env):
    body = env.body(profile_id=env.profile())
    first = env.client.post("/validation/run", json=body).json()["validation_id"]
    again = env.client.post("/validation/run", json=body)
    assert again.status_code == 409
    assert again.json()["detail"] == {"error": "duplicate_inflight", "reason": first, "validation_id": first}
    assert env.client.post("/validation/run", json={**body, "kind": "wfa"}).status_code == 202


def test_lost_worker_run_can_be_replaced(env):
    body = env.body()
    first = env.client.post("/validation/run", json=body).json()["validation_id"]
    session = env.sessions()
    row = session.get(ValidationRun, first)
    row.status = "running"
    row.request = {**row.request, "started_at": datetime.utcnow().isoformat()}
    session.commit()
    assert env.client.post("/validation/run", json=body).status_code == 409
    assert tasks.run_validation_task.run(first)["status"] == "already_running"
    row.request = {**row.request, "started_at": (datetime.utcnow() - timedelta(hours=6)).isoformat()}
    session.commit()
    assert env.client.post("/validation/run", json=body).status_code == 202
    assert tasks.run_validation_task.run("missing")["status"] == "missing"


@pytest.mark.parametrize("over,status,code", [
    ({"strategy": "donchian_breakout", "parameters": {"entry_days": 33}}, 422, "invalid_parameters"),  # AT-09.3
    ({"parameters": {"nope": 1}}, 422, "invalid_parameters"),
    ({"strategy": "ma_cross", "parameters": {"fast_days": 20, "slow_days": 20}}, 422, "invalid_parameters"),
    ({"strategy": "rsi"}, 422, "legacy_strategy"),                                                    # AT-09.4
    ({"strategy": "nope"}, 404, "unknown_strategy"),
    ({"timeframe": "15m"}, 422, "invalid_timeframe"),
    ({"timeframe": "5m"}, 422, "invalid_timeframe"),        # a valid venue timeframe the strategy does not list
    ({"exchange": "zerodha", "timeframe": "1h"}, 422, "invalid_timeframe"),
    ({"end": "2019-01-01"}, 422, "invalid_span"),
    ({"profile_id": "nope"}, 422, "unknown_profile"),
    ({"grid": [1]}, 422, "invalid_request"),
    ({"symbol": "BTC;DROP"}, 422, "invalid_request"),
    ({"end": "2027-12-31"}, 409, "DataCoverage"),                                                     # AT-09.11
    # file 15: two-leg strategies take "A|B"; one-series strategies refuse it
    ({"strategy": "rv_rsi"}, 422, "invalid_symbol"),
    ({"symbol": "BTCUSDT|ETHUSDT"}, 422, "invalid_symbol"),
    ({"strategy": "rv_rsi", "symbol": "BTCUSDT|BTCUSDT"}, 422, "invalid_symbol"),
    ({"strategy": "rv_rsi", "symbol": "ETHUSDT|BTCUSDT|XRPUSDT"}, 422, "invalid_request"),
    ({"strategy": "rv_rsi", "symbol": "ETHUSDT|BTCUSDT", "exchange": "zerodha"}, 422, "invalid_exchange"),
])
def test_rejected_requests(env, over, status, code):
    response = env.client.post("/validation/run", json=env.body(**over))
    assert response.status_code == status, response.text
    assert response.json()["detail"]["error"] == code
    assert env.queued == [] and env.client.get("/validation").json()["total"] == 0


def test_default_end_and_grid_parameters(env):
    made = env.client.post("/validation/run", json={**env.body(parameters={"lookback_days": 63}), "end": None})
    # the default end (2025-12-31) is beyond the fake data
    assert made.status_code == 409 and made.json()["detail"]["end_date"].startswith("2026-01-01")
    ok = env.client.post("/validation/run", json=env.body(parameters={"lookback_days": 63}))
    row = env.sessions().get(ValidationRun, ok.json()["validation_id"])
    assert row.request["parameters"] == {"lookback_days": 63} and row.run_class == "baseline"


def test_at_09_5_and_6_approve(env):
    env.row("good", verdict="needs_review", verdict_reason="review: tail")
    env.row("bad", verdict="rejected")
    env.row("play", verdict="needs_review")
    session = env.sessions()
    session.get(ValidationRun, "play").run_class = "exploratory"
    session.commit()
    ok = {"actor": "owner", "reason": "reviewed the tail numbers"}
    post = lambda run, body: env.client.post(f"/validation/{run}/approve", json=body)
    assert post("good", {"actor": "owner"}).status_code == 422
    assert post("good", {"actor": "owner", "reason": "short"}).status_code == 422
    assert post("good", {"reason": "reviewed the tail numbers"}).status_code == 422
    assert post("bad", ok).status_code == 409
    assert post("play", ok).status_code == 409
    assert post("none", ok).status_code == 404
    done = post("good", ok)
    assert done.status_code == 200 and done.json()["verdict"] == "approved" and done.json()["verdict_by"] == "owner"
    assert post("good", ok).status_code == 409
    audit = env.sessions().query(ValidationAudit).filter_by(action="approve").one()
    assert audit.before["verdict"] == "needs_review" and audit.after["verdict"] == "approved"


def test_at_09_7_profiles(env):
    post = env.client.post
    assert post("/validation/profiles", json={"name": "x", "changes": {"nope": 1}, "actor": "a"}).status_code == 422
    assert post("/validation/profiles", json={"name": "x", "parent_id": "nope", "actor": "a"}).status_code == 422
    loose = env.profile("loose", **{"sizing.risk_per_trade": 0.05})
    decision = {"actor": "owner", "reason": "a long enough reason"}
    refused = post(f"/validation/profiles/{loose}/promote", json=decision)
    assert refused.status_code == 422 and "sizing.risk_per_trade" in str(refused.json())
    fine = env.client.post("/validation/profiles",
                           json={"name": "fine", "changes": {"dsr.min": 0.9}, "actor": "a"}).json()["id"]
    assert post(f"/validation/profiles/{fine}/promote", json=decision).json()["status"] == "official"
    assert post(f"/validation/profiles/{fine}/promote", json=decision).status_code == 409
    assert post("/validation/profiles/baseline/promote", json=decision).status_code == 409
    assert post("/validation/profiles/nope/promote", json=decision).status_code == 404
    listed = env.client.get("/validation/profiles").json()
    assert {p["name"] for p in listed["profiles"]} == {"baseline", "loose", "fine"}
    assert listed["settings"]["dof.max_ratio"] == {"baseline": 0.10, "class": "rule", "tighter": "lower"}


def test_at_09_8_ledger(env):
    record_manual_run(env.sessions(), strategy="rsi", symbol="BTCUSDT", exchange="binance", timeframe="4h",
                      parameters={}, result={}, run_id="m1", initial_capital=1.0)
    env.client.post("/validation/run", json=env.body(profile_id=env.profile()))
    tasks.run_validation_task.run(*env.queued[0])
    out = env.client.get("/ledger", params={"symbol": "btcusdt"}).json()
    assert out["N"] == sum(out["by_strategy"].values()) == sum(out["by_timeframe"].values())
    assert out["by_strategy"] == {"rsi": 1, "tsmom": 2, "donchian_breakout": 1}
    assert out["by_timeframe"] == {"4h": 1, "1d": 3}
    assert len(out["latest"]) == 4


def test_costs_profile(env):
    out = env.client.get("/costs/profile", params={"exchange": "binance"}).json()
    assert out["commission_bps"] == 10 and out["slippage_bps"] == 5 and out["assumption"] is True
    assert env.client.get("/costs/profile", params={"exchange": "nyse"}).status_code == 422
    assert env.client.get("/costs/profile", params={"exchange": "binance", "profile_id": "x"}).status_code == 422
    assert env.client.get("/costs/profile").status_code == 422


class Reply:
    def __init__(self, code, body=None):
        self.status_code, self.body = code, body

    def json(self):
        return self.body


def test_at_09_9_kill_proxy(env, monkeypatch):
    seen = {}

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers, timeout=timeout)
        return Reply(200, {"engaged": False})

    monkeypatch.setattr(routes.httpx, "get", get)
    assert env.client.get("/risk/kill").json() == {"engaged": False}
    assert seen["url"].endswith("/oms/kill") and seen["headers"] == KEY and seen["timeout"] == 2.0

    def timeout(*a, **k):
        raise httpx.ConnectTimeout("slow")

    for fake in (lambda *a, **k: Reply(503), lambda *a, **k: Reply(500), timeout):
        monkeypatch.setattr(routes.httpx, "get", fake)
        response = env.client.get("/risk/kill")
        assert response.status_code == 503 and response.json()["detail"]["error"] == "kill_unreadable"


@pytest.mark.parametrize("method,path", [
    ("post", "/validation/run"), ("get", "/validation"), ("get", "/validation/x"), ("get", "/validation/x/status"),
    ("post", "/validation/x/approve"), ("get", "/validation/profiles"), ("post", "/validation/profiles"),
    ("post", "/validation/profiles/x/promote"), ("get", "/ledger?symbol=X"), ("get", "/costs/profile?exchange=x"),
    ("get", "/risk/kill"),
])
def test_at_09_10_api_key_required(env, method, path):
    anonymous = TestClient(env.client.app)
    assert getattr(anonymous, method)(path).status_code == 403
    assert anonymous.get("/metrics").status_code == 200


def test_at_09_12_enqueue_failure(env):
    def broken(*a):
        raise ConnectionError("redis down")

    env.delay = broken
    response = env.client.post("/validation/run", json=env.body())
    assert response.status_code == 503
    row = env.sessions().query(ValidationRun).one()
    assert row.status == "failed" and "redis down" in row.error_message


def test_task_marks_crash_as_failed(env, monkeypatch):
    run_id = env.client.post("/validation/run", json=env.body()).json()["validation_id"]

    def no_provider():
        raise RuntimeError("no database")

    monkeypatch.setattr(tasks, "SharedTimescaleProvider", no_provider)
    with pytest.raises(RuntimeError):
        tasks.run_validation_task.run(run_id)
    row = env.sessions().get(ValidationRun, run_id)
    assert row.status == "failed" and "no database" in row.error_message


def test_task_is_routed_to_its_own_queue():
    from celery_app import celery_app

    assert celery_app.conf.task_routes["validation.run"] == {"queue": "validation"}
    task = celery_app.tasks["validation.run"]
    assert (task.max_retries, task.soft_time_limit, task.time_limit, task.acks_late) == (0, 14400, 15000, True)


def test_pair_symbol_is_accepted_and_kept_in_order(env):
    made = env.client.post("/validation/run", json=env.body(strategy="rv_rsi", symbol="ethusdt|btcusdt"))
    assert made.status_code == 202, made.text
    row = env.sessions().get(ValidationRun, made.json()["validation_id"])
    assert row.symbol == "ETHUSDT|BTCUSDT" and row.strategy == "rv_rsi"
