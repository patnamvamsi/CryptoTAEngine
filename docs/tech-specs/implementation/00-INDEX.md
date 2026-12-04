# Implementation specs — index and rules

**Version:** IMP-1.0 (2026-12-04). **Status:** files 01–05 approved for building on 2026-12-05;
see [PROGRESS.md](PROGRESS.md).

These files are the build instructions. A coding agent implements them **in number
order**. `../00`–`../05` are the design record. **Where they differ from these files,
these files win**; every deliberate difference is listed in §5.

## 1. Order of implementation

| # | File | Delivers | Depends on | Milestone |
|---|---|---|---|---|
| 01 | FOUNDATIONS | repo test harness, package layout, shared types | — | M1 |
| 02 | DATA-AND-TIME | bar loading, day/bar conversion, daily series, coverage | 01 | M1 |
| 03 | INDICATORS | causal indicator library | 02 | M1 |
| 04 | STRATEGY-FRAMEWORK-AND-EXECUTION | signal model contract, executor, costs, trade records | 03 | M1 |
| 05 | STRATEGIES-V1 | five strategies + registry | 04 | M1 |
| 06 | STORAGE-LEDGER-PROFILES | tables, trial ledger, profiles | 05 | M2 |
| 07 | STATISTICS-AND-GATES | statistics, gate battery, verdict, sizing | 06 | M2 |
| 08 | WALK-FORWARD-AND-ORCHESTRATION | WFA, timescale, trials, pipeline | 07 | M2 |
| 09 | API-CELERY-OBSERVABILITY | endpoints, tasks, metrics | 08 | **M3 = v1 engine** |
| 10 | WEBSERVER-UI | proxy API and panels | 09 | M4 |
| 11 | STRATEGIES-WAVE-2 | 4 strategies | 09 | W2 |
| 12 | STRATEGIES-WAVE-3 | 6 strategies | 11 | W3 |
| 13 | ENGINE-CAPABILITIES | stops, shorts, units, session, multi-series | 12 | W4 |
| 14 | STRATEGIES-WAVE-4 | order-level strategies | 13 | W4 |
| 15 | STRATEGIES-WAVE-5 | stat-arb and relative value | 13 | W5 |
| 16 | STRATEGIES-BACKLOG | 28 low-priority strategies | 09 (some need 13) | optional |
| 17 | DATA-GATED | 20 strategies awaiting data; data work packages | 13 | optional |
| 18 | BLOCKED-AND-EXCLUDED | 11 incomplete, 2 excluded | — | do not build |
| 19 | PAPER-BRIDGE | Decision Engine bridge | M3 | v1.5 |
| 20 | TEST-PLAN | levels, release gates, traceability | all | read with 01 |

**Authorised scope.** Building 01–10 is v1. Files 11–19 are specified so they can be
built later; **do not start them without the owner's instruction**. Running a new
strategy adds trials to the ledger and raises the bar for all strategies on that symbol.

## 2. Rules for the coding agent

1. Implement one file at a time, in order. A file is done when all its `AT-` tests pass
   and the regression suite (01 §5) is green.
2. Write the listed tests **before or with** the code. Never weaken an expected value to
   make a test pass. If you believe a value is wrong, stop and report it.
3. Do not invent a trading rule, threshold or default. If something is unspecified,
   stop and ask.
4. No look-ahead: a decision at bar `t` may read bars `≤ t` only.
5. Thresholds come from the profile object (06), never from literals in gate code.
6. Do not modify existing `rsi`, `macd`, `bollinger` behaviour; the parent-workspace
   goldens must stay byte-identical.
7. Never write to market-data tables. Never update or delete `trial_ledger` rows.
8. Every task is committed separately: `feat(imp-NN): T-NN.M <summary>`. Commit only if
   the owner has asked for commits.
9. Report at the end of each file: tests run, pass/fail counts, anything skipped.

## 3. Environment

| Item | Value |
|---|---|
| Repo | `CryptoTAEngine` (this repo). Siblings: `../shared`, `../tests`, `../CryptoWebServer`, `../CryptoMarketData`, `../CryptoDecisionEngine` |
| Python | 3.10; local interpreter `../CryptoPythonenv/bin/python` (has backtrader 1.9.78.123, numpy 1.24, pandas 2.0.3, scipy 1.11, TA-Lib, pytest 7.4). `./venv` is incomplete; do not use it |
| Import roots | `app/` and `../shared` (imports are `from strategies...`, `from core.config...`) |
| Database | TimescaleDB `market_data_dev1`; unit tests must not need it |
| Redis / Celery | JSON serializer only; unit tests run tasks as plain functions |
| New dependency | `statsmodels` (only from file 15) |
| Baseline | on 2026-12-04, 16 tests in the parent workspace passed (command in 01 §5) |

`CLAUDE.md` mentions pickle serialization; the code uses JSON. Follow the code.

## 4. Conventions

- All timestamps UTC, naive inside the engine; bar label = bar **open** time.
- Windows are declared in **days**; names end `_days`.
- Returns and drawdowns are **fractions** in new code (0.12 = 12%). Legacy
  `metrics.py` returns percentages; never mix them.
- Money: floats in quote currency.
- IDs: uuid4 hex.
- `W` = warm-up days, `dof` = degrees of freedom consumed.
- Task IDs `T-NN.M`; acceptance tests `AT-NN.M`.

## 5. Decision register (differences from 00–05, and open items)

**Sign-off** = changes behaviour the owner approved earlier, or needs a judgement only
the owner can make. The default shown is what to build until told otherwise.

| ID | Decision (default) | Why | Sign-off |
|---|---|---|---|
| DEC-01 | Strategies are pure, stepwise **signal models**; one generic backtrader executor runs them (04). Replaces "subclass `LongOnlyStrategy`" in 01 §2–3 | one implementation, testable causality, reusable for paper bridge | no |
| DEC-02 | Broker: `cheat_on_open`, `slip_match=True`, `slip_out=True` (04 §4) | verified 2026-12-04: 01 §6's `slip_match=False` leaves some orders unfilled; naive all-in orders are rejected for margin | no |
| DEC-03 | WFA expected-trade floor uses the **in-sample trade frequency** (07 §5.3) | the v0.4 formula `OOS bars / avg holding` implies trades × holding ≥ 50% of bars, i.e. it demands ≥ 50% time in market; rare-signal strategies fail by arithmetic | signed 2026-12-05: IS-frequency formula |
| DEC-04 | RSI, stochastic, Bollinger, ATR and 1-day volatility on intraday bars use **rolling daily bars** (03 §2) | a "14-day RSI" computed as 336 hourly periods almost never reaches 30 | no |
| DEC-05 | Each walk-forward segment starts flat and is force-closed at its end | makes segments independent; costs charged | no |
| DEC-06 | Trade statistics are in **return on entry notional**; shuffle drawdown compounds | scale-free across segments | no |
| DEC-07 | Daily Sharpe: risk-free 0, sample std (ddof 1), annualise √365 crypto / √252 NSE | legacy metrics use 252 and 2% on per-bar data, wrong for crypto | no |
| DEC-08 | Walk-forward windows must fit warm-up inside available data: `oscillator_regime` gets **3** windows, not the ~4 in 01 §4.0 | arithmetic | no |
| DEC-09 | `oscillator_regime` only buys above the 200-day average, so it will almost certainly FAIL the `regime` gate for lack of bear trades. Keep the gate strict | it is a null-result candidate | signed 2026-12-05: keep strict |
| DEC-10 | `ma_cross` is state-based (long while fast > slow), not cross-event | segments can start mid-trend | no |
| DEC-11 | From 00 §10: DoF sample = daily closes; WFE floor 0.50; deviations D1–D7 stand | unchanged | signed 2026-12-05: closes, 0.50, D1–D7 accepted |
| DEC-12 | New tests live in `CryptoTAEngine/tests/` (versioned). `../tests` is not under git | reproducibility | no |
| DEC-13 | Waves 2–5 and backlog contain interpretations where books are silent, marked **ADAPT** | books omit exits or use futures dollar stops | **yes**, per wave before building |
| DEC-14 | The paper bridge changes the Decision Engine runner (19) | `04` says it is reused unchanged; it handles only 1m bars and the RSI strategy | **yes**, before v1.5 |
| DEC-15 | Strategies with resting orders, shorts or several legs run on the reference simulator, not backtrader (13) | intrabar rules are explicit and testable there | no |

## 6. Glossary

**Gate series** — stitched out-of-sample walk-forward result; every gate judges it.
**Trial** — one distinct (strategy, symbol, timeframe, parameters) ever evaluated.
**Profile** — immutable set of thresholds and settings used by a validation run.
**Hard / soft gate** — hard FAIL rejects; soft FAIL asks for human review.
