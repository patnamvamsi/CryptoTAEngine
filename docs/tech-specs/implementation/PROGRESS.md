# Implementation progress log

Newest entries are at the bottom of the log. The status table is the current state.

## Status

| File | Scope | State | Tests |
|---|---|---|---|
| 01 | Foundations | done | AT-01.1–4 pass |
| 02 | Data and time | done; integration not run | AT-02.1–6 pass; 02.7–8 skipped |
| 03 | Indicators | done | AT-03.1–10 pass |
| 04 | Strategy framework and execution | done | AT-04.1–10 pass |
| 05 | v1 strategies and registry | done; one parent test needs your edit | AT-05.1–13 pass |
| 06 | Storage, ledger, profiles | done; integration not run | AT-06.1–11 pass; 06.12 skipped |
| 07 | Statistics and gates | done | AT-07.1–25 pass |
| 08 | Walk-forward and pipeline | done; real-data run not done | AT-08.1–17 pass; 08.18 blocked |
| 09 | API, Celery, observability | done; M3 not complete | AT-09.1–13 pass |
| 10 | WebServer UI | needs owner input first | — |

## Owner decisions

| Date | Decision |
|---|---|
| 2026-12-05 | DEC-03: walk-forward expected-trade floor uses in-sample trade frequency |
| 2026-12-05 | DEC-09: `regime` gate stays strict |
| 2026-12-05 | DoF sample = daily closes; WFE floor 0.50 |
| 2026-12-05 | Deviations D1–D7 accepted |
| 2026-12-05 | Build files 01–05; keep this log |
| 2026-12-05 | "Keep going as long as you don't need my input": continue into 06–09 |

## Log

### 2026-12-05 — start
- Branch `feat/trading-engine`, base `afeabf5`. Nothing committed during the build (not requested).
- Parent-workspace baseline before any change: 16 passed.
- Sign-offs recorded in `00-INDEX.md` §5 and `../00-SHARED-CONTRACTS.md` §9–§10.

### 2026-12-05 — IMP-01 foundations (uncommitted)
- `pytest.ini`, `tests/` harness and synthetic data helpers, `app/validation/schemas.py`.
- Deviation: `pythonpath` also includes `.` so tests can import `tests.helpers`.

### 2026-12-05 — IMP-02 data and time (uncommitted)
- `app/market/{timebase,bars,daily}.py`, `data/providers/index_provider.py`,
  `GET /data/coverage?table_kind=daily`.
- Deviation: the bar cache only stores windows that end in the past, so an open window
  cannot serve stale bars.
- **Not verified against the live database** (configured host unreachable: "No route to
  host"). `nse_index_daily` columns were taken from
  `CryptoMarketData/app/ingest/nse_index_daily_ingest.py`. AT-02.7 and AT-02.8 not run.
- Risk found: `data/nse_holidays.py` lists holidays for 2024–2026 only. For earlier years,
  daily coverage counts holidays as missing days and can fall just under the 95% threshold.
- Two errors in my own new tests (date strings) were fixed; no expected value changed.

### 2026-12-05 — IMP-03 indicators (uncommitted)
- `app/indicators/{core,rolling_daily}.py`.
- A window of identical values is treated as zero width in Bollinger, %b and CCI, so
  rounding cannot create a spurious width.

### 2026-12-05 — IMP-04 framework and execution (uncommitted)
- `strategies/signals/base.py`, `execution_sim/{costs,records,window,simulate,bt_executor}.py`.
- Backtrader and the reference simulator agree on 20 random scripts of 2000 bars.
- Choices not fixed by the spec: window rules live in a shared `execution_sim/window.py`;
  legacy-shape metrics prepend the initial capital to the daily equity series so the first
  day's move is counted.

### 2026-12-05 — IMP-05 v1 strategies (uncommitted)
- Five signal models, `strategies/signals/registry.py`, `backtesting/signal_run.py`;
  task, route, model and cache-key changes. Repo tests: 110 passed, 2 skipped.
- Parent regression: **15 of 16**. `tests/unit/test_strategy_registry.py::
  test_get_backtest_strategies_endpoint` expects exactly three strategies. As 01 §5
  requires, not edited. Proposed change: `assert ids[:3] == ["rsi", "macd", "bollinger"]`.
  RSI goldens are unchanged. `StrategyType` is kept as the legacy list; requests now
  accept any registered id.
- Additions beyond the spec: cache key also includes initial capital;
  `BacktestResult.profit_factor` may be null (a run without losses failed response
  validation); `cost_note` added to the response model; the result reports available
  warm-up bars; NSE warm-up reaches back 1.5x calendar days.
- Existing bug seen, **not fixed** (legacy path): a cached legacy result carries the
  engine's own job id, so the returned `job_id` has no database row. Signal runs set the
  database id.
- **M1 not complete:** the manual BTCUSDT 1d 2019–2025 backtests and the five-trade chart
  spot-check need the database.

- PERF-1 measured: one backtrader run over 73,000 hourly bars takes about 4.8 s (limit 60 s).

### 2026-12-05 — IMP-06 storage, ledger, profiles (uncommitted)
- `validation/{store,ledger,profiles,recording,stats}.py`, `migrations/001_validation.sql`.
- Manual backtests and both optimisation paths now write the trial ledger; a failed write
  fails the task. `main.py` registers the tables and seeds the `baseline` profile.
- Repo tests: 139 passed, 3 skipped. AT-06.12 (Postgres) not run.
- Choices: ledger `sharpe_net` is the annualised daily Sharpe; `record_trial` commits at
  once so a trial survives a later failure.
- Note: the existing `/optimize` background path only logs errors, so a ledger failure
  there is logged, with no job row to mark as failed.

### 2026-12-05 — IMP-07 statistics and gates (uncommitted)
- `validation/{benchmark,montecarlo,regime,sizing,gates,manifest,disclosures}.py`.
- All reference values in the spec reproduced; the statistics and gate tests passed
  (115). The full suite was next run during IMP-08.
- Choices: a gate that raises unexpectedly becomes NA with the error; a gate list missing
  any of the 16 gates can never be `approved`; when the sizing fraction equals the cap,
  the binding term is reported as `leverage_cap`.

### 2026-12-05 — IMP-08 walk-forward and pipeline (uncommitted)
- `validation/{windows,runner,wfa,timescale,trials,pipeline}.py`; `tests/helpers/{provider,
  validation_setup}.py`; `tests/unit/{test_walk_forward,test_pipeline,test_trials}.py`;
  `tests/slow/`, `tests/integration/test_validation_integration.py`.
- The causality tests now write `validation/golden_manifest.json`, which the `biases` gate
  reads. Changing strategy code makes the pass stale until the tests are run again.
- Defects found by the new tests and fixed: `backtesting/serialize.py` turned booleans into
  0/1; a failed bootstrap left a half-filled Monte Carlo stage; legacy trial re-runs crashed
  for lack of a feed name.
- **AT-08.16 negative control passed:** 0 of 100 random walks approved (all rejected).
  Most frequent failures: multiple_testing 100, montecarlo 99, benchmark_significance 98,
  timescale_consistency 97. `pbo` is NA in every run.
- Deviation in AT-08.16/17: the walks are generated hourly (3100 days) so that all three
  timescales can be evaluated, and run on the reference simulator.
- AT-08.17 (informative): the trending synthetic series is rejected on `wfa` (efficiency
  0.496, floor 0.50), `timescale_consistency` (drawdown ratio 1.24) and `trade_sample`
  (19 trades). The other evaluated gates pass.
- Choices: walk-forward runs serially; the benchmark stage runs before the trial count
  because its breakout comparison run is itself recorded in the ledger; only `full` runs
  store a verdict; the `sizing` gate is evaluated after the sizing stage.
- Performance on synthetic data, in-memory provider and SQLite (database time excluded):
  PERF-2 0.11 s, 51 MB; PERF-3 daily `donchian_breakout` 59 s (limit 20 min); PERF-4 hourly
  550 s (ceiling 14,400 s; preflight estimate 830 s for the walk-forward part).

### 2026-12-05 — IMP-09 API, Celery, observability (uncommitted)
- `api/routes/validation.py`, `validation/{tasks,metrics_export}.py`, `/metrics`, settings
  `DE_URL`, `VALIDATION_DEFAULT_END`, `CODE_SHA`, README "Validation" section,
  `tests/unit/test_api_validation.py`, `tests/unit/test_invariants.py` (INV-2–5).
- This repo's `docker-compose.yml` worker now listens on `celery,validation`.
- **Needs you:** the parent `../docker-compose.yml` was not changed. Without this line,
  validation runs stay queued:
  `command: celery -A celery_app worker -Q celery,validation --loglevel=info --concurrency=2`
- Choices: the start time of a run is kept in `request.started_at`, used to recognise a
  lost worker; the Redis visibility timeout is 15,600 s so a long run is not redelivered;
  the task soft time limit is never swallowed as a stage error.
- With the broker down, enqueueing fails after about 19 s and the API then returns 503.
  Not tested with a live Redis worker (none running here).

### 2026-12-05 — release checks
- Repo suite: 364 passed, 10 skipped (2 slow, 8 integration).
- Slow suite with `RUN_SLOW=1`: 2 passed.
- Integration with `RUN_INTEGRATION=1`: **8 failed**, all because the database host is
  unreachable ("No route to host"). AT-02.7, 02.8, 06.12 and 08.18 (five strategies) are
  therefore unverified.
- Parent regression: 15 of 16 (the expected strategy-list assertion, see IMP-05).
- **M1, M2 and M3 are not complete.** Outstanding: the integration runs, one real full
  validation per strategy with its verdict, the chart spot-check, and the parent test edit.
- To finish once the database is reachable:
  `RUN_INTEGRATION=1 VALIDATION_REPORT_DIR=<folder> ../CryptoPythonenv/bin/python -m pytest tests/integration -s`
  This writes validation and ledger rows to the configured database, and those trials count
  against later runs on BTCUSDT.

## Open points for the owner
- NSE (`zerodha`) strategies run on daily bars only, but the timescale gates need 1h, 4h and
  1d. As specified, an NSE run therefore cannot be approved automatically.
- The existing provider drops the last NSE day of a window when building daily bars from
  minute bars (it treats the day as incomplete). Not changed.
- `data/nse_holidays.py` covers 2024–2026 only (see IMP-02).
- Cached legacy backtests return a job id with no database row (see IMP-05).
