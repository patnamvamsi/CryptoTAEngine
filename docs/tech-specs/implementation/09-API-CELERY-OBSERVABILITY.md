# 09 — API, Celery, observability (completes v1 engine)

## 1. Router `app/api/routes/validation.py`

All routes depend on `verify_api_key`; include the router in `main.py`. Errors use
`{"detail": {"error": <code>, "reason": …}}`.

| Method, path | Body / query | Success | Errors |
|---|---|---|---|
| POST `/validation/run` | below | 202 `{validation_id,status:"queued"}` | 404 strategy; 409 `duplicate_inflight` with existing id; 409 coverage report; 422 param off-grid, bad timeframe, unknown profile, end ≤ start; 503 queue |
| GET `/validation/{id}/status` | | `{status,stage,stage_note,created_at,finished_at,error_message}` | 404 |
| GET `/validation/{id}` | | full report | 404 |
| GET `/validation` | `strategy,symbol,verdict,limit≤200,offset` | `{items:[summary],total}` | |
| POST `/validation/{id}/approve` | `{actor,reason}` | report with `verdict=approved` | 404; 409 unless verdict is `needs_review` and `run_class` ≠ exploratory; 422 missing actor or reason < 10 chars |
| GET `/validation/profiles` | | list with settings and class metadata | |
| POST `/validation/profiles` | `{parent_id,name,changes,actor}` | 201 profile | 422 list of violations |
| POST `/validation/profiles/{id}/promote` | `{actor,reason}` | profile | 409 not exploratory; 422 loosened rules |
| GET `/ledger` | `symbol` | `{symbol,N,by_strategy:{},by_timeframe:{},latest:[≤50]}` | |
| GET `/costs/profile` | `exchange,profile_id` | cost profile + `assumption: true` | 422 |
| GET `/risk/kill` | | proxy of Decision Engine `GET /oms/kill` (header `X-API-Key`, 2 s) | 503 passthrough on 503, timeout or connection error |

Register `/validation/profiles` routes **before** `/validation/{id}`.

New settings in `core/config.py`: `DE_URL: str = "http://localhost:8003"`,
`VALIDATION_DEFAULT_END: str = "2025-12-31"`, `CODE_SHA: str = ""`.

### Run request

```json
{"strategy":"donchian_breakout","symbol":"BTCUSDT","exchange":"binance",
 "timeframe":"1d","start":"2017-08-17","end":"2025-12-31",
 "profile_id":"baseline","kind":"full","initial_capital":10000}
```
`end` is a date, inclusive of that day (`end_exclusive = end + 1 day`). No window,
grid or iteration fields: those come from the strategy and profile. `parameters` is
accepted optionally and used only as the `base_reference` defaults (must be grid
values). Strategies must be in `SIGNAL_REGISTRY` (legacy ones → 422 `legacy_strategy`).
Duplicate = same strategy, symbol, exchange, timeframe, start, end, profile, kind with
status queued or running.

### Approve

Sets `verdict`, `verdict_by`, `verdict_reason`, writes `validation_audit` with before
and after. It is the **only** verdict mutation.

## 2. Celery — `app/validation/tasks.py`

```python
@celery_app.task(bind=True, name="validation.run", max_retries=0,
                 soft_time_limit=14400, time_limit=15000, acks_late=True)
def run_validation_task(self, validation_id: str)
```
- Import in `celery_app.py` next to backtesting tasks.
- Route `validation.run` to queue `validation`; keep existing tasks on the default
  queue. Worker command: `celery -A celery_app worker -Q celery,validation`.
  Update this repo's compose files; the parent `docker-compose.yml` change is reported
  to the owner as a one-line diff, not applied silently.
- Idempotent: a run already `completed` is a no-op; a `running` row older than the time
  limit may be restarted.
- Any uncaught error → `failed`, last 4000 chars of traceback.
- If enqueue fails the API marks the row `failed` and returns 503.

## 3. Observability — `metrics_export.py`

`GET /metrics` (already public in the API-key middleware), Prometheus text built from
database counts (no in-process counters, so API and worker agree):
`validation_runs_total{status,verdict}`, `gate_failures_total{gate}`,
`trial_ledger_rows_total{symbol}`, `validation_stage_seconds_sum/_count{stage}` (store
stage timings inside `sample_disclosure.timings`). Structured log per stage:
`event="validation.stage", validation_id, stage, ms, status`.

## 4. Acceptance tests (`tests/unit/test_api_validation.py`, FastAPI TestClient, SQLite, fake provider, task invoked synchronously)

| ID | Test | Expected |
|---|---|---|
| AT-09.1 | run then poll | queued → completed; report retrievable |
| AT-09.2 | same request while queued | 409 with the first id |
| AT-09.3 | `parameters.entry_days=33` | 422 |
| AT-09.4 | strategy `rsi` | 422 `legacy_strategy` |
| AT-09.5 | approve without reason / on `rejected` / on exploratory | 422 / 409 / 409 |
| AT-09.6 | approve a `needs_review` | approved; audit row |
| AT-09.7 | profile create with unknown key; promote loosened | 422; 422 |
| AT-09.8 | `/ledger` after a manual run and a validation | counts match table |
| AT-09.9 | `/risk/kill` with DE returning 503 and timing out | 503 both |
| AT-09.10 | no API key on every new route | 403; `/metrics` 200 |
| AT-09.11 | coverage below 95% | 409 coverage detail |
| AT-09.12 | enqueue raises | 503, row `failed` |
| AT-09.13 | task args | JSON-serialisable only |

## 5. v1 release checklist (M3)

1. AT-01 … AT-09 pass; slow suite run once with `RUN_SLOW=1`, results attached.
2. Parent baseline unchanged.
3. Integration run AT-08.18 on real data for each of the five strategies on 1d; reports
   saved; runtimes recorded.
4. `README.md` of the repo gains a "Validation" section with two curl examples.
5. Verdicts are reported to the owner as they come out, including rejections.
