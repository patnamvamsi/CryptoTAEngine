# Implementation progress log

Newest entries are at the bottom of the log. The status table is the current state.

## Status

| File | Scope | State | Tests |
|---|---|---|---|
| 01 | Foundations | done | AT-01.1–4 pass |
| 02 | Data and time | done | AT-02.1–8 pass |
| 03 | Indicators | done | AT-03.1–10 pass |
| 04 | Strategy framework and execution | done | AT-04.1–10 pass |
| 05 | v1 strategies and registry | done | AT-05.1–14 pass |
| 06 | Storage, ledger, profiles | done | AT-06.1–12 pass |
| 07 | Statistics and gates | done | AT-07.1–25 pass |
| 08 | Walk-forward and pipeline | done | AT-08.1–18 pass |
| 09 | API, Celery, observability | done | AT-09.1–13 pass |
| 10 | WebServer UI | done; committed, migrated; live since the 2026-12-05 rebuild (checked 2026-12-20; operator login required) | AT-10.1–10 pass |
| 11 | Wave 2 strategies | done; committed `ac05e87`; live | AT-S.1–9 pass (425 unit) |
| 12 | Wave 3 strategies | done; committed `70f9411`; live | AT-S.10–21 pass (508 unit) |
| 13 | Engine capabilities | C1–C7 and C9 done; C8 partly (see log); committed `8e1101b`; live | AT-13.0–13.16 pass (585 unit) |
| 14 | Wave 4 strategies | done (long only; IM-05 harness only); committed `cbf15dd`; live | AT-14.1–14.10 pass (627 unit) |
| 15 | Wave 5 strategies | done (crypto pairs; NSE not costed); committed `e8ff1e4`; live | AT-15.1–15.9 pass (670 unit) |
| 16 | Backlog strategies | trend batch built (6 of 28, owner-named); committed `08e6671` | AT-S, AT-16.1–2 pass |
| 17 | Data packages | D-05 Binance funding live (CryptoMarketData `39a01fd`); used by pair costs (`f8327d3`) | D1–D4 checks pass |

## Owner decisions

| Date | Decision |
|---|---|
| 2026-12-05 | DEC-03: walk-forward expected-trade floor uses in-sample trade frequency |
| 2026-12-05 | DEC-09: `regime` gate stays strict |
| 2026-12-05 | DoF sample = daily closes; WFE floor 0.50 |
| 2026-12-05 | Deviations D1–D7 accepted |
| 2026-12-05 | Build files 01–05; keep this log |
| 2026-12-05 | "Keep going as long as you don't need my input": continue into 06–09 |
| 2026-12-05 | Take database settings from the `.env` files; apply the parent test and compose edits and run |
| 2026-12-05 | Commit the pending `CryptoWebServer` changes, then build file 10; commit the engine work |
| 2026-12-05 | Commit file 10; run the web migration; restart CryptoMarketData and fill the gaps, then run tests; owner checks signals visually afterwards |
| 2026-12-05/06 | "please proceed now" — proceed from where the previous model stopped; DEC-13 ADAPT choices signed off with this instruction |
| 2026-12-06 | "goahead with wave 3" — build file 12 (six strategies) |
| 2026-12-06 | "i made a little progress when you were away, can you take a look and proceed?" — read as the instruction to continue the uncommitted file 13 work (`Order`, `resolve_fill`) |
| 2026-12-06 | Commit file 13 and the CryptoMarketData fixes (`172790a`, `cd36148`); rebuild the engine containers. "You own the entire codebase." |
| 2026-12-12 | "go ahead with the next steps" after the wave 4 ADAPT items were put to the owner — DEC-13 signed for wave 4: luxor `entry_off` = 1 tick, `cap_off` = 0.25×ATR(48); narrow_range_day `s` = 0.25×rng; build file 14 |
| 2026-12-12 | "keep the 1m floor for 30m and 5m" — wfa/timescale trade floor for 30m and 5m = the 1m floor (100 trades, via nearest-finer fallback); no separate 30m/5m profile entries |
| 2026-12-12 | "commit and push and start working on the next items" — build file 15. Push not possible from this machine (no GitHub credentials) |
| 2026-12-12 | DEC-13 wave 5: log-ratio legs ±0.5 dollar neutral; pairs OLS on log prices. Short legs: `binance:perp` = spot commission/slippage + flat 3 bps/day funding. `statarb_pairs` keeps the 7.5-year IS rule |
| 2026-12-20 | "i agree with your recommendations go ahead": (A) turtle money stop = 2% of the equity at entry, not the initial capital; (B) pair funding on the short leg only; (C) the logged interpretations of files 13, 14 and 15 are accepted; then deploy the file 10 dashboard, add Binance funding history (D-05), and build the file 16 trend batch (`momentum_20`, `ma_single/dual/triple`, `keltner_trend`, `macd_cross`) |
| 2026-12-20 | GitHub: remotes of all three repos switched to SSH (key added by the owner); everything pushed |
| 2026-12-20 | "i agree with your recommendations, go ahead": file 16 trend batch interpretations 1–5 accepted (defaults ma_single 200, ma_dual (19,49), ma_triple (9,19,49); ma_triple stop = 3 x ATR20 at entry; ma_triple keeps the (49,199,399) set and dof 405, so it stays `insufficient_span` on 1d crypto; dof rule as logged; rolling daily bars for keltner/macd); `donchian_pct_stop` stays unbuilt until named |
| 2026-12-20 | "i agree with your recommendations, go ahead": per-trial code version for the trial series cache (deviation from spec 08's single `code_version`); trial counting for the multiple-testing gate still open (no recommendation had been given) |
| 2026-12-20 | "i agree with your recommendations, go ahead": the multiple-testing gate counts distinct signal ideas (trials clustered by daily-return correlation, rho >= 0.7, average linkage; N = clusters + unrunnable trials; S0 from the variance of cluster Sharpes). Deviation from spec 08's raw count. Then keltner_trend and momentum_20 out of sample on ETHUSDT and XRPUSDT |
| 2026-12-23 | "i agree with your recommendations, go ahead": the final multiple-testing rule is accepted (clusters at rho >= 0.7; robust (1.4826 MAD)^2 spread of cluster Sharpes; count and spread from the all-symbol cluster set whenever it is larger). WFE: flag only, no minimum IS return set. Next: the built counter-trend 1d strategies (MR-01, MR-02, MR-06, MR-10) under the current gate on BTCUSDT |
| 2026-12-23 | "review feature/us_equity_load ... see what changes [other services] need ... build accordingly", then "once the builds are complete, merge them all into master and push": us_equity venue in engine and web server; review of the branch in `docs/reviews/2026-12-23-us-equity-load-review.md` |
| 2026-12-23 | "go with the recommendations" on the futures and options rules (`docs/research/2026-12-23-futures-options-backtest-rules.md` §5): roll method A (proxy back-adjust of the stored series), micros by default, T-bill interest on idle cash (load `fed_rate`), options defined-risk only, options fill = next print plus modelled half-spread, minimum DTE 2 |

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

### 2026-12-05 — commits and parent edits
- This repo: `99e3c73` (IMP-01..09), `2adedd9`, `7c21c88`. `../CryptoWebServer`: `5921889`
  (the work that was pending before IMP-10). Nothing pushed.
- `../tests/unit/test_strategy_registry.py` and `../docker-compose.yml` edited as proposed.
  Neither is under git. Parent regression: **16 of 16**.

### 2026-12-05 — database runs
- `../CryptoMarketData/.env` points at 192.168.0.189 (unreachable) and its password is not
  accepted locally. The platform `../.env` works (192.168.0.201 is this machine). The
  engine reads `TIMESCALE_USER`/`TIMESCALE_DB`; the platform file names them
  `TIMESCALE_USERNAME`/`TIMESCALE_MARKET_DATA_DB`, so they were mapped for these runs.
- AT-02.7, 02.8 and 06.12 pass. 06.12 created the validation tables.
- **AT-08.18 as specified fails at preflight** for all five strategies: BTCUSDT 1m coverage
  is 94.3–94.5% (minimum 95%). `binance_btcusdt_kline_1m` is almost empty from 2025-06-21
  to 2025-11-29; every earlier year is at least 99% complete.
- Real runs on data to **2025-06-20** (`VALIDATION_END`, baseline profile, code `2adedd9`),
  reports in `../../validation-reports/2026-12-05-btcusdt-1d-to-2025-06-20/`. Not AT-08.18.

| Strategy | Verdict | Hard gates failed | Walk-forward efficiency | Sharpe (buy and hold) | Deflated Sharpe, N at the time | Runtime |
|---|---|---|---|---|---|---|
| ma_cross | rejected | multiple_testing, wfa, montecarlo | 0.36 | 0.90 (1.09) | 0.91, 36 | 152 s |
| donchian_breakout | rejected | wfa | 0.39 | 1.18 (1.09) | 0.98, 76 | 65 s |
| kestner_volume_reversal | rejected | multiple_testing, wfa, montecarlo | 0.32 | 0.46 (0.84) | 0.36, 91 | 259 s |
| oscillator_regime (2 windows only) | rejected | multiple_testing, wfa, benchmark, montecarlo, regime, single_trade, costs | -2.39 | -0.08 (1.18) | 0.12, 98 | 115 s |
| tsmom | rejected | multiple_testing, wfa, montecarlo, single_trade | 0.17 | 0.60 (0.69) | 0.30, 104 | 304 s |

- The database now holds 5 completed and 5 failed (preflight) validation runs and 104 trial
  ledger rows for BTCUSDT. A rerun on full data adds no trials for the same combinations;
  newly chosen combinations on other timescales would.
- M1 spot check, default parameters, 2019-01-01 to 2025-06-20: backtrader and the reference
  simulator agree for all five; entry and exit fills of five trades per strategy equal the
  first 1m open of the day plus or minus slippage. Signals were **not** compared by eye
  against a chart.

### 2026-12-05 — IMP-10 WebServer UI (uncommitted, `../CryptoWebServer`)
- Django: proxy views, `ValidationJob` with migration `0002`, server-side actor, reason of
  at least 10 characters, strategy list from the engine, `test_settings.py`; 10 tests pass.
- React: `components/validation/`, five dashboard tabs; `npm run build` succeeds.
- AT-10.10 checked in headless Chrome against a local engine with **synthetic** data and
  SQLite: all checklist items passed, no page errors.
- Choices: profile creation has no reason field (the engine accepts none); ids in URLs are
  restricted to letters, digits, `-` and `_`; local history rows are added only when the
  engine list is complete; the regime panel reads the `regime` gate record; the backtest
  form now fills in parameters and timeframes for signal strategies.
- **Needs you:** `manage.py migrate` has not been run against the platform database.
- A first `manage.py check` ran the app's startup hook against the platform database, which
  re-applies the operator password from `.env` (as every app start does). No user created.

### 2026-12-05 — deployment steps and full-period runs
- `../CryptoWebServer` `76706b9` commits file 10. Migration `home.0002_validationjob`
  applied to the platform database.
- Startup does not fill internal gaps (disabled in `main.py`). The kline stream had been
  dead since 2026-12-01 13:40 ("Max reconnections 5 reached"), so `GET /historicalgapdata`
  was called while nothing else wrote to the staging table (282 s), then
  `vritti-market-data` was restarted. BTCUSDT gained 231,849 rows; the tail since
  2026-12-01 was fetched and streaming resumed. About 8,666 minutes are still missing for
  BTC (similar for ETH).
- **All 8 integration tests pass**, including AT-08.18 for all five strategies on
  2017-08-17 to 2025-12-31. Reports: `../../validation-reports/2026-12-05-btcusdt-1d-to-2025-12-31/`.
  These supersede the runs that ended 2025-06-20.

| Strategy | Verdict | Hard gates failed | WFE | Sharpe (buy and hold) | Deflated Sharpe, N | Runtime |
|---|---|---|---|---|---|---|
| ma_cross | rejected | multiple_testing, wfa, montecarlo | 0.36 | 0.83 (0.99) | 0.61, 104 | 468 s |
| donchian_breakout | rejected | multiple_testing, wfa, single_trade | 0.35 | 1.02 (0.99) | 0.77, 106 | 113 s |
| kestner_volume_reversal | rejected | multiple_testing, wfa, benchmark, montecarlo, timescale, single_trade | 0.14 | 0.18 (0.67) | 0.18, 108 | 507 s |
| oscillator_regime | rejected | multiple_testing, montecarlo, regime, single_trade | 34.2 (see below) | 0.61 (0.71) | 0.36, 108 | 195 s |
| tsmom | rejected | multiple_testing, wfa, montecarlo, single_trade | 0.15 | 0.53 (0.57) | 0.34, 108 | 405 s |

- `oscillator_regime` passes `wfa` with efficiency 34 only because its pooled in-sample
  return is close to zero (two of three windows lost money in sample). The gate is built as
  specified; the pass carries no weight.
- Database after these runs: 10 completed and 5 failed validation runs, 108 ledger rows.
- Signal charts for the visual check: `../../validation-reports/signal-charts/`
  (one HTML chart and one trade CSV per strategy, default parameters, 2019–2025).

### 2026-12-05 — CryptoMarketData fixes and candle repair (owner instruction)
- Faults 1–3 below are fixed in `../CryptoMarketData` (uncommitted) and deployed: only closed
  candles are stored, rows are written straight to each symbol's table, a supervisor
  restarts a failed or silent stream and backfills, and `/health` reports `binance_stream`.
  15 tests in `tests/unit/` pass against a disposable TimescaleDB. Previous image:
  `projects-market-data:pre-stream-fix`. Zerodha candle handling is left to the owner.
- `scripts/repair_binance_klines.py` compared every BTC, ETH and XRP candle with Binance:
  132,553 incomplete candles overwritten, 17 junk rows deleted (BTC 2021-04-25 04:01; 16 XRP
  rows before listing), none missing that Binance has. All repaired rows verified.
  Previous values: `../../../../backups/kline-repair-2026-12-05/plan-reviewed.jsonl.gz`
  (`restore --delete-extra` undoes it).
- Default-parameter trades for the five strategies, 2019–2025 on 1d, are unchanged after
  the repair; charts regenerated. The validation reports above were produced before it.

### 2026-12-05/06 — Wave 2 strategies (file 11) and redeploy (owner: "please proceed now")
- **Owner instruction:** proceed from where the previous model stopped. Scope taken: close
  out v1 loose ends, then build Wave 2 (file 11). DEC-13 ADAPT choices (long-only conversion,
  persistent state, TR-09 slope lag L=n) signed off with the instruction.
- **Redeploy:** `vritti-ta-engine`, `vritti-celery-worker`, `vritti-webserver` rebuilt from
  current code and recreated. First live validation runs through the Redis worker succeeded
  (donchian_breakout, ma_cross, tsmom, kestner_volume_reversal, oscillator_regime — full
  battery, 2017-08-17→2025-12-31, on repaired candles). This closes the open point "no
  validation has been run through a live Redis worker".
- **Build fix found during redeploy:** the fresh `vritti-ta-engine` image resolved
  `kombu` to 5.7.0, which requires redis-py ≥ 6.1.0, but `requirements.txt` pins
  `redis==5.0.1` → worker crashed with `VersionMismatch`. Pinned `kombu==5.6.1` (the
  version the host venv uses with celery 5.3.4). Worker now connects and consumes both
  queues (`celery`, `validation`).
- **Wave 2 built (commit `ac05e87`):** four close-based, fixed-parameter (1-combo grid),
  long-only strategies — `momentum_80` (TR-04, Kestner Ch.7), `kestner_ma_system`
  (TR-09, Kestner Ch.8 dual state machine), `ma_confluence` (TR-10, Kestner Ch.8),
  `mas_pullback` (MR-10, Pruitt Ch.3). All four hand-computed fixtures from file 11 were
  verified by hand before coding and pass (`test_at_s1`–`test_at_s4`); causality, parity,
  invalid-parameter, grid-shape, warmup and listing tests pass. Repo unit suite: **425
  passed** (was 364). Parent workspace regression: **42 passed** (the strategy-list test
  now expects the four new ids; `test_at_05_13` updated accordingly).
- **Preregistration notes** written before any validation run: `docs/preregistration/
  {momentum_80,kestner_ma_system,ma_confluence,mas_pullback}.md` (rules, grid, window
  plan, expected result, date). The dof values in the file 11 table (81/166/121/205)
  reproduce the table's window plans exactly via `is_months()` against the baseline
  profile (30/60/42/72 IS months).
- **Manual backtests (test (g)):** submitted for all four on BTCUSDT 1d 2019–2025 through
  the live API; summaries to be attached to the reports when they complete.
- **Ledger effect (expected):** running the Wave 2 strategies on BTCUSDT adds trials to
  `trial_ledger`, which raises the DSR bar for every strategy on that symbol. That is the
  designed behaviour (F-04/F-09/F-10), not a regression.

### 2026-12-06 — Wave 3 strategies (file 12) (owner: "goahead with wave 3")
- **Built (commit `70f9411`):** six close-evaluated strategies — `breakout_atr_stop`
  (TR-02, Kestner Ch.8), `new_volatility_breakout` (TR-11, Kestner Ch.12),
  `saitta_sr` (TR-15, Kestner Ch.8), `adx_di` (TR-18, Pruitt Ch.2),
  `bollinger_trend` (TR-22, Pruitt Ch.2/3), `divergence_index` (MR-06, Kestner Ch.8).
  Grids: all fixed (1 combo) except `new_volatility_breakout` (num: 3) and
  `bollinger_trend` (ma_days: 2). All hand-computed fixtures from file 12 verified.
  Repo unit suite: **508 passed** (was 425). Preregistration notes in
  `docs/preregistration/`.
- **Two spec fixture claims for `adx_di` do not hold** for the Wilder ADX in
  `core.adx` on the described synthetic series (asserted as-built in `test_at_s13`,
  reported to the owner):
  1. "20 flat bars and a close below the prior three → exit" — flat bars preserve the
     +DI/−DI ratio (TR=0 decays numerator and denominator at the same rate), so ADX
     stays pinned at 100 and the DI-flip exit never fires.
  2. "alternating ±1 closes → never enters" — alternating closes make the highs
     monotone, so +DI dominates and −DI stays 0 (dx=100) → the strategy enters.
  The weak-ADX exit path is exercised by the parity/causality tests on random-walk
  data (adx_di trades there: 27 trades on the parity fixture).
- **`divergence_index` `level` parameter:** the spec's `level = -10` is negative; the
  base `_coerce` guard rejects non-positive values, so a scoped override validates this
  one parameter (finite, any sign). The grid range check still enforces `level = -10`.
- **Manual backtests (test (g)):** all six submitted on BTCUSDT 1d 2019–2025 through
  the live API; summaries in `docs/validation-reports/2026-12-06-wave3-manual/`.
- **Ledger effect (expected):** running the Wave 3 strategies on BTCUSDT adds trials to
  `trial_ledger`, raising the DSR bar for every strategy on that symbol (by design).

### 2026-12-06 — Engine capabilities (file 13)
- **Found on arrival:** uncommitted `Order`/`Decision.orders` in `strategies/signals/base.py` and a
  single-bar fill table in `execution_sim/orders.py`; the golden manifest hashes had changed because
  they cover the shared sources. Nothing else of file 13 existed.
- **C1 orders (`execution_sim/orders.py`, `order_sim.py`):** fill table as specified; 1-minute replay
  when `intrabar` bars are given; otherwise worst case (stop before target) with `ambiguous_bars`
  counted; attached protective orders; opposite entry stops cancel each other. When several exits can
  be hit, the one nearer the open goes first. The simulator is `OrderEngine` (bar by bar) and
  `simulate_orders`. Models that need it (orders, shorts, units, session) are routed there by
  `run_model`; every other model still runs the old simulator and backtrader (DEC-15).
- **AT-13.0:** all 15 registered strategies produce identical equity and trades on the order engine
  and on the old reference simulator (tolerance 1e-9); the repo suite and the parent baseline (16) pass.
- **C2 shorts:** targets −1/0/1; `binance:perp` has no defaults and raises `PreflightError` unless
  commission, slippage and `funding_bps_per_day` are all given; a model that can short on a profile
  without funding fails preflight. Funding accrues each bar the position is open at the close and is
  charged to cash and to the trade (`Trade.funding`, included in `net_pnl`). No stored funding series
  yet (needs file 17). The spot profile cost hash is unchanged.
- **C3 units:** `max_units`; each unit is `equity / max_units` **but never more than the cash
  available** (no leverage): a second unit added after a gain is smaller than half of equity. A trade
  for statistics is flat to flat (`make_package_trade`), `ret = Σ net / Σ entry notional`.
- **C4 sessions:** `SessionWindow`, `daily_session_end`; `5m` (288/day) and `30m` (48/day) added to
  `BARS_PER_DAY`, to `EXCHANGE_TIMEFRAMES` (API) and coverage follows. `create()` now refuses a
  timeframe a strategy does not list, so the v1 strategies cannot run on 5m/30m.
- **C5 shadow book (`execution_sim/shadow.py`):** a second `OrderEngine` with its own account.
  Models receive the run's cost profile as `run_cost`.
- **C6/C7 (`execution_sim/multi.py`):** `MultiSignalModel`, `UniverseModel`, `simulate_multi`,
  `simulate_universe`. Bars missing in a leg are skipped and counted (more than 2 % fails). A weight
  that does not change is not traded again, so holdings drift between decisions. Without a
  point-in-time membership table the result carries `biases: survivorship FAIL`. The ledger matches
  `"A|B"` for each leg. **Not wired:** the validation pipeline and API do not yet run multi-series
  or universe strategies, and the regime/benchmark rule ("first leg, zero for market neutral") exists
  as `benchmark_returns` only.
- **C8 components (`strategies/signals/components.py`):** built EX-01…EX-05, EX-07, FL-01…FL-06 and
  OV-12 (rise variant); variants are created by id, e.g. `tsmom+EX-04+OV-12(lookback_days=60)`, with
  their own DoF (base + one per component rule and parameter). Each has a hand-computed fixture and
  all variants pass a causality test. **Not built, because the spec does not define them:** EX-06
  (needs the refit rule), the EX-08 library, the VHF variant of FL-04 (no threshold), OV-09 (how the
  correlation changes trading), OV-12's moving-average variant (no length), OV-10 and OV-11.
- **Interpretations I had to make (please confirm or correct):**
  1. `ATR(20)[entry]` is the ATR at the bar whose open filled the entry; EX-04/EX-05 use ATR(10) the same way.
  2. Protective orders of EX-04/05/07 start working from the bar after the entry fill.
  3. EX-02 blocks re-entry for 5 days only after its own profit exit (the engine now tells models how the last position ended).
  4. EX-05 "best" is the highest high (lowest low for shorts) since entry.
  5. EX-03 adds a unit when the close is above the prior 40-day close high, one per bar, up to `max_units`.
  6. FL-06 with no earlier shadow trade does not take the signal (nothing has lost yet).
  7. FL-01 uses the 40-day high/low of the `high`/`low` series, ties go to the latest bar. FL-03's "100 bars" is 100 days.
  8. PF-04 "change": latest rolling 90-day correlation against the one a full window earlier.
  9. PF-03 uses the sample mean and covariance of daily returns and the pseudo-inverse.
- **Not built (no definition in the spec):** PS-02 volatility sizing and PS-03 comparison report.
- **Tests:** `tests/unit/test_engine_capabilities.py` (AT-13.0–13.15, C9), `tests/unit/test_components.py`
  (AT-13.16). Repo unit suite 584 passed (was 508). Parent baseline 16 passed.

### 2026-12-12 — Wave 4 strategies (file 14)
- **Built:** `donchian_slope`, `turtle_s1`, `turtle_s2`, `momentum_surge` (1d), `luxor` (30m),
  `narrow_range_day` (5m), all long only, all on the order engine; `validation/ga.py` (IM-05 harness).
  Parameters are in bars (`window_unit="bars"`), one timeframe each, binance only.
- **Engine additions:** `Position.qty`; models receive `run_initial`; `ShadowBook.side`;
  `load_bars` labels bars with `symbol`/`exchange`; `market/ticks.py` holds Binance tick sizes
  (checked against `exchangeInfo` 2026-12-12) and refuses unknown symbols; registry `order_level()`
  and `TARGET_IDS` (target-only invariant tests now run on those). Timescale stage: a bars-unit
  strategy reports NA on the other frames, with that reason.
- **Interpretations (please confirm or correct):**
  1. donchian_slope: the arming test's `best_close` is read as `best` = highest high since entry.
  2. donchian_slope/turtles: the channel includes the current bar; ATR10[entry] is at the fill bar;
     stops work from the bar after the entry.
  3. turtle_s1 LTLF: the shadow runs the unfiltered rules from the first bar (warm-up included);
     the real side waits while the shadow holds a skipped trade; the first trade is taken.
  4. turtle money stop uses the run's initial capital (as the spec says); the effect is large, see below.
  5. luxor: the stop and target are attached to the entry, priced from H + tick inside the entry bar,
     then from the fill; the setup stays active after a trade until fast <= slow; the window limits
     entries only.
  6. narrow_range_day: the entry order works from the second bar of the day (open(D) is known only
     then); "after a bar with high > entry + s" counts the entry bar; one entry per UTC day.
  7. GA trials are written to the ledger with context `wfa_is` (in-sample fitness), to avoid a
     schema change.
- **Not built:** short sides (need a funded short profile, file 13 C2), S2 `short_exit_len`,
  turtle pyramiding/N units (not in the boxes), the IM-05 GA strategy (blocked, file 18).
- **Not wired (at cbf15dd):** the validation pipeline did not pass 1-minute bars. Wired on 2026-12-12; see the next entry.
- **Manual backtests (test (g)) and AT-14.9 on real data:** `docs/validation-reports/2026-12-12-wave4-manual/`.
  BTCUSDT 2019–2025: turtle_s2 +1480% (Sharpe 0.99), turtle_s1 +912% (0.93), momentum_surge
  +1622% (0.86), donchian_slope +425% (0.57, MDD −79%), narrow_range_day −32%, luxor −99%
  (costs, as predicted). 1-minute replay vs bar-only, 2024–2025: identical except luxor (84
  ambiguous bars → 2; final 3,347 → 4,015).
- **Owner decision needed:** with capital = initial capital the turtle money stop shrinks as equity
  grows (≈0.2% of price for S1, ≈0.13% for S2 by the end). Current equity would keep it at 2%.
- **Tests:** `tests/unit/test_strategies_wave4.py` (42). Repo unit suite 627 passed; parent baseline 16.

### 2026-12-12 — 1-minute replay in validation (owner: "yes, wire 1m replay into validation")

- **What:** validations of order-level strategies (`order_level(meta)`) on any frame other than 1m
  now load the 1m bars for the whole span in preflight and pass them to every simulation of the run:
  probe, walk-forward IS/OOS and the candidate, base reference, timescale frames, and re-run trials
  of order-level strategies on the same exchange. Target-position strategies load nothing extra.
- **How:** `execution_sim.order_sim.Intrabar` holds the 1m bars as arrays. Each bar's sub-bars are
  found by binary search, giving the same result as the old pandas slice (tested). Built once per run.
- **Trial cache:** replayed trial series get `:intrabar` appended to the cache key's `cost_hash`, so
  replayed and bar-only Sharpes never mix (no schema change).
- **Disclosure:** `sample_disclosure.intrabar_replay` = {frame, minute_bars, ambiguous_bars (still
  ambiguous inside one minute, settled worst case), unreplayed_bars (orders but no 1m bars)}, summed
  over the gate series. `null` for target strategies.
- **Fix found on the way:** the wfa gate and timescale floor read `wfa.trade_floor[timeframe]`, and
  the table has only 1m/1h/4h/1d, so 30m and 5m strategies (luxor, narrow_range_day) got
  `wfa: NA (KeyError '30m')`. Frames without a floor now take the floor of the nearest finer frame
  (1m: 100 trades), the stricter choice. The gate detail says so. Owner decision 2026-12-12: keep the 1m floor for 30m and 5m.
- **Real run (BTCUSDT luxor 30m, 2019–2025, baseline, full):** 3,422,670 1m bars; preflight 48s,
  walk-forward 44s (trial re-run 712s, mostly the 131 ledger rows, unchanged by this work). 19 bars
  stayed ambiguous in the gate series, 0 unreplayed. Rejected (multiple_testing, benchmark,
  montecarlo, regime, single_trade, costs); gate-series Sharpe −5.58.
  Re-run (kind gates) after the floor fix: wfa now FAIL on its merits (pooled IS return < 0, OOS PF
  0.29; 678 OOS trades ≥ the 1m floor of 100); trial re-run 60 ms from the cache.
- **Not changed:** `/backtest/run` still resolves bars without replay (manual backtests).

### 2026-12-12 — Market-data ingest stalled after a host reboot (found while checking D-02)

- Every Binance 1m table ended at 2026-12-08 23:51. `vritti-market-data` restarted on 2026-12-10
  07:34 before Kafka was ready; `initilaise_topics()` raised `NoBrokersAvailable` while `main` was
  imported, so the app never started, but the uvicorn reloader kept the container "Up".
- Restarted on 2026-12-12; the stream supervisor backfilled the gap (6,421 bars per symbol for
  2026-12-08 00:00 → 12-12 11:00, complete). Live candles resumed.
- Fix (CryptoMarketData `2f61914`): startup retries Kafka for about 60 s, then continues without it;
  kline producers that cannot connect disable publishing instead of raising. 3 unit tests.
- Validations or backtests that ended after 2026-12-08 before this fix would have failed coverage;
  none were run.
- D-02 status: BTCUSDT and ETHUSDT 1m from 2017-08-17, XRPUSDT from 2018-05-04, already stored.

### 2026-12-12/13 — Wave 5 strategies (file 15)

- **Built:** `statarb_pairs` (SA-01), `rv_stretch_100` (SA-03), `rv_stoch` and `rv_rsi` (SA-04) in
  `strategies/signals/statarb.py`, as two-leg market-neutral models over symbol `A|B` (a first).
  `statsmodels==0.14.1` added (Engle-Granger `coint`).
- **Engine (file 13 C6 completed):**
  - funding is now charged in the multi-series simulator (it was only checked);
  - a reversal ends one package trade and starts the next (before, a reverse-only strategy was one
    trade for its whole life);
  - `binance:perp` has the owner's defaults (10/5 bps + 3 bps/day).
- **Wired:**
  - validation runs with `A|B`: coverage and loading per leg, perp costs, zero benchmark, BTCUSDT
    regime labels, breakout correlation on leg a, and `sample_disclosure.legs` (funding paid,
    skipped bars, each OOS segment's pair fit);
  - the trial re-run handles two-leg rows;
  - API: `/validation/run` accepts `A|B`, and `/backtest/run` refuses two-leg strategies with 422.
- **Interpretations (please confirm):**
  1. The ledger symbol keeps the request order `ETHUSDT|BTCUSDT`, not sorted as C6 says, so a
     pairs trial can be re-run (the regression is not symmetric). Counting matches by component, so N
     is unaffected.
  2. A pair run's N counts every trial touching either leg (the pair is mined from both series).
  3. With OLS on logs, the leg weights are 1 : β in dollars, scaled to gross 1. The spec's
     `1 : β·pb/pa` is the price-regression form.
  4. Pairs fit on the `train_days` bars before the first traded bar of each run. For OOS segments
     that is the last 252 days of the in-sample window; for in-sample runs it is the 252 days before
     the window. The fit never sees traded bars.
  5. Funding is charged on every open leg, either side (the existing `CostProfile` meaning, as in the
     order engine). Charging the short leg only would halve it. See the sensitivity below.
  6. `rv_stoch`: cross = previous %K ≤ 20 < current (and ≥ 80 > for shorts); %D unused. `rv_rsi` acts
     on levels (< 35, > 65), not crosses; both are reverse only.
  7. Windows are in days (`window_unit="days"`), so the 1h/4h timescale frames run scaled.
  8. NSE (zerodha) is not offered: no short costing there yet.
- **Real data, ETHUSDT|BTCUSDT 1d, 2018-01-01 → 2025-12-31, baseline:**
  `docs/validation-reports/2026-12-13-wave5/`.

  | strategy | verdict | gate Sharpe | OOS trades | base MDD | funding paid |
  |---|---|---|---|---|---|
  | rv_stretch_100 | rejected | −0.33 | 34 | 75% | 3,926 |
  | rv_rsi | rejected | −0.17 | 37 | 74% | 5,831 |
  | rv_stoch | rejected | −0.60 | 101 | 79% | 5,552 |
  | statarb_pairs | failed preflight: `insufficient_span` (0 windows; rule kept) | — | — | — | — |

  - Funding sensitivity (full span, base run; returns at 0 / 1.5 / 3 bps/day):

    | strategy | 0 bps | 1.5 bps | 3 bps |
    |---|---|---|---|
    | rv_stretch_100 | −31% | −52% | −67% |
    | rv_stoch | −6% | −39% | −61% |
    | rv_rsi | −18% | −50% | −70% |

    All three lose even at zero funding, so the funding interpretation does not change the verdicts.
    ETH/BTC trended (about 0.08 → 0.02) instead of reverting.
- **Bug found on the way (pre-existing):** two validations running at once re-ran the same trial and
  both inserted its `trial_series_cache` row. The unique violation failed the trials stage, so the
  rv_rsi run shows `multiple_testing: NA`. The cache insert now ignores duplicates (`ON CONFLICT DO
  NOTHING`), with a test.
- **Not built:** SA-02 and SA-05..07 (file 16, universe and NSE data). `statarb_pairs` has no
  crypto pair with enough span under the kept rule.

### 2026-12-20 — Owner decisions A/B, dashboard check, D-05 funding, file 16 trend batch
- **A (turtle):** money stop = `2% x equity at entry / qty` (`Position.entry_equity`, set by
  the order engine from the equity on the bar before entry). Re-run on BTCUSDT 1d 2019–2025,
  baseline costs (`docs/validation-reports/2026-12-20-trend16/manual/turtle_*.json`):
  S1 54 trades, +971%, Sharpe 0.98, max DD −35.8% (was 75, +912%, 0.93);
  S2 35 trades, +1957%, Sharpe 1.05, max DD −35.0% (was 56, +1480%, 0.99). The stop widens
  as equity grows, so fewer trades are stopped out.
- **B (pairs):** funding is charged on short legs only. Committed `507c6eb`.
- **File 10 dashboard:** already deployed. The running `vritti-webserver` image was built
  2026-12-05 from `76706b9` (file 10) and its bundle has the validation screens; the status
  row was stale. `/backtesting` asks for the operator login. I did not sign in.
- **D-05 Binance funding history** (CryptoMarketData `39a01fd`): `app/ingest/binance_funding.py`
  reads the public `GET /fapi/v1/fundingRate` (no key) into `external_series_daily`
  (file 17 schema): `series_id = binance:funding_8h:<SYMBOL>`, `ts = available_at` = funding
  time, `close` = rate as a fraction, `source = binance:fapi/v1/fundingRate`. Runs on startup
  and at 00/08/16:05 UTC; manual `POST /binance/funding/update[?symbol=]`. `startTime=0`
  returns only the newest rows, so paging starts at 2019-01-01. Re-ingest inserts nothing
  (`ON CONFLICT DO NOTHING`).
  - Backfill: BTCUSDT 7,972 rows from 2019-09-10, ETHUSDT 7,738 from 2019-11-27, XRPUSDT
    7,618 from 2020-01-06 (each perpetual's listing), to 2026-12-19 08:00.
  - Data checks: coverage = rows / expected 8-hourly events = 1.000 for all three; no row with
    `available_at < ts`; 10 random rows per symbol re-fetched from the source match exactly;
    re-ingest inserts 0. Means 3.1 / 3.7 / 3.9 bps per day (long pays), close to the flat
    3 bps/day default. 3 unit tests (paging, resume, idempotence, one bad symbol).
- **Engine use of D-05** (`f8327d3`): two-leg runs load the stored series per leg. A short
  leg pays `notional x sum of the rates whose funding time falls in the bar` (it receives a
  positive rate). Bars before a series starts fall back to the profile's flat rate. The
  disclosure `legs` gains `funding_source` per leg and `funding_flat_bars`. Trial cache key
  suffix `:funding`. Single-leg (long spot) runs are unchanged.
- **Wave 5 re-validated on stored funding**
  (`docs/validation-reports/2026-12-20-wave5-funding/`):
  - OOS Sharpe: rv_stretch_100 0.21 (was −0.33), rv_rsi 0.36 (was −0.17), rv_stoch 0.08
    (was −0.60). All still **rejected** (multiple_testing, wfa, montecarlo,
    benchmark_significance).
  - The short legs received 1.4k–5.0k in funding. Longs paid shorts on average, so the flat
    3 bps/day default had the wrong sign for a perp short.
  - Each validation took about 15 minutes. The trials stage re-runs all 141 ledger trials
    whenever the span or code version changes.
- **File 16 trend batch** (`08e6671`), long only, book grids:
  `momentum_20` TR-03 (dof 21), `ma_single` TR-08 n ∈ {19,39,100,200} (201),
  `ma_dual` TR-08 pairs (9,19),(19,49),(49,99) (101), `ma_triple` TR-08 sets (9,19,49),
  (49,199,399) with a 3 x ATR20 stop (405), `keltner_trend` TR-23 (63), `macd_cross` TR-16 (29).
  Tests: AT-S fixtures and each entry's check, causality, parity, warm-up, AT-16.1/16.2.
  `donchian_pct_stop` (also under TR-08) was not built because it was not named.
- **Trend batch results** (`docs/validation-reports/2026-12-20-trend16/`). BTCUSDT 1d full
  validations, all **rejected**:
  - keltner_trend: OOS Sharpe 1.21, 21 trades.
  - momentum_20: 1.02, 120 trades.
  - macd_cross: 0.95, 86 trades.
  - ma_single: 0.70.
  - ma_dual: 0.33.
  - ma_triple: `insufficient_span`.
  - Buy and hold over the same days: Sharpe 0.99.
  - Every strategy fails `multiple_testing` (DSR ≈ 0, N 148–165) and `benchmark_significance`.
    keltner_trend has the best drawdown (−30% against −77% for buy and hold).
  - Manual backtests (test (g)) are in `manual/`.
- **Interpretations (accepted by the owner 2026-12-20):**
  1. `ma_single` default n = 200; `ma_dual` default (19,49); `ma_triple` default (9,19,49).
     Validation searches the whole grid, so defaults only affect `/backtest/run`.
  2. `ma_triple` ADAPT from file 16: the $3,000 stop is 3 x ATR20 at entry.
  3. `ma_triple` dof counts the (49,199,399) set, so dof = 405. On 1d crypto this is expected
     to be `insufficient_span` (file 16 says so).
  4. dof rule: longest lookback in the grid + 1 per further indicator + 1 per rule.
     `macd_cross` = 26 + 2 + 1. Its warm-up is 35 days (slow EMA, then the signal EMA).
  5. `keltner_trend` and `macd_cross` use rolling daily bars on intraday frames (as TR-22).
     The TR-08 SMAs use days converted to bars (as `ma_cross`). The ATR uses rolling daily bars.

### 2026-12-20 — Faster trials stage (owner: "i agree with your recommendations, go ahead" = option 2)
- **Before:** every trial that missed the cache loaded its own bars. Each load was a full 1m
  query, rebuilt into the trial's timeframe, about 17–25 s. One validation spent about
  15 minutes in the trials stage.
- **Change** (`market/bars.py` `BarPool`, used by `validation/trials.py`):
  - Misses are collected first.
  - Each (exchange, symbol, timeframe) is loaded once from the earliest warm-up start, then
    sliced per trial.
  - One 1m query per symbol feeds every timeframe. The slice uses the provider's own bounds
    and `_aggregate_ohlcv`, so the bars are identical.
  - Not changed: the spec's gate-series span and `code_version` (08 §trials).
- **Live check** (165-trial BTCUSDT ledger, span 2020-01-01 → 2026-01-01, cache bypassed,
  nothing written): all 165 Sharpes equal the cached values from the old code (max
  difference 0.0). 2 one-minute queries instead of 165 loads. 416 s with per-series loading,
  **251 s** with 1m sharing (it was about 15 min including other stages before).
- **Left:**
  - About 4.4 s per 1h trial, which is the Backtrader run itself.
  - A full re-run is still needed whenever the span or `code_version` changes. Spec 08 hashes
    all of `strategies/`, `execution_sim/` and `indicators/`, so adding any strategy file
    invalidates every cached trial. A per-trial code hash would avoid that, but it changes
    the spec. It needed the owner's OK (given; see the next entry).

### 2026-12-20 — Per-trial code version (owner: "i agree with your recommendations, go ahead")
- **Deviation from spec 08, signed off by the owner.** The trial series cache key used one
  hash of all of `strategies/`, `execution_sim/` and `indicators/`. It now uses
  `trial_code_version(strategy)` (`validation/trials.py`), which hashes:
  - all of `execution_sim/` and `indicators/` (shared engine, unchanged scope);
  - the strategy's own module and every file it imports under `strategies/` (lazy imports
    included; package `__init__` files included; `components.py` for `base+FLxx` variants);
  - its registry entry fields that move returns (class, params, warm-up, long_only, legs,
    window unit). The two registry files themselves are left out because they import every
    strategy.
- **Effect:** adding or editing one strategy no longer invalidates other strategies' cached
  trials. Editing shared engine, indicator or signal-base code still invalidates every trial,
  as before. The first validation after this deploy re-runs every trial once (new keys).
- **Tests:** `tests/unit/test_trial_code_version.py` (6 tests on a copied source tree). Full
  unit suite passes. Deployed (ta-engine and celery-worker recreated; worker was idle).
- **Database:** the engine reads `market_data` (platform `.env`), not `market_data_dev1`.
  The compose file's fallback default is still `market_data_dev1`; it only applies if the
  variable is unset.
- **Then decided:** how the multiple-testing gate counts trials (next entry).

### 2026-12-20 — Clustered trial count for the multiple-testing gate (owner: "i agree with your recommendations, go ahead")
- **Deviation from spec 08, signed off by the owner.** N was every ledger trial for the
  symbol (156 on BTCUSDT), so near-duplicate parameter settings each raised the bar.
- **Rule** (`validation/stats.py` `cluster_trials`, `validation/trials.py` `trials_summary`,
  gate in `validation/gates.py`):
  - distance sqrt((1 - rho) / 2) between trials' daily returns over the gate span;
    average linkage; cut at rho >= `CLUSTER_CORR_MIN` = 0.7;
  - pairs with fewer than 60 common days, or a flat series, count as uncorrelated (kept
    apart, the stricter choice);
  - N = clusters + trials that could not be re-run (each its own idea);
  - S0 uses the variance of cluster Sharpes; a cluster's Sharpe is that of the
    equal-weight mean of its members' returns (Lopez de Prado & Lewis 2019);
  - every trial stays in the ledger; the 10% unrunnable rule is unchanged (on raw counts).
- **Interpretation for the owner:** 0.7 is my choice of cut. It is a module constant, not
  a profile setting, because stored profiles are immutable and adding a key would break
  the stored baseline; 1.0 restores one-trial-per-setting counting.
- **Storage:** `trial_series_cache.returns` (BYTEA, migration `002_trial_returns.sql`,
  applied by `create_validation_tables`) holds each trial's daily returns. Rows from before
  are re-run once and completed in place (upsert).
- **Report:** `multiple_testing` gains `N_raw`, `cluster_corr_min`, `cluster_sizes`; the
  gate detail names both counts.
- **Tests:** `tests/unit/test_trial_clusters.py` (7), cache completion test; AT-08.15 now
  checks N_raw = 25 and 1 <= N <= 25. Full unit suite passes. Deployed.
- **Live runs blocked by the database copy (2026-12-20 12:48 UTC).** The BTCUSDT re-runs of
  keltner_trend and momentum_20 failed at the first ledger write: in `market_data`,
  `trial_ledger` has no `uq_trial` unique constraint, so `ON CONFLICT (strategy, symbol,
  timeframe, params_hash)` is refused. `market_data` holds a copy of the `market_data_dev1`
  tables (same 166 ledger rows) without most unique/check constraints and secondary
  indexes: 97 fewer than dev1. Engine tables affected: `trial_ledger` (uq_trial, context
  check, idx_tl_symbol), `validation_runs` (4 checks, 3 indexes), `validation_profiles`
  (name unique, status check), `backtest_runs`, `optimization_runs`, `data_cache`,
  `live_trades` indexes. Others: `symbols` (primary key and unique), `oms_orders`,
  `oms_fills`, `signal_intents` uniques, Django auth/webserver tables, kline indexes on
  some symbols. Nothing was written by the failed runs (ledger still 166). Waiting on the
  owner, who is migrating the database, before restoring constraints (done 2026-12-21; see
  the next entry).

### 2026-12-21 — market_data repairs, clustered gate on live data, ETH/XRP out of sample
- **Repairs (owner: "i agree with your recommendations, go ahead").** On `market_data`,
  engine tables only: the 8 unique/check constraints and 16 indexes missing from the copy
  were restored from `market_data_dev1` definitions (existing rows checked first: no
  duplicates or bad values). `live_trades.order_id` unique was left for the owner. Then the
  BTC runs passed, but the ETH/XRP runs hit duplicate ids because `trial_ledger_id_seq` was
  at 61 (max id 760; the copy did not carry the counter). Set to max(id). Other sequences on
  engine tables are fine (their tables are empty). Other services' tables are untouched.
- **Results** (`docs/validation-reports/2026-12-21-clustered-oos/`): all six runs rejected.
  - BTC: keltner_trend 1.21 vs buy-and-hold 0.99, momentum_20 1.02. N 25 effective of 165.
  - ETH: keltner_trend 0.82, momentum_20 0.91 vs buy-and-hold 1.05. alpha t < 0.6; WFA and
    Monte Carlo fail.
  - XRP: keltner_trend 0.42, momentum_20 0.71 vs buy-and-hold 0.90. Monte Carlo fails.
  - Neither edge carries from BTC to ETH or XRP.
- **What the clustered count did:**
  - BTC: N fell from 165 to 25, but S0 rose from 0.247 to 0.353 daily. Eight luxor/30m
    losers (daily Sharpe about −0.4) form 6 clusters and set the trial variance. keltner
    fails DSR 0.95 under every variant checked (raw, clustered, MAD-robust, without luxor).
  - Small ledgers: one cluster gives variance 0 and S0 = 0 (XRP momentum_20 passes DSR with
    7 raw trials).
  - Both points need owner decisions: a variance estimator, and a floor for small ledgers.

### 2026-12-21 — Robust trial spread and all-symbol pool (owner: "do not wait for my approval")
- **Rule now** (`validation/stats.py` `robust_variance`, `validation/trials.py`
  `trials_summary` and `all_symbol_series`, `deflated_sharpe(variance=)`):
  - spread = (1.4826 x MAD)^2 of cluster Sharpes (plain variance if the MAD is 0);
  - N and the spread come from every symbol's clusters (latest cached series of each ledger
    trial at its current code version) when they outnumber this symbol's clusters.
- **Why the pool always applies:** with N = 1 the expected maximum is 0 whatever the spread
  (XRP momentum_20 passed that way). An interim threshold of 5 own clusters let ETH (6)
  use its own narrow spread (DSR 0.93 for momentum_20 despite trailing buy-and-hold).
  Strategies reach a symbol after being tried on others, so the larger set is the honest one.
- **Effect** (`docs/validation-reports/2026-12-21-clustered-oos/`): N = 27, S0 = 0.0797
  daily for every symbol. DSR: BTC keltner 0.22, momentum 0.11; ETH 0.04 and 0.06; XRP 0.01
  and 0.02. All six rejected. A daily Sharpe of about 0.115 (2.2 a year) is needed to pass.
- **Tests:** 11 more in `tests/unit/test_trial_clusters.py`; full suite passes; deployed.
- **Flagged for the owner (not changed):** WFE blows up when pooled IS return is near zero
  (XRP keltner_trend: IS +0.19%, WFE 2125, `wfa` PASS by the spec formula). A minimum IS
  return needs an owner number.

## Market-data faults found (as first reported; see the entry above for fixes)
1. **The live stream stores unfinished candles.** `get_streaming_kline.py` writes every
   kline update without checking the closed flag, and `ON CONFLICT DO NOTHING` keeps the
   first one. A candle streamed after the restart (2026-12-04 22:35 sample) held 0.9% of
   Binance's volume; backfilled samples match exactly. This continues now. Gap filling
   cannot repair these rows because they already exist. In the validation span the effect
   seen is limited to some days in late 2025 and the hours before the June 2025 outage.
2. **Candles with another symbol's price:** BTCUSDT 2021-04-25 04:01 (low 1.05); XRPUSDT
   2024-05-06 22:54 and 2025-06-21 14:20; a few junk XRP rows before 2018-05-04. A likely
   cause, from reading the code but not reproduced: all symbols share `temp_kline_binance`.
   For the same reason `/historicalgapdata` should not be called while the stream runs.
   In-memory test: correcting the BTC candle changes no decision of any strategy, across
   every grid combination, on 1d, 4h and 1h.
3. The stream stays dead after five failed reconnections while `/health` reports healthy.
4. After the restart, Zerodha services did not start (access token expired).

### 2026-12-23 — Final rule accepted, WFE flag, counter-trend batch (owner: "i agree with your recommendations, go ahead")
- **WFE flag:** `_wfa` appends "WARNING: WFE unstable" to the gate detail when the pooled IS
  annual rate is below 1%. Flag only: verdicts unchanged, no profile key added (adding one would
  change the baseline profile and every stored profile). A minimum IS return stays the owner's call.
- **Counter-trend batch** (`docs/validation-reports/2026-12-23-counter-trend/`): MR-01, MR-02,
  MR-06 and MR-10 on BTCUSDT 1d; all rejected (DSR 0.001, 0.13, 0.03, 0.32). Monte Carlo and the
  regime gate fail on all four, besides multiple testing. mas_pullback adds a cluster: N = 28.

### 2026-12-23 — US equities venue (`us_equity`) in the engine and web server
- **Source:** CryptoMarketData's `us_equity_ohlcv` (1m, extended hours, prices not adjusted) and
  `us_symbol_catalog`, read only. Review of the branch: `docs/reviews/2026-12-23-us-equity-load-review.md`.
- **Engine** (`app/data/us_market.py`, provider branch): regular-hours bars aggregated in SQL
  (1d over 9 years of AAPL: 6.7 s), buckets anchored at the open, NYSE calendar (2019-2024 trading
  day counts match), coverage in sessions, `us_equity:cash` costs, long only, whole shares, SPY
  regime labels, timeframes 1h/4h/1d, `/data/symbols` and `/data/corporate-actions`.
- **Interpretations (reversible):**
  1. Regular hours only (09:30-16:00 ET; 13:00 on early closes).
  2. Intraday buckets anchored at the open (the last one of a session is shorter).
  3. Coverage in sessions, not minutes (a minute without a trade has no bar in this source).
  4. Costs: 1 bp commission plus 5 bps slippage.
  5. Order-level (wave 4) and two-leg (wave 5) strategies are not offered on us_equity.
  6. Regime labels come from SPY.
  7. **Probable splits block a validation.** A split is inferred from an overnight gap within 3%
     of a split ratio. Prices are unadjusted and the database has no US corporate actions.
- **Trial cache rebuilt:** the US edits to `execution_sim/` changed every trial's code version (as
  designed), so keltner_trend was re-run on BTC/ETH/XRP to refill the cache before the SPY run.
- **First US validation:** keltner_trend on SPY 1d (2005-2025) ran through every stage
  (timescale 1h/4h/1d, regime, costs); rejected (benchmark t = -0.01, Monte Carlo).
- **Web server:** US charts (equities in regular hours; futures in all hours), catalog symbol search,
  US options in the validation and backtest forms, a read-only "US Markets" admin tab. The kline
  table name is now validated (it was formatted into SQL from request input).
- **Needs the owner:** a source of US splits and dividends; a US broker for live trading;
  whether to backtest futures and options (rolls, multipliers).

### 2026-12-23 — US splits and dividends, clean-install seeding (owner: "US splits and dividends … Fix all the problems you encounter")
- **Corporate actions:** Yahoo via yfinance into `us_corporate_actions` (CryptoMarketData), active
  symbols, weekly refresh. Interpretation 7 above is replaced: bars are back-adjusted for
  splits (prices and volume) and cash dividends (prior-close factor, total return), anchored at
  the request's end (`US_ADJUST_DIVIDENDS`, default true). The split preflight now runs on
  adjusted bars and refuses only gaps no recorded action explains (delisted symbols).
- **Data fault found and handled at read time:** h0d4r1 stock minutes are split-adjusted
  (through 2026-10-23), mito0o852 is raw, and the gap fill had mixed them inside sessions (NVDA:
  40x and 10x gaps on non-split days). Bars now take one source per session; h0d4r1-only sessions
  are converted back with the recorded splits. Rows are unchanged (compressed chunks cannot be
  updated on TimescaleDB 2.6). Same rule in the web server.
- **Check:** AAPL, NVDA, TSLA, SPY, KO 2018-2025 1d: no split-like gaps left after adjustment.
- **Speed:** JIT off on TimescaleDB connections (an 8-year bars query: 52 s, 49 s of it JIT; now ~4 s).
- **Clean install:** `python -m app.us_market.seed all` in CryptoMarketData (`docs/US_SEED.md`);
  the existing load is adopted (411 + 37,482 files, equal to the pinned Hub listings).
- **SPY result unchanged in kind:** SPY has no splits since 2005; with dividends folded in its
  returns rise by the yield, so earlier SPY verdicts were on price-only returns.

### 2026-12-23 — US futures backtests (`us_futures`, owner decisions 1-3)
- **Data:** CryptoMarketData now loads h0d4r1's daily `fed_rate` series into `us_rates`
  (US3M = 3-month T-bill; 1989-12 to 2026-10). `us_futures_ohlcv` ES/NQ stay as stored.
- **Rolls (F1-A):** `data/us_futures.py` detects each quarterly roll from the data: roll day =
  the trading day in [expiry-8, expiry-3] with the largest change in the future/ETF ratio
  (SPY for ES, QQQ for NQ; ETF dividends removed); roll minute = 00:00 UTC of that date when the
  future jumps there by at least half that change, else the session open before it. Measured:
  the vendor rolled at 00:00 UTC on the Friday 8 days before expiry until mid 2022, then at
  00:00 UTC Monday / the Sunday 18:00 ET open of expiry week. 42 rolls each for ES and NQ
  2016-2026; ES gaps -0.3% to +0.2% before 2022, +0.8% to +1.2% from 2022-12; NQ positive
  except 2020-21. Each roll is stored once in the engine's `futures_rolls` table; inspect with
  `GET /data/futures-rolls`.
- **Interpretation (reversible): ratio, not difference, adjustment.** The doc proposed
  difference adjustment; with 2023-26 gaps of 50-70 points it raised ES 2016 prices by ~40% and
  understated early percentage returns (MES + T-bill 12.7%/yr against SPY total return 15.2%).
  Ratio adjustment keeps every percentage return exact: MES + T-bill 14.83% vs SPY 15.21%, MNQ +
  T-bill 20.55% vs QQQ 20.80% (2016-06 to 2026-10; the 0.25-0.4%/yr left is the futures'
  financing premium over T-bills). Contract counts far back are sized on adjusted prices
  (ES 2016: cumulative factor 1.146), which only moves whole-contract rounding.
- **Bars:** CME trade dates (18:00 ET opens the next day; minutes on an NYSE holiday join the
  next trading day), adjusted per roll segment in SQL before aggregation so a bar spanning a
  roll is right. Strategies run on 1d only for now: intraday futures bars would put the Sunday
  evening session on a UTC Sunday in the daily statistics.
- **Account (order simulator):** contracts MES, MNQ (defaults), ES, NQ; whole contracts at
  1x notional (`US_FUTURES_LEVERAGE`); commission per contract per side (0.62 micros, 2.25
  minis); slippage 1 tick in regular hours, 2 overnight (daily bars fill at the 18:00 ET open);
  one extra round trip per roll carried; US3M interest on equity from the trade start;
  liquidation at the next open below 7% maintenance margin (initial 8%). Cost profile
  `us_futures:futures` (bps 0, `contract_cost_scale` 1). Shorts need no funding.
- **Pipeline:** preflight refuses capital below one contract's notional; the benchmark is the
  adjusted future held long plus T-bills (F7); regime labels from the future; no 1m replay.
  All single-series day-window signal strategies fit the venue (they are all long only today).
- **Not built:** GC, SI, VIX (one year of data or less), intraday futures timeframes, options.
- Web server: US FUTURES in the validation and backtest forms (contract list, 1d, capital
  default $100k).
- **First live run** (`6364e724…`, tsmom MES 1d 2016-06-01 to 2026-10-16, $100k, 80 s):
  `needs_review`. Passed dof, multiple testing (DSR 0.96), walk-forward (WFE 0.61, OOS PF 1.81),
  benchmark (beta 0.39, alpha 2.1%/yr), bootstrap, regime, single trade, costs (cost share 1.4%),
  biases. Failed: timescale (1h is not offered on us_futures - like NSE, a futures run cannot be
  approved automatically until intraday futures bars exist), benchmark t-stat 0.69, 26 OOS trades.
  Manual backtest ma_cross MNQ 2018-2025: +104%, 28 trades; legacy `rsi` refused on us_futures.
  The sizing report counts whole contracts (fixed after the first run reported index units).

## Open points for the owner
- ~~The running `vritti-ta-engine`, `vritti-celery-worker` and `vritti-webserver` containers
  still use old images~~ — **done 2026-12-05/06**: rebuilt and recreated; worker consumes
  both queues; first live validation runs completed (see log).
- ~~No validation has been run through a live Redis worker~~ — **done**: five full
  validations ran through the live worker on repaired candles (verdicts in the log above).
- NSE (`zerodha`) strategies run on daily bars only, but the timescale gates need 1h, 4h and
  1d. As specified, an NSE run therefore cannot be approved automatically.
- The existing provider drops the last NSE day of a window when building daily bars from
  minute bars (it treats the day as incomplete). Not changed.
- `data/nse_holidays.py` covers 2024–2026 only (see IMP-02).
- Cached legacy backtests return a job id with no database row (see IMP-05).
- **Wave 2 manual backtests (test (g))**: done; summaries in
  `docs/validation-reports/2026-12-06-wave2-manual/`.
- **Wave 3 manual backtests (test (g))**: done; summaries in
  `docs/validation-reports/2026-12-06-wave3-manual/`.
- **Wave 4 manual backtests (test (g))**: done; summaries in
  `docs/validation-reports/2026-12-12-wave4-manual/`.
- **Next in build order:** file 15 is done (2026-12-13). File 16 strategies are built only when
  named (trend batch built 2026-12-20); file 17: D-05 Binance funding done, other packages need
  the owner's provider choices; file 19 comes after an approved strategy (none approved yet).

### 2026-12-24 — US futures intraday bars (1h, 4h)

- `us_futures` now offers 1h, 4h and 1d. Intraday buckets are anchored at the 18:00 ET Globex
  open and labelled with their real UTC open (RTH/ETH slippage is decided per bar).
- **Days are CME trade dates.** Daily returns, daily equity, daily bars for the benchmark and
  regime split, the end-of-day flag and the WFA day check all go through
  `market/daily.py day_labels(index, exchange)`: UTC date elsewhere, trade date on us_futures
  (18:00 ET opens the next trading day; holiday sessions join the next one). Without it an
  intraday session was cut at UTC midnight and the Sunday open made a day of its own.
- **Window edges are session opens.** `period_edge(ts, exchange)` moves a period boundary at
  00:00 UTC to the session open of that trade date (18:00 ET the evening before) for WFA
  segments and trial series, so no session is split between two windows. Daily runs select
  the same bars as before.
- DST: in November the two real 01:00 ET hours share one local bucket and form one bar.
- Check on market_data: MES 1h 2016-06-01 to 2026-10-16 = 61,259 bars (5.6 s); grouped by trade
  date they equal the stored daily bars on all 2,609 sessions (high and close difference 0.0),
  no weekend days. 4h likewise.
- Web: US FUTURES offers 1h/4h/1d in both forms.
- Fix: the T-bill rate lookup assumed one bar per day (`daily_rates` reindex on duplicate days).
- **Live runs (tsmom MES 2016-06-01 to 2026-10-16, $100k):**
  - 1d (`faf65c27`): timescale gate now PASS (1h Sharpe 0.81, 4h 0.81, 1d 0.76), consistency
    PASS. Verdict `needs_review`: benchmark t-stat 0.69, 26 OOS trades, sizing.
  - 1h (`40701e81`): timescale PASS (0.71 / 0.69 / 0.72), 116 OOS trades, WFE 0.60. Verdict
    `rejected`: deflated Sharpe 0.948 < 0.95 (8 trials on MES by then).
  - Sizing FAIL on both is genuine: the risk-based size is $13-21k of notional, below one MES
    (~$33k), so $100k cannot hold one contract at that risk budget.

### 2026-12-24 — US options backtests (owner decisions 4-6)

- New venue `us_options` (SPY, QQQ, IWM; 1h/4h/1d). The signal strategy runs on the
  underlying's adjusted regular-hours bars exactly as on us_equity; each of its positions is held
  as one options structure (`execution_sim/options_sim.py`, rules in `data/us_options.py`).
- Plan (request field `options`, every field a trial parameter stored as `opt_*` in the ledger):
  structure `call_debit_spread` (default) / `long_call` / `put_credit_spread` (short positions
  take the mirror), expiry nearest the middle of [dte_min, dte_max] (default 20-45, never under
  2), strike nearest raw close x (1 +/- otm_pct) (default ATM), second leg width_pct further out
  (default 2%), max loss per trade risk_pct of equity (default 10%).
- Fills: first print of each leg within 15 minutes of the decision bar's open (else the entry is
  dropped), plus a half-spread of max(tick, 2% of premium), ticks $0.01 under $3 and $0.05 above (changed to max($0.01, 1%) the same day, below)
  (research O2). Commission $0.65 + $0.03 fees per contract per side. Exits take the first print
  from the decision (late exits counted). `contract_cost_scale` scales all of these.
- Expiry day: closed from 15:45 ET at the first print, else at intrinsic from the close; rolled at
  the next bar while the signal holds. Early assignment of short legs (call before ex-dividend with
  extrinsic < dividend; put with no extrinsic) settles the structure at intrinsic. Intrabar
  (stop/limit) fills of the underlying act at the next bar's open. Cash earns US3M T-bills.
  Splits inside the window are refused.
- Contract selection uses only the previous session's prints (>= 10 bars and 200 contracts) and
  the raw close of the decision bar: no look-ahead.
- Data access: `us_options_ohlcv` chunks are compressed and segmented by underlying only, so a
  query costs ~0.1 s per weekly chunk touched whatever the filter (measured: one contract over
  130 days 2.8 s; strike compared as float 14 s). Both legs load in one query from a week before
  entry to expiry, cached per process. SPY tsmom 1d 2023-2025: 43 s cold, 0.1 s cached.
- First look (SPY tsmom 1d 2023-2025, $100k, default plan): +43.9%, 26 structures (13 rolls),
  3 assignments, 2 entries dropped for no print, half-spread charges $32.3k vs commission $1.4k.
  The research doc's 2% half-spread is likely several times SPY's real near-money spread; it is
  the approved conservative default and can be scaled by profile (`contract_cost_scale`).
- Manual backtests: `parameters` may carry `opt_*` keys on us_options; results include an
  `options` block. Legacy strategies are refused on us_options.
- Fixes after the first live validation (`cb8ca546`, rejected, exposure 19% vs the underlying's
  ~70%): (1) the selector gave up when the preferred expiry had no liquid second leg - it now
  tries expiries in order of preference, each leg within 1% of the underlying of its target; the
  early data is thin (SPY 2019: ~45k contracts on the busiest monthly expiry a day); (2) a
  structure not filled, expired or assigned while the underlying is still long is tried again at
  every bar's open (the research doc dropped the signal). SPY tsmom 1d 2019-2020: exposure 64.6%
  vs 68% underlying, 18 structures (13 rolls). Windows before 2014-06-02 are refused.
- **Live validation after the fixes** (`52ef6f6d`, tsmom SPY 1d 2016-06-01 to 2025-12-31, $100k,
  default plan, 9.6 min): `rejected`. Reference run +55.7% (SPY held +94.6%), exposure 76.5%,
  max drawdown 58.9%, 100 structures. OOS: 61 trades, PF 0.99, WFE 0.62, beta 0.76, alpha
  -7.1%/yr, cost share 30%; timescale 1h -0.22 / 4h -0.03 / 1d 0.14. Passed dof, biases, trade
  sample, tail. A window starting 2013-01-01 is refused at preflight (option prints from 2014-06).
- **Half-spread lowered to max($0.01, 1% of premium)** (owner decision after
  `docs/research/2026-12-24-options-spread-measurement.md`: 2% was above the measured upper bound
  almost everywhere; 1% is about that bound for 2015-21). SPY, QQQ and IWM trade in cents at every
  price, so the $0.05 tick over $3 is gone. The costs gate on us_options now also requires net PF
  > costs.pf_min with every trade's costs doubled (`us_options.COST_STRESS`, research O2's stress);
  a constant, not a profile key, so stored profiles stay unchanged.
- **Live validation at 1%** (`adbbfb0d`, same request as `52ef6f6d`, 8.1 min): `rejected` on
  multiple_testing, benchmark, montecarlo, single_trade, costs. Reference run +145.7% (was +55.7%;
  SPY held +94.6%), Sharpe 0.48, max DD 53.6%. OOS: PF 1.17 (net), 0.97 at double costs; WFE 0.85;
  alpha -0.9%/yr, beta 0.79; cost share 16% (was 30%). Now passing: wfa, timescale (1h/4h/1d all
  positive), regime, sizing.

### 2026-12-25 — US batch validation (21 strategies x SPY/QQQ/IWM/MES/MNQ, options shortlist)

- 109 validations, none approved; see `docs/validation-reports/2026-12-25-us-batch/`. Multiple
  testing failed 105. `momentum_20` MNQ passed every hard gate (needs_review on sizing: one
  contract > 1% risk at $100k), then fell to DSR 0.929 (`rejected`) once the batch's own trials
  were in the pool. No options expression passed.
- Fixes: `ma_confluence` band-start KeyError (453e535); trials-stage N race between parallel
  validations of one symbol (73bf5f8).
- **2026 holdout, momentum_20 MNQ** (pre-registered in 8254823; `docs/validation-reports/2026-12-25-mnq-holdout/`):
  the rule passed (net +$2,389, PF 1.04 on trade returns, 12 trades) only through T-bill interest
  on collateral; trade P&L -$735, dollar PF 0.93, MNQ held +14.5%. Verdict stays `rejected`.

### 2026-12-25 — Cross-asset ETF trend test, forward test frozen (owner: "keep going where you dont need my input")

- Owner: turtle money stop = current equity. Already the rule since 2026-12-20 (2% x equity at
  entry, decision A); no change.
- **ETF trend test** (pre-registered in 37ce372; `docs/validation-reports/2026-12-25-etf-trend/`):
  time-series momentum (12-month sign, EWMA vol, 10% vol target, gross <= 2, monthly, 5 bp) on 21
  total-return ETFs covering equities, bonds, REITs, commodities and currencies. **FAIL**: 2013-2026 excess Sharpe
  0.19, bootstrap p 0.24 (2008-2012: 0.43). Hedged 2008 (+12%) and 2022 (+18%); as a 20% sleeve next
  to SPY it cut max DD from -33.8% to -27.7% but moved the Sharpe only from 0.78 to 0.80. Dropped, not tuned.
- **Forward test frozen** (`docs/validation-reports/2026-12-25-forward-test/`): candidates by
  rule (latest official validation, <= 1 hard fail, DSR >= 0.90): `ma_single` MES, `tsmom` MES 1h,
  `momentum_20` MNQ, at their last WFA parameters. Forward window from 2026-10-22, verdict
  after 12 months on trade P&L excluding interest. Blocked until futures bars after 2026-10-20
  are loaded.
- Data note: `us_equity_ohlcv` holds 82k symbols (8.7 bn 1m rows, 138 GB) including delisted
  names (LEH, BSC, CFC, FNM), so a point-in-time universe is possible without D-08, but tickers
  are reused across companies (WB, FB, META, LU) and a daily build needs a full scan.
  Not started: that is the owner's call while the market-data DB work is under way.

### 2026-12-28 — Cross-sectional stock momentum test, h0d4r1 loader fix (owner: "go ahead with the momentum test", "go ahead with A–D and the loader fix")

- **Daily bars for all 82k US symbols** (`scripts/build_us_daily.py`, read-only, into the
  git-ignored `data/us_daily/`): 80.9M daily RTH bars from 81,902 symbols (462 catalog symbols
  have no RTH minutes). Entity return panel `scripts/us_daily_panel.py`.
- **Engine bug fixed (branch `fix/h0d4r1-split-conversion`, 3d35eaa + 8ed8598):**
  `raw_minutes_sql` applied every recorded split to h0d4r1 gap-fill bars, but h0d4r1 is
  split-adjusted for some symbols only (NVDA, MLI, WMT yes; ETFs such as VUG/IWF/IJH and some
  stocks such as MTH no). Raw bars were multiplied by the ratio: VUG 2026-04-01..04-20 at 6x,
  IWF 4x, CTVA 6.7x. Each split is now checked against h0d4r1's own closes
  (`gap_fill_adjusted_splits`, literal-bounded lookups, 0.01-0.07 s a symbol; the provider
  calls it before `bars_sql`). Affects engine backtests on US names that split between
  2026-04 and 2026-10. The running API/worker containers pick it up after a restart.
- **Momentum test** (pre-registered in 3bd2349; `docs/validation-reports/2026-12-26-xs-momentum/`):
  12-1 momentum, top decile of a point-in-time top-1000 US common-stock universe vs the
  equal-weight universe, monthly, 10 bp, 1994 to 2026-03-31. **FAIL**: active +3.99%/yr, IR
  0.22, bootstrap p 0.108. Bursty (1999 +126%, 2009 -20%), winners max DD -77%. Dropped, not tuned.
- **Pre-registration revised before the run** (owner approved A–D): window ends 2026-03-31
  (end of the raw source; gap-fill coverage drops to ~10k names, then a 5-week hole); split
  inference replaced (the old any-ratio rule removed real moves such as SNAP +47%); recorded
  splits applied only where raw prices show them (T, HON carried a later company's splits);
  test issues, preferreds, ETFs excluded via the Nasdaq Trader directory (committed with
  hashes). Later data checks added a bad-close filter and ticker-switch entity breaks. Volume
  confirmation for inferred splits (part of B as approved) was measured and dropped: it
  separates real splits from real moves poorly.
- Interpretations logged: "sessions" are the entity's own bars; ETF and listing-name flags apply
  only to a ticker's last entity.

### 2026-12-29 — US futures live feed (Yahoo), roll detection v2, calendar rules (owner: "enable the live feed, and build the 4 calendar rules")

- **Live US futures feed** (CryptoMarketData `feat/us-futures-live`, 36d50c9): the Yahoo top-up
  gains `--dataset futures` (ES, NQ, GC, SI from the `=F` continuous front-month tickers, the same
  unadjusted series as the h0d4r1 seed: hourly closes 2026-10-01..20 match the seed's minutes,
  median 0.000%, p99 < 0.08%). Loaded: 1-minute bars from 2026-11-30 (Yahoo keeps ~30 days) and
  a one-off `fill-hourly` of 60m bars (`source='yahoo_60m'`) for hours with no row, 2026-10-08 ..
  11-30. Host cron (weekdays 23:00 UTC) re-fetches a rolling 7-day window, so a missed day heals.
  Bars at 1h or coarser are exact over the hourly weeks; finer ones are not.
- **Bug found in the existing Yahoo top-up:** it read volume by position, but with
  `auto_adjust=False` column 4 is "Adj Close". Every Yahoo row written before 36d50c9 has the
  truncated adjusted close as its volume: 19.4M equity minutes (2026-12-01..12-28) and 491 futures
  hourly rows before 2026-10-22. Fixed for new rows.
- **Stored volumes repaired 2026-12-30** (owner's go-ahead): fresh Yahoo volumes fetched for all
  3,955 symbols x 4 weeks, then each affected chunk was decompressed, updated and recompressed
  (equity chunks 11-26..12-17, futures 10-08..10-22). The 491 futures rows and ~19.4M equity rows
  now hold Yahoo's volume; 45 equity minutes (31 symbols, 12-22..12-24) that Yahoo no longer
  serves were set to 0, the loader's value for a missing volume.
- **Roll detection v2** (a6920e0): Yahoo switched NQ to the March contract mid-session
  (2026-12-14 ~11:30 ET, +1.03%); v1 placed the roll at the session open and measured −0.02%,
  which a long would have booked as profit. Fallback to the largest one-minute ratio change on
  the roll day when the vendor-instant gap explains < half the day's change. 85 earlier rolls
  unchanged; `ROLL_METHOD` proxy-ratio-v2, so stored rolls are re-detected once.
- **Hourly fill touched two pre-seed holes:** the seed has no ES/NQ minutes for 2026-10-11 22:00
  .. 10-12 17:00 UTC (Columbus Day session) or the 10-18 22:00 hour, so those hours now hold
  Yahoo 60m bars. Re-running backtests that span 2026-10-12 (e.g. the MNQ 2026 holdout) can
  differ slightly from their reports.
- **Forward test interim 1** (`docs/validation-reports/2026-12-25-forward-test/`): forward
  window 2026-10-22 .. 12-28/29, descriptive only. ma_single MES −$598 (PF 0.36), tsmom MES −$5,404
  (PF 0.04), momentum_20 MNQ +$392 (PF 1.40). Verdict after 2027-10-22.
- **Calendar rules** (eb0ab33; `docs/validation-reports/2026-12-29-calendar16/`): SE-01
  `seasonal_index`, SE-02 `day_of_week`, SE-04 `day_of_month`, SE-05 `last_bar_of_month`. Long
  only, one grid point each. SE-02/04 trade close to close with market-on-close orders on venue
  calendar dates; SE-05 runs on 1h so buy-on-close is a close order. ADAPTs: SE-01 index scaled
  by max |v|; SE-05 stop 3 × ATR20. Manual BTCUSDT runs (test g) attached; no validations run.
