# 08 — Walk-forward, timescale, trials, pipeline

## 1. Window plan — `windows.py`

```python
def is_months(dof_used, profile) -> int
# years = max(is_years_min, dof_used/max_ratio/365); months = ceil(years*2)*6
# if dof_used/(months*30.4375) >= max_ratio: months += 6
def build_windows(data_start, end_exclusive, is_m, oos_m, warmup_days) -> list[Window]
```
Calendar-month arithmetic (`pandas.DateOffset(months=…)`), half-open intervals:

```
t = end_exclusive
loop: oos = [t-oos_m, t) ; is = [t-oos_m-is_m, t-oos_m)
      if is.start - warmup_days < data_start: stop
      keep ; t = oos.start
return oldest first
```
Fewer than 2 windows → preflight failure `insufficient_span`.

Expected for data from 2017-08-17, `end_exclusive` 2026-01-01, baseline profile:

| strategy | dof | IS | windows | first OOS start |
|---|---|---|---|---|
| donchian_breakout, ma_cross | 64 | 24 m | 12 | 2020-01-01 |
| tsmom | 129 | 48 m | 8 | 2022-01-01 |
| kestner_volume_reversal | 105 | 36 m | 10 | 2021-01-01 |
| oscillator_regime | 207 | 72 m | 3 | 2024-07-01 |

## 2. Walk-forward — `wfa.py`

```python
def walk_forward(meta, bars, windows, exchange, timeframe, profile, ledger_cb,
                 engine="backtrader") -> WfaResult
```
For each window:
1. For every combo of `registry.grid(meta)`: run on bars `[is.start - warmup, is.end)`
   with `trade_start=is.start`. Metric = annualised net daily Sharpe. A combo with no
   trades scores 0.
2. Best = highest score; ties → first in grid order; if **no** combo trades → defaults
   (flag `no_is_trades`).
3. Run best on `[oos.start - warmup, oos.end)` with `trade_start=oos.start`.
4. Record IS and OOS metrics, trades, params.

Call `ledger_cb(params, context="wfa_is", sharpe)` once per distinct combo (first
window in which it is evaluated).

**Stitching (gate series):** concatenate OOS daily returns in date order; concatenate
OOS trades; equity = `initial*cumprod(1+r)`. Segments are adjacent; assert no
duplicated or missing day relative to the bars.

**Candidate:** one more optimisation on `[end - is_m, end)`; stored as
`candidate_params`; never part of the gate series.

`WfaResult`: `mode='rolling', preset, windows[], wfe, oos_trades_total,
expected_trades, variants_tested, candidate_params, param_stability
{name: {n_distinct, bests[]}}, timing_probe`.

Parallelism: combos within a window may use `ProcessPoolExecutor`
(`settings.MAX_PARALLEL_BACKTESTS`, capped at CPU count) — only if results are
byte-identical to serial execution. Inside a Celery prefork worker use `billiard` or
run serially.

## 3. Timescale — `timescale.py`

For each frame in `timescale.frames`: reuse the **base-timeframe window parameters**
(same day values) on that frame over the same OOS segments (no re-optimisation),
stitch, and report annualised Sharpe, MDD, trades, trade floor met. The base frame
result is the gate series itself. These runs are recorded in the ledger as `base_run`
trials for their timeframe.

## 4. Trial Sharpes for DSR — `trials.py`

```python
def trial_sharpes(session, symbol, exchange, span, cost, provider) -> (list[float], N, notes)
```
For every ledger row of the symbol: run its parameters on its own timeframe over the
gate-series span (warm-up before it), compute the **daily non-annualised** Sharpe;
cache in `trial_series_cache` keyed by trial, span, cost hash and `code_version`
(sha256 of `app/strategies`, `app/execution_sim`, `app/indicators` sources).
Legacy strategies run through the legacy engine with the same costs and the percent
sizer equivalent of §04-4. A trial that cannot run (strategy removed, data missing)
still counts in `N`, is excluded from the variance, and is listed in `notes`. If more
than 10% cannot run → `multiple_testing` NA.

`N = count_trials(symbol)` read **after** all of this run's ledger inserts.

## 5. Pipeline — `pipeline.py`

```python
def run_validation(validation_id, session_factory, provider, *, engine="backtrader",
                   progress=None) -> ReportDict
```

| Stage | Action | Abort run? |
|---|---|---|
| 0 preflight | load profile, meta; window plan; data span = `first IS start - warmup … end`; coverage ≥ 95% on every frame's source; time one combo on window 1; estimate `t1 * combos * windows * 2 + trials` | yes: `failed` with reason |
| 1 wfa | §2 | yes |
| 2 gate_series | stitch | yes |
| 3 base_reference | default params, full span from first OOS start's IS start; stored, not gated; ledger `base_run` | no |
| 4 timescale | §3 | no |
| 5 trials | all ledger inserts are now done; §4 | no |
| 6 statistics | DSR, benchmark, Monte Carlo, regime | no |
| 7 gates | all gates | no |
| 8 sizing | on gate series; price = last close; equity = request capital | no |
| 9 verdict | derive; store | — |

- Order note: timescale runs before trials so its ledger rows are counted.
- Each stage's output is written to its column as soon as it finishes.
- An exception in stages 3–8 marks that stage's gates NA with the error and continues.
- Estimate above `runtime_ceiling_s` → fail preflight. Windows are never dropped to
  save time.
- `profiles_seen` = distinct `profile_id` among completed runs for the symbol.
- `code_sha` = `git rev-parse HEAD`, or env `CODE_SHA`, else `unknown`.
- `kind`: `full` = all; `wfa` = stages 0–2; `timescale` = 0–4; `montecarlo` = 0–2 + MC;
  `gates` = full without sizing. Only `full` stores a verdict.

Report JSON = 00-SHARED-CONTRACTS §5 plus `profile_id, run_class, profiles_seen,
candidate_params, base_reference, slippage_diagnostic`.

## 6. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-08.1 | `is_months` for dof 64/129/105/207 | 24 / 48 / 36 / 72 |
| AT-08.2 | window table above | exact counts and first OOS start |
| AT-08.3 | any plan | OOS disjoint and adjacent; each IS ends where its OOS starts |
| AT-08.4 | span supporting one window | preflight `insufficient_span` |
| AT-08.5 | **leak:** change all bars inside OOS segment i | chosen params of windows ≤ i unchanged |
| AT-08.6 | change bars after window i's OOS | window i results identical |
| AT-08.7 | stitched series | length = total OOS days; each segment starts flat; every trade lies inside one segment |
| AT-08.8 | OOS params | each segment uses exactly its own window's best |
| AT-08.9 | tie in IS score | first grid combo chosen |
| AT-08.10 | grid of 30 | rejected |
| AT-08.11 | ledger after a donchian WFA on one frame | exactly 25 `wfa_is` rows; re-running adds none |
| AT-08.12 | DSR is computed after the last ledger insert (spy on call order) | true |
| AT-08.13 | trial cache: second run | no engine calls for cached trials |
| AT-08.14 | injected exception in Monte Carlo | run `completed`, `montecarlo` NA, verdict `needs_review` or `rejected` |
| AT-08.15 | end-to-end `full` run on `regime_bars` (3 years, 1d) with a test profile | report has every key; gate list has all 16 |
| AT-08.16 (slow) | **negative control:** `donchian_breakout`, 100 random walks (`gbm_bars`, zero drift, daily, 3100 days, seeds 0–99), fresh ledger each | `approved` ≤ 5 of 100 |
| AT-08.17 (slow, informative) | trending synthetic series with alternating 200-day up / 150-day down regimes | report which gates fail; no assertion on verdict |
| AT-08.18 (integration) | `full` run `rsi`-independent: `ma_cross` BTCUSDT 1d 2017-08-17 → 2025-12-31 | `completed`, all columns filled |
