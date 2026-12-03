# 01 — CryptoTAEngine (core spec)

Scope: strategies, validation module (gates / WFA / Monte-Carlo / timescale / regime /
sizing), cost wiring, API, Celery, tests. References: 00 (contracts), proposal docs.

---

## 1. Goals / non-goals

**v1 goals**
1. New strategies in the existing registry: trend family (Donchian, MA-cross, TSMOM),
   Kestner volume reversal, oscillator-regime. Each backtestable on 1m/1h/4h/1d.
2. A **validation module** that turns any `backtest_runs` row into a FIRM_RULES verdict
   (F-04, F-05, F-06, F-07, F-08, F-10, F-11, F-12, F-13, F-16), persisted to
   `validation_runs`.
3. Walk-forward analysis (anchored + rolling) with per-window optimization, WFE, and a
   snooping log.
4. Monte-Carlo trade-shuffle (≥10k, vectorized) → 95th-percentile MDD + median wealth
   (F-14).
5. Sizing proposal: half-Kelly with 1%-of-equity cap and vol-target scaling (F-12/F-13).
6. API + Celery + DB row so the WebServer (doc 02) can drive and display all of it.

**Non-goals (v1)**: live/paper dispatch (doc 04, v1.5), options (S6), stat-arb short
leg (S4 short, needs F&O data), US equities, market making (F-18), any gate override.

## 2. Module map (new files)

```
app/strategies/trend.py                     # DonchianBreakout, MACross, TSMOM
app/strategies/kestner_volume_reversal.py   # KestnerVolumeReversal
app/strategies/oscillator_regime.py         # OscillatorRegime
app/validation/__init__.py
app/validation/schemas.py                   # pydantic: GateRecord, GateReport, WfaResult, McResult, TcResult, SizingProposal
app/validation/cost.py                      # CostProfile dataclass, PROFILES dict, measure_slippage()
app/validation/gates.py                     # one function per gate + run_all_gates() + derive_verdict()
app/validation/wfa.py                       # walk_forward() — anchored/rolling windows
app/validation/montecarlo.py                # monte_carlo(trades, n, seed)
app/validation/timescale.py                 # run_timescale()
app/validation/regime.py                    # split_by_regime()
app/validation/sizing.py                    # propose_sizing()
app/validation/store.py                     # ValidationRun model + create/load/update
app/validation/tasks.py                     # run_validation_task (Celery)
app/api/routes/validation.py                # FastAPI router
tests/validation/                           # see §14
```

Existing files touched: `app/strategies/registry.py` (register + meta),
`app/backtesting/engine.py` (cost wiring §7), `app/backtesting/metrics.py` (§8),
`app/api/routes/__init__.py` (router), `app/celery_app.py` (queue),
`app/core/config.py` (env vars, 00 §8).

## 3. Strategies

All new strategies inherit `BaseStrategy` (`app/strategies/base.py`), are **long-only in
v1** (via `LongOnlyStrategy`), and follow F-03 order of construction: entry logic first,
costs always on, exits fixed (no exit optimization), filters last. Each ships a golden
test (§14) and a rationale (F-01).

### 3.1 `donchian_breakout` (S1 trend — primary)

- **Rationale (F-01):** trend persistence / herding; the classic Turtle entry. Book basis:
  Kestner Ch.3 trend template; Tomasini & Jaekle Ch.3. F-28: re-validate — 1980s-era
  parameter, may be stale; that is exactly what the gates test.
- **Entry:** `close[t] > max(high[t−entry_len : t])` (breakout above the prior
  `entry_len` bars, current bar excluded).
- **Exit:** `close[t] < min(low[t−exit_len : t])` (opposite Donchian, `exit_len`).
  Fixed exit — no trailing, no optimization of exits (F-03).
- **Params / defaults / ranges (guarded optimization):**
  | param | default | range |
  |---|---|---|
  | `entry_len` | 40 | 20–60 step 10 |
  | `exit_len` | 20 | 10–30 step 5 |
- **DoF:** 2 free params (F-04 budget = 2).
- **Timeframes:** 1h, 4h, 1d (1m only for slippage measurement).
- **Venues:** binance (primary), zerodha daily (NIFTY 50 ETF proxy — v1.5).

### 3.2 `ma_cross` (S1 trend — control)

- **Rationale:** simplest trend filter; used as the "boring" baseline that a trend
  system must beat (Tomasini & Jaekle Ch.3).
- **Entry:** `SMA(fast)[t] crosses above SMA(slow)[t]`. **Exit:** cross below.
- **Params:** `fast` default 10 (range 5–20 step 5), `slow` default 40 (range 20–60 step 10),
  constraint `fast < slow` enforced in `setup_indicators`.
- **DoF:** 2.

### 3.3 `tsmom` (S1 trend — monthly, slow)

- **Rationale:** time-series momentum (momentum sign persistence, ~12-month horizon);
  the anchor for F-06 timescale checks (works across bar lengths by construction).
- **Signal:** on each bar, if `close[t]/close[t−lookback] − 1 > 0` and flat → long;
  if ratio < 0 and long → flat (long-only v1; no short leg).
  `lookback` in **bars of the chosen timeframe** (126 on 1d ≈ half-year crypto).
- **Params:** `lookback` default 126 (range {63, 126, 252} — discrete, keeps DoF = 1).
- **DoF:** 1.

### 3.4 `kestner_volume_reversal` (S2 — counter-trend, F-22 pair to S1)

- **Rationale (F-01):** overreaction fade — a large multi-day price move on
  **sub-average volume** lacks participation and tends to mean-revert. Book basis:
  Kestner Ch.8 (documented result: Sharpe ≈ 1.15, K-ratio 0.49, 9/12 years positive,
  −0.20 correlation to breakouts). F-28: dated result — the gate battery decides.
- **Entry (fade, long-only v1):**
  1. `move = close[t]/close[t−window] − 1` with `window = 5` (bars).
  2. `rel_vol = volume[t] / mean(volume[t−20 : t])`.
  3. **Buy** when `move < −move_thresh` AND `rel_vol < relvol_max` (down-move fade).
     *(Short-side fade of up-moves is the v1.5 F&O leg — excluded v1, long-only.)*
- **Exit:** fixed `window` bars after entry (the book's fixed 5-day exit). No stops
  (F-03; the exit is part of the strategy definition, not a filter).
- **Params:** `window` default 5 (fixed, not optimized), `move_thresh` default 0.15
  (range 0.08–0.25 step 0.01), `relvol_max` default 0.75 (range 0.5–0.9 step 0.05).
- **DoF:** 2 (`move_thresh`, `relvol_max`).
- **Timeframes:** 1h, 4h, 1d. **Venues:** binance.
- **Why it matters to the portfolio:** the book reports near-zero/negative correlation
  to breakouts — that is the F-22 counter-trend module and the F-24 ballast candidate.

### 3.5 `oscillator_regime` (S3 — filtered entry, candidate only)

- **Rationale:** Kestner's own oscillator results were **negative** (MEOS lost ≈ $21M;
  "use the opposite" for adjusted stochastics). We therefore run oscillators **only as
  a filtered-entry candidate**, explicitly to see whether the negative result
  reproduces on 2017–2026 crypto — a null result recorded in `validation_runs`
  (`verdict: rejected`) is a first-class outcome (F-02 step 5).
- **Entry (long):** `RSI(14) < oversold` OR `Stoch(14,3,3) %K < 20` OR close below
  `BB(20, 2.0)` lower band — **and** regime filter `close[t] > SMA(close, 200)`
  (avoid catching falling knives in a downtrend; the filter is the documented
  improvement, not the oscillator itself).
- **Exit:** `RSI(14) > 70` OR fixed 10 bars, whichever first.
- **Params:** `rsi_period` 14 (fixed), `oversold` 30 (range 20–40 step 5), `exit_bars` 10 (fixed).
- **DoF:** 1–2.
- **Timeframes:** 1h, 4h, 1d. **Venues:** binance.

### 3.6 `statarb_pairs` (S4 — **data-gated, v1.5**)

Specified but **not built in v1**: requires `nse_equity_daily` backfill (doc 03) and a
short leg (F&O). Design: Engle–Granger cointegration screen (half-life < 20 trading
days, ADF p < 0.05), z-score entry `|z| > 2`, exit `|z| < 0.5`, hedge ratio from the
cointegrating vector; market-neutral sizing per F-24. Re-spec from scratch when data
exists — do not start coding against the empty table.

### 3.7 Registry extension

`STRATEGY_REGISTRY` gains the five v1 ids; `STRATEGY_META` entries gain (all new,
all returned by `GET /strategies`):

```json
{
  "id": "donchian_breakout",
  "name": "Donchian Breakout (trend)",
  "parameters": {"entry_len": 40, "exit_len": 20},
  "param_ranges": {"entry_len": [20,30,40,50,60], "exit_len": [10,15,20,25,30]},
  "dof": 2,
  "rationale": "Trend persistence; Turtle-style breakout entry. Kestner Ch.3; T&J Ch.3.",
  "book_refs": ["Kestner Ch.3", "Tomasini & Jaekle Ch.3"],
  "venue_fit": ["binance", "zerodha"],
  "regime": "trend",
  "long_only": true,
  "timeframes": ["1h", "4h", "1d"]
}
```

`list_strategies()` returns these verbatim. WebServer (doc 02) renders `rationale`,
`dof`, `book_refs`; **`param_ranges` is the only place optimization may draw values**
(guarded grid — see §6.5).

## 4. Validation pipeline

`run_validation(validation_id)` (Celery task, §11) runs the stages in order and
short-circuits on a hard FAIL only when the failed stage is a **prerequisite** of the
next (data coverage → base run → WFA → MC → timescale → regime → sizing). All stages
that *can* run, run — a rejected strategy still gets its full report (the audit trail is
the point, F-26).

```
stage 0  preflight        data coverage >= 95% (existing coverage module, 00 §5)
stage 1  base run         backtest on primary timeframe with default params (costs on)
stage 2  wfa              walk_forward()  -> WfaResult      (F-05, F-10 snooping log)
stage 3  montecarlo       monte_carlo()   -> McResult       (F-07, F-14)
stage 4  timescale        run_timescale() -> TcResult       (F-06)
stage 5  regime           split_by_regime() (F-08)          (uses stage-1 trades)
stage 6  sizing           propose_sizing() (F-12, F-13)     (uses WFA OOS stats)
stage 7  verdict          derive_verdict(gates)             -> 00 §3
```

Gate functions are pure `(input) -> GateRecord` (00 §4) — trivially unit-testable.

### 4.1 Gate `dof` (F-04, hard)

```python
def gate_dof(*, n_bars: int, n_free_params: int, ratio_max: float = 0.10) -> GateRecord
```
- `ratio = n_free_params / n_bars`; PASS if `ratio < ratio_max`.
- `n_free_params` = count of strategy params that are *not* fixed constants (registry
  `dof` field; internal `_cost_profile` key never counts).
- Detail string must show both numbers (00 §4 example).

### 4.2 Gate `wfa` (F-05, hard)

```python
def gate_wfa(wfa: WfaResult, wfe_min: float = 0.50) -> GateRecord
```
- PASS iff: `wfe = median(OOS_sharpe across windows) / median(IS_sharpe) >= wfe_min`
  **and** `median(OOS_profit_factor) > 1.0` **and** total OOS trades >= 30.
- Guard: if any window's IS_sharpe <= 0, WFE uses the window's OOS/IS *return* ratio
  instead (documented in `detail`); if both IS and OOS sharpe <= 0 → FAIL.
- Detail: per-window table (window, IS sharpe, OOS sharpe, OOS PF, OOS trades).

### 4.3 Gate `montecarlo` (F-07, hard)

```python
def gate_montecarlo(mc: McResult, p95_mdd_max: float = 0.25) -> GateRecord
```
- PASS iff: `mc.p95_mdd <= p95_mdd_max` **and** `mc.median_final_wealth >= initial_capital`
  **and** `mc.prob_profit > 0.5`.
- The planning number for sizing (F-07) is `mc.p95_mdd` — sizing in §4.7 consumes it.

### 4.4 Gate `timescale` (F-06, soft)

```python
def gate_timescale(tc: TcResult) -> GateRecord
```
- PASS iff all 3 timeframes have the same sign of net Sharpe **and**
  `max(MDD) / max(min(MDD), epsilon) <= 2.0` **and** every timeframe has >= 15 trades.
- Detail: per-timeframe sharpe/MDD/trades.

### 4.5 Gate `regime` (F-08, hard)

```python
def gate_regime(*, bull_trades: int, bear_trades: int,
                bull_pf: float, bear_pf: float) -> GateRecord
```
- Split point: 200-bar SMA of the symbol (crypto) or NIFTY-50 daily (NSE) per
  00 §8 `VALIDATION_REGIME_MA`.
- PASS iff `bull_trades >= 5 and bear_trades >= 5` and `max(bull_pf, bear_pf) > 1.0`
  and `min(bull_pf, bear_pf) >= 0.3` (a strategy that *only* works in one regime is a
  regime bet, not a strategy).
- Detail: per-regime trades, PF, contribution to total P&L.

### 4.6 Gate `costs` (F-11, hard) + look-ahead screen (F-10, hard)

```python
def gate_costs(*, gross_profit: float, net_profit: float,
               total_commission: float, total_slippage: float) -> GateRecord
# PASS iff net_profit > 0 and (commission+slippage) < 0.5 * gross_profit

def gate_lookahead(*, golden_tests_passed: bool, variants_tested: int) -> GateRecord
# PASS iff golden test suite passed (signals never use bar > t — enforced by the
# adapter's "on_bar must not grow state.bars" + golden vectors, §14) AND the
# variants_tested count is present (snooping is *logged*, F-10; it is reported, not
# silently applied).
```

### 4.7 Gate `sizing` (F-12/F-13, soft) + `tail` (F-16, soft)

```python
def propose_sizing(*, oos_win_rate: float, oos_avg_win: float, oos_avg_loss: float,
                   realized_vol_annual: float, target_vol_annual: float = 0.10,
                   initial_capital: float, price: float,
                   p95_mdd: float, venue: str) -> SizingProposal
```

Formulas (all on **OOS** statistics, never IS):

```
b        = avg_win / avg_loss                      (payoff ratio)
kelly    = (p * (b + 1) - 1) / b                   # p = oos_win_rate; floored at 0
half     = kelly / 2                               # F-12 ceiling
frac     = min(half, 0.01)                         # F-13: 1% of equity cap
scale    = min(1.0, target_vol / realized_vol)     # vol-target; no leverage in v1 (long-only, scale in (0, 1])
notional = initial_capital * frac * scale
qty      = floor_to_lot(notional / price, venue)   # binance: stepSize; zerodha: 1 share
```

`SizingProposal` JSON:

```json
{
  "kelly": 0.042, "half_kelly": 0.021, "cap": 0.01, "fraction": 0.01,
  "vol_scale": 0.63, "notional": 63.0, "currency": "USDT", "price": 63000.0,
  "qty": 0.001, "lot": "binance stepSize 0.00001",
  "p95_mdd_used": 0.19, "basis": "OOS trades: n=54, p=0.52, b=1.4"
}
```

Gate `sizing`: PASS by construction if `fraction <= 0.01` and `qty > 0`; FAIL only if
the strategy's OOS stats produce `kelly <= 0` (negative-expectancy → F-17: no MM
applied; record `verdict` impact via the `wfa`/`costs` gates).

Gate `tail` (F-16): report-only — PASS when `var_95`, `var_99`, `cvar_95`, `cvar_99`
are all present and `cvar_99 <= cvar_95` (sanity); values come from §8.

## 5. Walk-forward analysis (F-05)

`app/validation/wfa.py`:

```python
@dataclass
class WfaWindow:
    index: int
    train_start: str; train_end: str; test_start: str; test_end: str
    is_metrics: dict      # best in-window combo, net
    oos_metrics: dict     # that combo applied to test window
    best_params: dict

@dataclass
class WfaResult:
    mode: str             # 'rolling' | 'anchored'
    windows: list[WfaWindow]
    wfe: float
    oos_trades: int
    variants_tested: int  # sum over windows (snooping log, F-10)
    optimization_metric: str  # always 'sharpe_ratio' (net)

def walk_forward(strategy: str, symbol: str, exchange: str, timeframe: str,
                 start: str, end: str, mode: str = 'rolling',
                 n_windows: int = 4, is_frac: float = 0.75) -> WfaResult
```

- **Windowing.**
  - `rolling`: total span split into `n_windows` equal chunks; window *i* has
    IS = chunk start → chunk end − OOS, OOS = last `is_frac` complement… concretely:
    chunk length `L`; IS = first `is_frac * L`; OOS = last `(1−is_frac) * L`;
    next window slides by OOS length (no overlap between a window's OOS and the next
    window's IS — **hard leak rule**: any bar used for fitting may never appear in
    that window's OOS).
  - `anchored`: IS always starts at `start`; OOS = the next sequential slice; window *i*
    fits on `[start, end_i)`, tests on `[end_i, end_{i+1})`.
- **Per-window optimization.** Grid = the strategy's `param_ranges` (00/§3.7) —
  capped at `VALIDATION_COMBO_CAP` (40) combinations by *distance sampling* (take
  extremes + midpoints first). Objective: **net** Sharpe on IS with costs (F-03: costs
  before optimization). Each evaluated combination is written to `optimization_runs`
  (existing table: `parameter_grid`, `best_parameters`, `total_combinations`) — this
  *is* the snooping ledger (F-10/F-09 #3).
- **WFE:** `wfe = median(OOS_sharpe) / median(IS_sharpe)` with the §4.2 guards.
- **Leak self-test (§14.2):** perturbing any OOS bar must not change OOS metrics.
- **Complexity bound:** 4 windows × 40 combos × 1 backtest each. With 1h BTCUSDT data
  (~6–9k bars) this is minutes, not hours — Celery soft-timeout 1800 s.

## 6. Monte-Carlo (F-07, F-14)

`app/validation/montecarlo.py`:

```python
def monte_carlo(trade_pnls: np.ndarray, n_iter: int = 10000,
                seed: int = 42, initial_capital: float = 10_000.0) -> McResult
```

- Input: the base run's **closed-trade P&L series** (from `backtest_runs.full_results`
  trades), in chronological order.
- Per iteration: permute the PnL vector (F-07 trade-order shuffle — *not* bootstrap
  resampling; the book specifies shuffle), rebuild the equity curve
  `equity = initial * cumprod(1 + pnl/initial)` (additive approximation:
  `initial + cumsum` — documented; identical at our PnL magnitudes), compute MDD.
- Vectorized: `n_iter` (10k) × `n_trades` (≤ ~2k) float64 ops → ~200 MB transient,
  runs in < 30 s in a single Celery prefork worker. Chunked (2k × 500) to keep peak
  memory < 100 MB.
- `McResult`: `n_iter, seed, mdd_p50, mdd_p90, mdd_p95, mdd_p99, median_final_wealth,
  mean_final_wealth, prob_profit, single_run_mdd (reference)`.
- **F-14:** `median_final_wealth` is the headline comparison number; `mean` is stored
  for reference only and must never appear in the WebServer headline (doc 02 enforces).
- Floor: `n_iter >= 10000` enforced in code (00 §8).

## 7. Cost wiring (F-11, F-19)

In `app/backtesting/engine.py::run_backtest`, before `cerebro.run()`:

```python
profile = resolve_cost_profile(exchange, instrument_class, parameters.get('_cost_profile'))
cerebro.broker.setcommission(commission=profile.commission_bps / 10_000)
cerebro.broker.set_slippage_perc(perc=profile.slippage_bps / 10_000,
                                 slip_open=True, slip_limit=True, slip_match=False)
```

- `resolve_cost_profile` reads 00 §5 table (or `COST_PROFILE_OVERRIDE` JSON).
- After the run, `measure_slippage(bars, signal_bars)` (00 §5 formula) is appended to
  `full_results.slippage_profile = {"est_bps": …, "floor_bps": …, "charged_bps": max(est, floor)}`.
- Existing `settings.SLIPPAGE` (0.005) is retained as the binance floor default so
  pre-existing behavior is unchanged when no profile is requested.

## 8. Metrics extensions (`app/backtesting/metrics.py`)

Add to `calculate_all` (all net-of-costs, from the equity curve + trades):

```
var_95, var_99          # daily (per-bar) loss percentiles, negative numbers
cvar_95, cvar_99        # mean of losses beyond the VaR cutoff
median_wealth           # from MC when present, else final_capital (flagged)
avg_holding_bars        # mean bars between entry and exit
turnover                # sum(|position changes|) / bars
```

Existing columns untouched; new keys live in `full_results.metrics` (JSON) so the
`backtest_runs` schema needs **no migration** (parity with current WebServer
consumption).

## 9. API (new router `app/api/routes/validation.py`)

All under existing `APIKeyMiddleware` (00 §1). Base path `/validation`.

| Method & path | Purpose |
|---|---|
| `POST /validation/run` | enqueue validation |
| `GET /validation/{id}/status` | poll |
| `GET /validation/{id}` | full report (00 §4 shape) |
| `GET /validation?strategy=&symbol=&limit=` | history (newest first, verdict + key stats) |
| `POST /validation/{id}/approve` | human `needs_review → approved` (body: `{actor, reason}` — both required, else 422) |
| `GET /costs/profile?exchange=&instrument_class=` | 00 §5 table (informational) |
| `GET /risk/kill` | proxy of DE `GET /oms/kill` (00 §6); 503 passthrough |

Extended existing endpoints:
- `GET /strategies` → §3.7 meta (rationale, param_ranges, dof, book_refs, venue_fit).
- `GET /data/coverage` → gains `table_kind=daily` mode (doc 03 §5).

**`POST /validation/run` request:**

```json
{
  "run_id": "backtest_runs.id (optional — if omitted, stage-1 base run is created first)",
  "strategy": "donchian_breakout",
  "symbol": "BTCUSDT",
  "exchange": "binance",
  "timeframe": "1h",
  "start": "2019-01-01",
  "end": "2025-12-31",
  "parameters": {"entry_len": 40, "exit_len": 20},
  "kind": "full",
  "wfa": {"mode": "rolling", "n_windows": 4},
  "montecarlo": {"n_iter": 10000, "seed": 42},
  "timeframes": ["1h", "4h", "1d"]
}
```

**Response 202:**

```json
{"validation_id": "…", "status": "queued"}
```

**`GET /validation/{id}/status` response:**

```json
{"validation_id": "…", "status": "running", "stage": "wfa", "progress_note": "window 2/4"}
```

(stages per §4; `progress_note` free text for the UI spinner — no fake percentages.)

**Validation failure semantics:** `status: failed` + `error_message`; partial stage
results already computed are stored (audit). HTTP errors: 404 unknown id, 409
duplicate in-flight for the same (strategy, symbol, timeframe, params) — the second
request returns the existing id.

## 10. Kill-switch read (00 §6)

`app/validation/kill.py`:

```python
def kill_status(exchange: str) -> dict:
    """GET {DE_URL}/oms/kill with X-API-Key. Raises KillStateUnreadable on 503/timeout."""
```

- Used **only** in the v1.5 paper-dispatch path (doc 04). Not called by backtest or
  validation (research is not blocked by kill — 00 §6 rule).
- Fail-closed: timeout (2 s) or non-200 → raise; caller must treat as "cannot
  dispatch".

## 11. Celery (`app/validation/tasks.py`)

```python
@shared_task(bind=True, name="validation.run", queue="validation",
             soft_time_limit=1800, time_limit=2000)
def run_validation_task(self, validation_id: str): ...
```

- New queue `validation` (separate from the backtest queue so a WFA grid can't starve
  interactive backtests); worker: existing `celery worker` with
  `-Q backtest,validation` (compose update in 02/04 — one line).
- Task body: load request → stage machine (§4) → write `validation_runs` rows as each
  stage completes (crash-safe partials) → final verdict row.
- Progress: `self.update_state(state='PROGRESS', meta={'stage': …})` (read via
  `GET /validation/{id}/status` fallback).

## 12. Observability & reproducibility

- Every task logs a structured JSON line (existing loguru setup):
  `{"event": "validation.stage", "validation_id": "…", "stage": "wfa", "ms": 4123, "status": "ok"}`.
  These flow to Loki via the Alloy `demo-logs` pattern (monitoring repo) — the
  monitoring stack (Prometheus/Loki/Grafana) gets `tradingengine_validation_*`
  counters from a small `/metrics` endpoint (Prometheus text format) added to
  `app/api/routes/health.py`: `validation_runs_total{verdict=…}`,
  `validation_stage_seconds{stage=…}` (histogram), `gate_failures_total{gate=…}`.
- `code_sha` = `git rev-parse HEAD` at task start (stored per 00 §3) — every row is
  reproducible from (commit, request JSON, seed).
- `backtest_runs.full_results` gains `slippage_profile` (§7) and `metrics` extensions
  (§8) — additive JSON, no schema change.

## 13. Data preflight

Stage 0 reuses `app/data/coverage.py::build_report` (95% threshold, NSE session math).
For daily-timeframe runs the expected-bars math uses trading days (doc 03 §5) —
`expected_1m_bars` gains a `table_kind` branch rather than a new module.

## 14. Test plan (`tests/validation/`)

| # | Test | Asserts |
|---|---|---|
| 14.1 | Golden signals per strategy: 200-bar synthetic series with a known breakout/reversal pattern | exact signal sequence (bar indices) — no future-bar leakage by construction |
| 14.2 | WFA leak test: mutate 3 OOS bars post-hoc and re-run OOS metrics | OOS metrics unchanged **only if** mutation is outside OOS; changed if inside (both directions tested) |
| 14.3 | WFA windowing: rolling + anchored window sets | no IS/OOS bar overlap; OOS(i) disjoint from IS(i+1) |
| 14.4 | MC statistics: known PnL vector, 20k iters | mean of MDD distribution within 5% of analytic single-run MDD; median ≥ 0 |
| 14.5 | MC floor | `monte_carlo(n_iter=9999)` raises |
| 14.6 | Gate thresholds: boundary values at each PASS/FAIL edge (0.10 DoF ratio, 0.5 WFE, 0.25 MDD, 15 trades) | deterministic status; `na_reason` mandatory on NA |
| 14.7 | Verdict derivation matrix | all 8 PASS/FAIL/NA × hard/soft combinations |
| 14.8 | Cost wiring: run with/without profile on identical bars | charged commission matches profile; fills at next-bar open (assert fill price == open[t+1] ± slippage) |
| 14.9 | `POST /validation/run` duplicate guard | second call 409s with existing id |
| 14.10 | `approve` endpoint | 422 without `reason`; 200 with; `verdict_by`/`verdict_reason` persisted |

Run under existing `pytest.ini` conventions; no network, no DB (sqlite in-memory or
`testing.postgresql` per existing pattern).

## 15. Phases & acceptance

| Phase | Deliverable | Acceptance (all must hold) |
|---|---|---|
| **A** — validation core | §4 gates, §5 WFA, §6 MC, §8 metrics, §7 cost, `validation_runs`, tasks | Tests 14.2–14.8 green; one `full` validation on `rsi`/BTCUSDT/1h completes and stores a complete 00 §4 report |
| **B** — strategies | §3.1–3.5 + registry + goldens | Tests 14.1 green; `GET /strategies` shows new meta; each strategy has ≥ 1 completed base run on binance 1h + 4h |
| **C** — API hardening | §9 endpoints, §12 metrics endpoint, 409/422 semantics | Tests 14.9–14.10 green; OpenAPI documented; all routes auth-gated |
| **D** — regime feed | regime.py + NIFTY-50/BTC daily series (doc 03 §4) | gate `regime` returns per-regime stats on BTCUSDT 1d run |
| **E** — v1.5 bridge | `shared/strategies/donchian.py` (SignalStrategy), kill check, DE allow-list entry | doc 04 acceptance; paper intent visible in `signal_intents` |

Estimates (planning, not commitments): A ≈ 3–5 dev-days, B ≈ 2–3, C ≈ 1–2, D ≈ 1, E ≈ 2.

## 16. Risks

| Risk | Mitigation |
|---|---|
| WFA optimization cost on 1m data | WFA runs on 1h/4h/1d only (1m is slippage data, never a WFA timeframe); combo cap 40 |
| MC memory on long trade series | chunked loops; cap series at 5k trades (subsample oldest, log it) |
| backtrader slippage semantics surprises | test 14.8 pins exact fill price |
| Strategy null results (S3 likely) | expected outcome; recorded as `rejected` rows — the report is the deliverable |
| Kestner Ch.8 figures stale (F-28) | gate battery is the re-validation; book numbers are priors, never gates |
| 1m BTCUSDT ends 2026-12-01 (data edge) | runs end ≤ 2025-12-31 by default; preflight surfaces coverage gaps (409 with report) |
