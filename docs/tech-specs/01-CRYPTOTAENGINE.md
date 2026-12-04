# 01 — CryptoTAEngine (core spec)

> **v0.4 (2026-12-04):** revised against the book corpus; changes in `00` §9, deviations
> and open decisions in `00` §10. Older version notes below are history.

**v0.3** — revised 2026-12-03 after second review (see 00 §9 for the change list;
v0.3 corrects the DSR formula, the gate series, the ledger, the benchmark test, the
MC gate, and the sizing units).
Scope: strategies, validation module, cost wiring, API, Celery, tests.

---

## 1. Goals / non-goals

**v1 goals**
1. New strategies in the existing registry: Donchian, MA-cross, TSMOM (trend),
   Kestner volume-reversal (counter-trend, F-22), oscillator-regime (null-result
   candidate). **Long-only v1.** Parameters expressed in **days** so the same
   economic strategy runs comparably across timeframes (F-06).
2. A **validation module** that turns any backtest into a FIRM_RULES verdict,
   centered on **multiple-testing-corrected inference** (Deflated Sharpe Ratio over a
   deduplicated trial ledger; PBO = NA in v1), walk-forward (F-05) with the
   stitched walk-forward series as the single gate series, a **benchmark gate vs
   buy-and-hold at matched exposure** (`alpha_ann > 0` hard; `t_alpha ≥ 2.0` soft),
   Monte-Carlo (shuffle MDD → sizing; block-bootstrap `pnl_p05 > 0` edge gate),
   regime (F-08), single-trade dependence (F-09 #4), costs (F-11/F-17), and one-unit
   sizing (F-12/F-13/F-07). Persisted to `validation_runs` + `trial_ledger`.
3. API + Celery + DB so WebServer (doc 02) drives and displays it.

**Non-goals (v1):** live/paper dispatch (doc 04, v1.5), options (S6 — data-gated),
stat-arb short leg (S4 — data-gated), US equities, market making (F-18), S5
seasonality (excluded — criteria in §3.7), any gate override, any threshold change
after 00 §6 freeze.

## 2. Module map (new files)

```
app/strategies/trend.py                     # DonchianBreakout, MACross, TSMOM
app/strategies/kestner_volume_reversal.py   # KestnerVolumeReversal
app/strategies/oscillator_regime.py         # OscillatorRegime
app/validation/__init__.py
app/validation/schemas.py                   # GateRecord, WfaResult, McResult, BenchResult, MtResult, SizingProposal
app/validation/cost.py                      # CostProfile, resolve_cost_profile(), slippage diagnostic
app/validation/metrics_ext.py               # VaR/CVaR, beta/alpha/IR, single-trade stats
app/validation/multiple_testing.py          # deflated_sharpe(), ledger I/O (PBO = NA in v1, no function)
app/validation/gates.py                     # one function per gate + run_all_gates() + derive_verdict()
app/validation/wfa.py                       # walk_forward() — §4.0 window plan
app/validation/montecarlo.py                # shuffle_mdd(), block_bootstrap()
app/validation/timescale.py                 # run_timescale()
app/validation/regime.py                    # split_by_regime(), index/daily feeds
app/validation/sizing.py                    # propose_sizing() — one unit (notional/equity), three ceilings (§4.8)
app/validation/store.py                     # ValidationRun + TrialLedger models
app/validation/tasks.py                     # run_validation_task
app/api/routes/validation.py                # FastAPI router
tests/validation/                           # §14
```

Existing files touched: `app/strategies/registry.py`, `app/backtesting/engine.py`
(cost wiring §7), `app/backtesting/metrics.py` (§8), `app/api/routes/__init__.py`,
`app/celery_app.py`, `app/core/config.py`.

**Backtrader vs vectorized (review point 9):** backtrader (event-driven) is used for
**single-run fidelity** — base run, WFA window runs, timescale runs — where fill
model, position state and cost accounting must be exact. The vectorized numpy path
(`montecarlo.py`, `multiple_testing.py`, `metrics_ext.py`) is the fast path for the
10k-iteration statistics and grid pre-screening. This matches CLAUDE.md's note
("for very large optimizations, consider vectorbt instead of Backtrader"): if a WFA
grid proves too slow, the grid pre-screen may move to a vectorized evaluator, but the
**final** metrics for any reported run always come from the backtrader run.

## 3. Strategies

All inherit `BaseStrategy` / `LongOnlyStrategy` (v1 long-only; the short leg is v1.5 —
this reconciles the proposal's long/short S1: long/short is *post-v1.5*, not dropped).
F-03 order: entry → costs → (guarded) optimization → fixed exits. F-28: book numbers
are priors; the gate battery decides.

**Parameter convention (v0.2):** windows are declared in **days**; the engine converts
to bars: `bars = max(1, round(days × bars_per_day[tf]))` with
`bars_per_day = {1m: 1440, 1h: 24, 4h: 6, 1d: 1}` (crypto); NSE uses the session
length from `coverage.py` (375 1m bars/day → 1h: 6, 1d: 1). This is what makes F-06
"identical parameters" meaningful across bar lengths: the *economic* window is
identical; the bar count is derived.

### 3.1 `donchian_breakout` (S1 trend — primary)

- **Rationale (F-01):** trend persistence. Kestner's benchmark 40/20 channel breakout
  (Ch.4; rules also used in Ch.7). F-28: book results are 1990–2001 US futures/stocks,
  gross of costs.
- **Entry (v0.4, per Kestner — closes, not highs/lows):**
  `close[t] > max(close[t−E : t])`, current bar excluded.
- **Exit:** `close[t] < min(close[t−X : t])`. Fixed at design (F-03, F-15 level 1).
- Kestner trades long and short; v1 takes the long side only (§3.7).
- **Params (days):** `entry_days` default **40** (20–60 step 10); `exit_days` default
  **20** (10–30 step 5).
- **Timeframes:** 1h, 4h, 1d. **Venues:** binance (primary).

### 3.2 `ma_cross` (S1 — control)

- SMA fast/slow cross, long on golden cross, flat on death cross.
- `fast_days` 10 (5–20 step 5), `slow_days` 40 (20–60 step 10), enforced `fast < slow`.
- DoF = 2.

### 3.3 `tsmom` (S1 — slow momentum)

- Long while `close[t] > close[t−lookback]`, flat otherwise (long-only; no short leg v1).
- `lookback_days` ∈ {63, 126}, default 126. v0.4: 252 is removed because it needs a
  ~7-year IS window to satisfy F-04 (§4.0), more than the BTC history supports with
  warm-up and two OOS windows.

### 3.4 `kestner_volume_reversal` (S2 counter-trend — F-22 module)

- **Rationale (F-01):** a large move on shrinking volume lacks participation and
  reverts. Kestner Ch.8 p.232–234 (attributed to Cooper's weekly-reversal research).
  Reported for **stocks**: Sharpe 1.15, K 0.49, 9/12 years, **long and short, gross of
  costs**, 1990–2001. A prior only (F-28).
- **Rule (v0.4 — restored to the book; v0.2/v0.3 used a 252-window z-score > 2 and a
  20-day mean volume, which is a different and far rarer signal):**
  1. `move_t = close[t]/close[t−5d] − 1`.
  2. `sigma_t` = standard deviation of **1-day** returns over the last **100 days**.
  3. `vol_ratio_t = mean(volume over (t−5d, t]) / mean(volume over (t−10d, t−5d])`
     ("five-day average volume beginning 10 days prior").
  4. **Buy** when `move_t < −k × sigma_t` AND `vol_ratio_t < relvol_max`.
- **Exit:** 5 days after entry. No stop (book rule).
- **Interpretation notes:** (a) the book says "100-day standard deviation of price
  changes" without naming the change horizon; we read it as 1-day changes, which is
  consistent with the book's ~13 trades per stock per year. (b) Returns replace price
  differences because BTC price levels are not stationary. (c) Long side only in v1,
  so the book statistics do not describe this variant.
- **Params:** `k` default **1.0** (1.0, 1.5, 2.0); `relvol_max` default **0.75**
  (0.65, 0.75, 0.85).
- **Timeframes:** 1h, 4h, 1d (all windows in days, rolling). **Venues:** binance.

### 3.5 `oscillator_regime` (S3 — null-result candidate)

- Kestner's oscillator results were mostly **negative** (MEOS: −$21.0M in stocks but
  +$12.5M in futures; he suggests inverting Adjusted Stochastic). We run this **to test whether the negative result reproduces
  on 2017–2026 crypto** — a `rejected` verdict is a first-class, stored outcome (F-02
  step 5). Not a candidate for approval on v1 expectations.
- **Entry (long):** (`RSI(14) < oversold` OR `Stoch(14,3,3) %K < 20` OR close <
  `BB(20, 2.0)` lower) **AND** `close[t] > SMA(close, 200d)` (regime filter).
- **Exit:** `RSI(14) > 70` OR 10 days, whichever first.
- `oversold` 30 (20–40 step 5). DoF = 1.

### 3.6 `statarb_pairs` (S4 — **data-gated, v1.5**)

Specified, **not built in v1** (needs `nse_equity_daily` + short leg/F&O). Design:
cointegration screen (half-life < 20d, ADF p < 0.05), z-entry |z| > 2, z-exit |z| < 0.5,
hedge ratio from the cointegrating vector, net-beta-low sizing (F-24 ballast).
Survivorship caveat applies (00 §5 `bias_disclosures`). Re-spec from scratch when data
exists — no coding against the empty table.

### 3.7 Scope reconciliation (v0.2 — review point 8)

| Item | v0.1 state | v0.2 (canonical) |
|---|---|---|
| S1 direction | spec long-only vs proposal long/short | **long-only in v1**; long/short = v1.5+ (needs venue shorting/F&O) |
| S5 seasonality | absent from spec | **excluded v1**: INVENTORY §4 scores crypto fit 1/3 and limits the module to US. Revisit (v2): ≥ 5y daily data + a calendar effect documented in Ruggiero or Pruitt + a pre-registered hypothesis |
| S6 options | "out of scope" | **data-gated, out of v1** (consistent wording everywhere; no chain/IV data) |
| "vectorized backtest" | proposal wording | backtrader = single-run fidelity (above); vectorized = statistics fast path |
| NSE benchmark | NIFTY 50 implied | **NIFTY 50 = regime label only (not tradable)**; NSE v1 universe = RELIANCE, benchmark = RELIANCE B&H (doc 03 §3) |
| F-rule citations | mixed | canonical = FIRM_RULES.md (00 §9 log) |

### 3.8 Registry extension

`STRATEGY_META` entries gain: `param_ranges` (in **days**), `dof`, `rationale`,
`book_refs`, `venue_fit`, `regime`, `long_only`, `timeframes`, `window_unit: "days"`.
`GET /strategies` returns verbatim; WebServer renders and constrains inputs to
`param_ranges` (guarded grid — the UI cannot invent values).

## 4. Validation pipeline

`run_validation(validation_id)` (Celery, §11), stage order:

```
0 preflight        coverage ≥ 95% + window plan (§4.0) + runtime estimate
1 wfa              per window: optimize on IS, run that window's best params on its
                   OOS; stitch the OOS segments  → ledger rows (wfa_is)
2 gate series      the stitched walk-forward result: costs on, f = 1.0
3 base reference   book-default params on the full sample (base_run); not a gate
4 dof              F-04, per IS window                                       (hard)
5 multiple_testing DSR over N distinct trials, daily returns                 (hard)
6 benchmark        gate series vs beta-matched B&H                           (hard)
7 montecarlo       shuffle MDD (→ f_dd) + block bootstrap edge               (hard)
8 timescale        3 TFs, identical per-window day-params           (hard + soft)
9 regime           bull/bear split (F-08)                                    (hard)
10 single_trade, costs, biases                                               (hard)
11 trade_sample    OOS trades ≥ 30                                           (soft)
12 sizing          f = min(f_risk, half_kelly, f_dd, 1.0) — §4.8             (soft)
13 verdict
```

**The gate series (v0.4 — fixes a look-ahead leak in v0.3).** v0.3 took the median of
the per-window best params and ran that one set over all OOS segments. The windows
roll, so later IS windows contain earlier OOS segments: the median was partly chosen
on the data used to judge it. v0.4 follows Pardo's walk-forward (Ch.11): **each OOS
segment is run only with the params optimized on the IS window that precedes it**, and
the segments are stitched. Every gate evaluates this series. It judges the *procedure*
(re-optimize on schedule, F-25), not one parameter set.

**Candidate for paper trading:** one further optimization on the most recent IS window
(ending at the data end). It never contributes to the gate series.

**Sharpe convention (v0.4):** all DSR and benchmark statistics use **daily** returns
(equity resampled to 1 day), whatever the bar size. v0.3 compared per-bar Sharpes of
trials from different timeframes, which are not on one scale.

A stage's FAIL does **not** short-circuit later stages (full report = the audit trail);
only stage 0 failure aborts (nothing to run).

### 4.0 `dof` (F-04, F-09 #1 — hard) and the window plan

v0.1 divided the parameter count by the bar count, and v0.2/v0.3 retired the gate as
vacuous. **That definition was wrong, not the rule.** Pardo (Ch.13 p.292–293) charges
one degree of freedom for **every data point needed to calculate an indicator**, plus
one per rule, and wants more than 90% of the sample left. Used that way, it can fail.

- `used` = longest indicator lookback in the grid + 1 per further indicator and rule
  (an indicator sharing the longer one's data counts as a rule, p.293).
- `original` = closes in the IS window. Conservative: Pardo's p.293 examples count all
  four OHLC fields, his p.130 example counts days.
- PASS iff `used / original < 0.10` for the IS window. In day units the ratio is the
  same on every timeframe.
- Registry carries `dof_used`. **Window plan:** `IS = max(2 years, dof_used / 0.10
  days)` rounded up to 6 months; `OOS = 6 months`.

| Strategy | `dof_used` (max grid) | IS | Approx. OOS windows, BTC 2017-08 → 2025-12 |
|---|---|---|---|
| `donchian_breakout`, `ma_cross` | ~64 | 2 y | ~12 |
| `tsmom` | ~129 | 4 y | ~8 |
| `kestner_volume_reversal` | ~105 | 3 y | ~10 |
| `oscillator_regime` | ~207 | 6 y | ~4 |

### 4.1 `multiple_testing` (F-09, F-10)

The v0.1 gate (`n_params/n_bars < 0.10`) passed by construction for every strategy and
is **retired as a gate** (retained as an informational number in the gate detail, per
F-04). The real overfitting control is the count of things tried.

```python
def deflated_sharpe(sr_hat: float, T: int, skew: float, kurt: float,
                    trial_srs: list[float]) -> float:
    """DSR — Bailey & López de Prado, "The Deflated Sharpe Ratio" (2014).
    External to the 9-book corpus.
    All Sharpes here are DAILY, non-annualized, over the same OOS date span;
    T = number of days. Annualized Sharpes are for
    display only — mixing units in this formula is the v0.2 defect (00 §9 v0.3)."""
    N = len(trial_srs)
    if N == 1:
        S0 = 0.0   # exact: E[max of one standard-normal draw] = 0
    else:
        gamma = 0.5772                                  # Euler–Mascheroni
        var_trial = float(np.var(trial_srs))
        S0 = math.sqrt(var_trial) * ((1 - gamma) * norm.ppf(1 - 1/N)
                                     + gamma * norm.ppf(1 - 1/(N * math.e)))
    var_sr = 1.0 - skew*sr_hat + (kurt - 1)/4 * sr_hat**2   # kurt = non-excess
    return norm.cdf((sr_hat - S0) * math.sqrt(T - 1) / math.sqrt(var_sr))
```

**What was wrong in v0.2 (both errors, stated plainly):**
1. **Units.** `S0` must be on the same (per-bar) scale as `sr_hat`; the spread of the
   trial Sharpes — `√Var(trial_srs)` — sets that scale. v0.2 computed `S0` as a pure
   O(1) constant and subtracted it from an O(0.01–0.05) per-bar Sharpe, then
   multiplied the difference by `√T` (~90 for 8k bars). Net effect: `S0` was orders
   of magnitude too large → DSR ≈ 0 for any realistic candidate → the gate would
   **reject everything**. (A gate that always fails is a gate that measures
   nothing.)
2. **Constant.** v0.2's `LAMBDA = 0.7978845608` is neither Euler–Mascheroni's γ
   (0.5772) nor anything else in the paper; the correct weight on
   `Φ⁻¹(1−1/(N·e))` is γ itself.

- `N` = number of **distinct** trials on this symbol — deduplicated ledger rows
  (00 §4: same strategy+tf+params = one trial, ever), **after** this run's inserts
  (which are idempotent). First-ever run has N = 1 → `S0 = 0` exactly (no
  multiple-testing correction; the formula above is for N ≥ 2). The gate tightens
  as we try more things — that is the point, not a bug.
- `sr_hat` = daily Sharpe of the gate series. `trial_srs` = daily Sharpe of each
  distinct trial, run with fixed params on its **own** timeframe over the gate series'
  date span (cached backtrader runs; no second implementation).
- `T` = days in the gate series; `skew`/`kurt` of its daily returns.
- Detail field carries `N, var_trial, S0, sr_hat, T` — the magnitude check a reviewer
  can do by eye (the v0.2 failure mode becomes impossible to ship unnoticed).
- PASS: `DSR ≥ 0.95` (00 §6, frozen).

**PBO — NA in v1.** Probability of Backtest Overfitting (Bailey, Borwein, López de
Prado & Zhu; external to the corpus) is the fraction of splits in which the in-sample
best variant ranks below the median out of sample. It needs many extra engine runs.
Soft gate, NA with reason; re-spec in v1.5.

- **Snooping is controlled, not merely logged** (F-10): DSR consumes the deduplicated
  count (00 §4), the ledger is append-only and deduplicated, and every manual
  backtest is in the domain.


### 4.2 `wfa` (F-05, F-09 #3/#5)

```python
@dataclass
class WfaWindow:
    index: int
    is_start: str; is_end: str; oos_start: str; oos_end: str
    is_metrics: dict; oos_metrics: dict; best_params: dict
    combos_evaluated: int

@dataclass
class WfaResult:
    mode: str            # 'rolling'
    preset: str          # 'is_<n>y_oos_6m' (§4.0 window plan)
    windows: list[WfaWindow]
    wfe: float
    oos_trades_total: int
    variants_tested: int
    optimization_metric: str   # always net 'sharpe_ratio'
    candidate_params: dict     # best on the most recent IS window; paper only
    param_stability: dict      # per-param: {n_distinct, bests:[…]}
    timing_probe: dict         # {'t1_combo_ms':…, 'est_total_ms':…, 'budget_ms':…}

def walk_forward(strategy: str, symbol: str, exchange: str, timeframe: str,
                 start: str, end: str) -> WfaResult
```

**Window lengths (v0.4):** from the §4.0 window plan. F-05's 1-year/3-month preset is
for intraday systems. All v1 strategies have multi-day horizons even on 1h bars, and a
1-year IS would fail F-04 for them, so they are treated as slower systems (00 §10, D1).

- **Window construction (identical to §5's math — v0.3 removed the offset drift in
  this bullet):** let `O = OOS length`, `I = IS length`, `t = end`. Window 1:
  `OOS = [t − O, t)`, `IS = [t − O − I, t − O)`; then `t = t − O` and repeat.
  Windows stop when the IS start would cross `start`. OOS windows are adjacent and
  disjoint; every IS strictly precedes its OOS. **Minimum 2 windows; if the span
  supports fewer, preflight FAILs** (insufficient sample for WFA — reported, not
  silently skipped).
- **Leak rule (hard):** params applied to OOS_i are fitted only on bars before OOS_i
  (a later window's IS may contain an earlier OOS; that is normal rolling WFA); OOS windows are mutually disjoint. Self-tested in
  12.3.
- **Per-window optimization:** grid = registry `param_ranges` (day values), **≤ 25
  combos (v0.3 — was 40)** (distance sampling: extremes + midpoints), objective =
  **net** Sharpe on IS (costs in, F-03). Every *distinct* combo → `trial_ledger`
  (`context='wfa_is'`; the dedup key makes re-rows across windows impossible, 00 §4).
- **Runtime:** preflight times one window × one combo and stores the estimate. The
  Celery time limit is set from it. Windows are **never** truncated to save time (v0.4:
  that would make verdicts depend on machine speed); over a 4 h ceiling, preflight FAILs.
- **Stability:** `param_stability` reports how often the per-window best changes
  (Pardo Ch.10: robust strategies vary little across parameter sets). Reported only.
- **WFE (v0.4, Pardo Ch.11):** annualized OOS profit ÷ annualized IS profit, pooled
  over all windows. v0.3 used a ratio of Sharpes, which is not the book's statistic.
  If pooled IS profit ≤ 0 → FAIL. Pardo: robust strategies exceed 50–60%.
- **Gate `wfa`:** PASS iff `wfe ≥ 0.50` AND stitched OOS profit factor `> 1.0` AND
  `oos_trades_total ≥ floor(tf)` (00 §6: 1h ≥ 40, 4h ≥ 20, 1d ≥ 10, 1m ≥ 100) AND
  `oos_trades_total ≥ 0.5 × expected` (expected = Σ OOS_bars / avg_holding_bars).

### 4.3 `benchmark` (v0.2 addition — the beta problem)

A long-only BTC strategy from 2017–2025 clears "PF > 1" on beta alone. The regime
gate helps; the benchmark gate is what bites.

```python
@dataclass
class BenchResult:
    bh_return_ann: float; bh_maxdd: float; bh_sharpe: float
    beta: float                     # cov(s,b)/var(b) over the gate series' period returns
    alpha_ann: float                # (r_s − beta·r_b) annualized
    t_alpha: float                  # mean(r_excess)/std(r_excess) × √T   (T = gate-series days)
    ir_ann: float                   # mean(r_excess)/std(r_excess) × √periods_per_year (reported;
                                    # note ir_ann ≈ t_alpha × √(periods_per_year/T) — v0.2's
                                    # "IR > 0.2" floor was a t ≈ 0.5 test, which is why t is the gate)
    corr_to_breakout: float         # daily-PnL correlation with the 40/20 benchmark
                                    # (F-21 contribution evidence; reported, not a gate)
    sample_disclosure: dict         # bars, years, regime_cycles, oos_trades
    na_reason: str | None           # e.g. "beta <= 0: strategy not a long-beta proxy"

def benchmark_vs_buyhold(strategy_returns: np.ndarray, bars: pd.DataFrame,
                         costs: CostProfile) -> BenchResult
```

- B&H: enter at first bar open, exit at last bar close, **taker costs charged**
  (2 fills), same initial capital. Computed on the **gate series** (stitched OOS,
  §4 stage 2), same bars as the candidate — the comparison is bet-for-bet.
- **Two gates (v0.4):** `benchmark` (hard) PASS iff `alpha_ann > 0`;
  `benchmark_significance` (soft) PASS iff `t_alpha ≥ 2.0`, so a miss gives
  `needs_review`. `ir_ann` is reported context.
  Why the t-stat (v0.3 fix): v0.2's floor `ir_ann > 0.2` over a ~7-year daily
  series corresponds to a t-statistic of ≈ 0.5 — that is *not* evidence the excess
  is non-zero, so the gate passed noise. `t_alpha ≥ 2.0` is the significance test
  it was supposed to be (≈ 95% two-sided), pre-registered like the others.
- If `beta ≤ 0` (strategy is not a long-beta proxy, e.g. mostly flat): gate **NA**
  with `na_reason` (report only) — the point of the gate is to strip beta from
  long-bias strategies, not to punish flat ones. An NA benchmark gate is rendered
  **prominently in the UI with its full B&H statistics** (the report always carries
  `bh_return_ann/bh_maxdd/bh_sharpe`), so the user sees what was *not* being judged.
- **Sample disclosure (v0.2):** the report carries `regime_cycles` (count of
  200d-MA regime flips), `years`, `oos_trades` — the user-facing truth that "9,000
  bars" is really ~3 bull/bear cycles.

### 4.4 `montecarlo` (v0.2 rework — the tautology is gone)

The v0.1 gate (`median_final_wealth ≥ initial`, `prob_profit > 0.5`) **cannot fail
under shuffling** — the PnL sum is invariant to order, so both restate "net profit >
0", and a "wealth histogram" would be a single spike. Both are removed. What remains:

**(a) Shuffle → drawdown (F-07, unchanged in kind):**

```python
def shuffle_mdd(trade_pnls: np.ndarray, n_iter: int = 10_000, seed: int = 42) -> dict:
    # per iter: permute PnL vector → equity path (initial + cumsum) → MDD
    # returns {mdd_p50, mdd_p90, mdd_p95, mdd_p99, n_iter, seed}
    # p95 is the F-07 planning number; in v0.3 it drives sizing (f_dd, §4.8) and the
    # F-27 kill line (kill_line = f × mdd_p95) — it is no longer a gate clause
```

**(b) Block bootstrap → wealth + edge (F-14, F-09 #3 — the real wealth distribution):**

```python
def block_bootstrap(daily_pnls: np.ndarray, block_len: int, n_iter: int = 10_000,
                    seed: int = 42, initial_capital: float = 10_000.0) -> dict:
    # input = daily PnL of the gate series (v0.4: v0.3 resampled a TRADE vector with a
    #   block length measured in bars, which does not fit together)
    # block_len = median holding period in DAYS (minimum 5; capped at 10% of series)
    # per iter: resample contiguous blocks WITH REPLACEMENT up to the series length
    #   → total_pnl (varies across iters) → final_wealth
    # returns {pnl_p05, pnl_p50, pnl_p95, wealth_p05, wealth_p50, wealth_p95,
    #          prob_profit, n_iter, seed, block_len}
```

- `prob_profit` (F-14: median + probability of profit) is now **meaningful** — under
  bootstrap the totals vary, so it is a real statistic, not a tautology.
- **Gate `montecarlo` (hard):** PASS iff **`pnl_p05 > 0`** — the edge survives the
  5th percentile of 10k resamples. That is the *sole* MC gate.
- **The MDD clause is out of the gate (v0.3 fix):** v0.2 also required
  `f_proposed × mdd_p95 ≤ 25%` — but `f_proposed` is *chosen* by the sizing stage
  before this check, so the clause passed **by construction** (sizing sets
  `f = min(…, 25%/mdd_p95, …)`), and a gate that cannot fail is decoration. v0.3
  moves the same requirement to where it has force: **sizing** — `f_dd = 25%/mdd_p95`
  is one of the min() terms in §4.8, so the F-07 planning number (p95 MDD is the
  planning drawdown) now *constrains the position size* instead of rubber-stamping it.
  `mdd_p95` (unit exposure, from the shuffle) is still reported, and the derived
  `kill_line = f × mdd_p95 ≤ 25%` by construction (F-27 line, 00 §8; §4.8).
- Vectorized, chunked (2k × 500 trades), peak < 100 MB; floor `n_iter ≥ 10_000`
  enforced in code (raises below).

### 4.5 `timescale` (F-06)

The same per-window day-params on 1h/4h/1d over the same OOS span.
- **`timescale` (hard):** PASS iff at least 2 of 3 timeframes have positive net Sharpe.
  F-06: "a strategy that only works on one timescale is rejected" (v0.3 made all of
  F-06 soft).
- **`timescale_consistency` (soft):** PASS iff all 3 are positive, `max(MDD)/min(MDD)
  ≤ 2.0`, and each clears its trade floor.

### 4.6 `regime` (F-08, hard) + `single_trade` (F-09 #4, hard)

```python
def gate_regime(*, bull_bars: int, bear_bars: int,
                bull_trades: int, bear_trades: int, bull_pf: float,
                bear_pf: float, tf: str) -> GateRecord
# split: 200-DAY SMA (crypto: price above 200-day SMA = bull) /
#        NIFTY 50 vs its 200-day SMA (NSE) — regime LABELS only, never a signal.
#        v0.3: v0.2 said "200-bar" — on 1h that is 8 days; the daily convention
#        (and the book's) is 200 *days*, converted to bars per timeframe (§3).
# PASS: trades >= 5 each (1d: >= 3), max(bull_pf, bear_pf) > 1.0, min >= 0.3
# FAIL (v0.4): bull_bars == 0 or bear_bars == 0. F-08 requires both regimes in the
#   test sample; v0.3 returned a justified NA, which let such a run be approved.
# detail: per-regime bars, trades, PF, P&L contribution + regime cycle count
```

```python
def gate_single_trade(*, max_trade_pnl: float, total_pnl: float) -> GateRecord
# PASS iff total_pnl > 0 and max_trade_pnl / total_pnl < 0.50
# a strategy whose profit is one lucky trade fails here (F-09 #4)
```

### 4.7 `costs` (F-11, F-17 — hard) + `biases` (F-10 — hard)

```python
def gate_costs(*, costs_charged: bool, net_pf: float,
               total_costs: float, gross_profit: float) -> GateRecord
# PASS: costs_charged (commission + slippage floor present in fills),
#       net_pf > 1.0, total_costs < 0.5 × gross_profit

def gate_biases(*, golden_tests_passed: bool, survivorship_disclosed: bool,
                ledger_rows: int) -> GateRecord
# PASS: golden tests green (no future-bar access — §12.1),
#       survivorship disclosure present in the report (F-10: our universe is
#       survivors; we disclose rather than pretend), ledger_rows > 0 (snooping count exists)
```

**What this gate actually does (v0.3, stated honestly):** its teeth are the golden
test (a real no-lookahead test) and the snooping count — the latter now *enforced*
by DSR (§4.1), not merely recorded. The survivorship clause is a **disclosure
requirement, not a test**: survivorship is a property of the data corpus, not of
the strategy code — no code check can verify it. v0.2 presented all three clauses
as equivalent checks; v0.3 keeps the clause only to force the report to carry the
disclosure (F-10), and says so.

### 4.8 `sizing` (v0.3 rework — one unit, three ceilings)

**The v0.3 rule, stated first:** every term in the sizing min() is the **same
quantity — position notional as a fraction of current equity** — and the result `f`
is that same quantity. v0.2's spec did not declare the unit of its terms, so its
worked example read three ways at once ("0.2% risk", "3.9× leverage", "8.9% notional"
all describe the same number). One declared unit makes that impossible. v1 has no
leverage, so the cap is `f ≤ 1.0`.

The rules (FIRM_RULES): **F-13** — "No single trade risks more than 1% of current
equity" (1% is **risk**, not notional). **F-12** — "Position size = min(half-Kelly
fraction, fixed-fractional cap)". Both are ceilings on the same quantity; v0.3 adds
a third (F-07's planning drawdown, which §4.4 removed from the MC gate precisely
because it belongs *here*).

```python
@dataclass
class SizingProposal:
    # --- inputs (all measured on the gate series, OOS) ---
    oos_trades: int
    win_rate: float        # p
    avg_win_pct: float     # W̄: mean win as a fraction of ENTRY NOTIONAL (e.g. 0.032)
    avg_loss_pct: float    # L̄: mean loss as a fraction of entry notional (e.g. 0.023)
    L_max: float           # worst losing-trade loss fraction on the gate series (v0.4:
                           # F-13 says "no single trade"; a p95 lets 1 loss in 20
                           # exceed it). p95 and median are reported. With no stop,
                           # a future trade can still lose more.
    mdd_p95: float         # from §4.4(a), unit exposure (f = 1.0)

    # --- ceilings, ALL in notional/equity ---
    f_risk: float          # = 1% / L          (notional whose p95 loss = 1% of equity)
    half_kelly: float      # = 0.5 × (p·W̄ − q·L̄) / (W̄·L̄), floored at 0   (exact Kelly, below)
    f_dd: float            # = 25% / mdd_p95   (F-07 planning drawdown → notional cap)
    leverage_cap: float    # 1.0 (v1, no leverage)

    # --- result ---
    f: float               # = min(f_risk, half_kelly, f_dd, leverage_cap)
    binding: str           # 'risk' | 'kelly' | 'drawdown' | 'leverage_cap'
    notional: float        # f × equity, in venue currency
    price: float; qty: float; lot: str
    risk_per_trade_p95: float   # f × L        (≤ 1%; = f × L_max)
    kill_line: float            # f × mdd_p95  (F-27 halt line, 00 §8; v1.5 wiring)
    kelly_reliable: bool        # False if oos_trades < 30 (Kelly estimate wide — flagged)
    basis: str                 # "OOS n=54, p=0.52, W̄=3.2%, L̄=2.3%, L_max=8.0%, mdd_p95=28%"

def propose_sizing(*, oos_trades: list[TradeRecord], equity: float,
                   price: float, venue: str, mdd_p95: float) -> SizingProposal
```

**The exact Kelly term (v0.3 — v0.2's was the wrong unit's Kelly).** v0.2 used
`f* = (pb − q)/b` — the textbook Kelly for a bet that wins `b` units and loses **1
full unit**. Our trades lose only `L̄` of each notional unit, so the growth-optimal
notional fraction for payoff `(W̄, L̄)` (both as fractions of entry notional) is:

```
g(X) = p·ln(E + W̄X) + q·ln(E − L̄X)   →   f* = X*/E = (p·W̄ − q·L̄) / (W̄·L̄)
```

which reduces to the textbook `(pb − q)/b` only when `L̄ = 1`. With small loss
fractions (ours: ~2–4%) the textbook form **understates** the growth-optimal size
by ~1/L̄; the exact form is what F-12's "half-Kelly fraction" refers to, evaluated
on our actual payoff. `half_kelly = 0.5 × f*`, floored at 0 (negative expectancy →
zero size; F-17 rejects it upstream anyway).

**Worked example (v0.3, replaces v0.2's ambiguous one).** $10k equity; OOS:
p = 0.52, W̄ = 3.2%, L̄ = 2.3% (b = W̄/L̄ = 1.4), L_max (p95 loss) = 4.6%,
mdd_p95 (unit exposure) = 28%.

| Term | Value (notional/equity) | Reading |
|---|---|---|
| `f_risk = 1%/8.0%` | **12.5%** | worst observed loss = 12.5% × 8.0% = **1.0% of equity** (F-13) |
| `half_kelly = 0.5 × (0.52·0.032 − 0.48·0.023)/(0.032·0.023)` | 0.5 × 7.6 = 3.8 → **capped 100%** | with small loss fractions the growth-optimal size exceeds the no-leverage cap — reported, not hidden |
| `f_dd = 25%/28%` | **89.3%** | p95 drawdown at this size = 89.3% × 28% ≈ 25% = the F-07 planning line |
| **`f = min(…)`** | **12.5%** | binding: `risk` (F-13). Notional ≈ **$1,250** |
| `kill_line = f × mdd_p95` | **≈ 3.5%** | F-27 halt line (v1.5, 00 §8) |

- **Weak-strategy case (consistency flag):** p = 0.45, W̄ = L̄ = 2.3% →
  `f* = (0.45 − 0.55)·… < 0` → `half_kelly = 0` → `f = 0`. The gate `sizing` reports
  FAIL with `basis` — F-17 already rejected this upstream; the zero is the visible
  proof, not a silent zero.
- **Kelly noise:** with < 30 OOS trades, `kelly_reliable = False` and the report
  says so (the estimate's standard error is wide); the risk budget and the
  drawdown cap still bound `f` — the proposal degrades gracefully, never silently.
- **Gate `sizing` (soft):** PASS iff `0 < f ≤ 1.0` and `qty > 0`; FAIL only when
  `f = 0` (the consistency case above) or an input is missing (NA with reason).
- **v1.5:** `kill_line` is the F-27 halt line the paper runner watches (00 §8,
  doc 04) — same number, computed here, so the backtest and the live guard agree
  by construction.

### 4.9 `tail` (F-16, soft)

Report `var_95, var_99, cvar_95, cvar_99` (per-bar, §8) + sanity `cvar_99 ≤ cvar_95`.

## 5. Walk-forward — window math (clean, replaces v0.1 §5)

```
span = [start, end];  O = OOS_len; I = IS_len          # from the §4.0 window plan
t = end
windows = []
while (t − O − I) >= start:
    oos = [t − O, t);  is = [t − O − I, t − O)
    windows.append((is, oos));  t = t − O
# windows are OOS-disjoint; every is strictly precedes its oos; no bar is in two windows'
# OOS; a bar may appear in multiple IS windows (anchored-style reuse is the cost of
# rolling IS — disclosed in wfa_result)
```

Per-window: grid opt (≤ 25 combos, v0.3) → best combo → apply to OOS → record.
WFE + floors per §4.2. Every **distinct** combo → `trial_ledger` (dedup key, 00 §4).

## 6. Cost wiring (F-11, F-18)

```python
# app/backtesting/engine.py::run_backtest, before cerebro.run():
profile = resolve_cost_profile(exchange, instrument_class)     # 00 §7
cerebro.broker.setcommission(commission=profile.commission_bps / 10_000)
cerebro.broker.set_slippage_perc(perc=profile.slippage_bps / 10_000,
                                 slip_open=True, slip_limit=True, slip_match=False)
```

Post-run: `slippage_diagnostic` (gap median, labelled `diagnostic_only: true` — 00 §7).
`settings.SLIPPAGE` remains the binance floor default (pre-existing behavior intact).

## 7. Metrics extensions (`app/backtesting/metrics.py` + `metrics_ext.py`)

Added (net-of-costs; stored in `full_results.metrics` — **no schema migration**):
`var_95, var_99, cvar_95, cvar_99, avg_holding_bars, turnover,
max_trade_pnl, max_trade_pnl_share, beta, alpha_ann, ir_ann` (benchmark block, §4.3),
`median_wealth` (from bootstrap when present, flagged as such).

## 8. API (router `app/api/routes/validation.py`)

| Method & path | Purpose |
|---|---|
| `POST /validation/run` | enqueue validation |
| `GET /validation/{id}/status` | poll (stage + free-text note) |
| `GET /validation/{id}` | full report (00 §5 shape) |
| `GET /validation?strategy=&symbol=&limit=` | history |
| `POST /validation/{id}/approve` | `needs_review → approved`, body `{actor, reason}` (both required → 422) |
| `GET /costs/profile?exchange=` | 00 §7 table (informational) |
| `GET /risk/kill` | DE `GET /oms/kill` proxy; 503 passthrough |
| `GET /ledger?symbol=` | trial_ledger stats: N, per-strategy counts, latest 50 rows (transparency) |

Extended: `GET /strategies` → §3.8 meta; `GET /data/coverage` → daily mode (doc 03).

**`POST /validation/run` request:**

```json
{
  "strategy": "donchian_breakout",
  "symbol": "BTCUSDT", "exchange": "binance", "timeframe": "1h",
  "start": "2019-01-01", "end": "2025-12-31",
  "parameters": {"entry_days": 40, "exit_days": 20},
  "kind": "full",
  "montecarlo": {"n_iter": 10000, "seed": 42},
  "timeframes": ["1h", "4h", "1d"]
}
```

WFA window lengths are **derived from the strategy** (§4.0) — no client-supplied windowing.
Response 202 `{"validation_id": "…", "status": "queued"}`. Errors: 404 unknown id;
409 duplicate in-flight (returns existing id); 422 param outside `param_ranges`.

## 9. Kill-switch read (00 §8)

`kill_status(exchange)` → `GET {DE_URL}/oms/kill` (X-API-Key, 2 s timeout); raises
`KillStateUnreadable` on 503/timeout. Used **only** by the v1.5 dispatch path.

## 10. Celery (`app/validation/tasks.py`)

```python
@shared_task(bind=True, name="validation.run", queue="validation",
             soft_time_limit=14400, time_limit=15000)   # ceiling; set per run from preflight
def run_validation_task(self, validation_id: str): ...
```

Queue `validation` (separate from backtest queue; worker `-Q backtest,validation`).
Stage results are written as they complete (crash-safe partials); `code_sha` =
`git rev-parse HEAD` at task start; structured JSON logs (existing loguru) with
`event, validation_id, stage, ms, status`.

Stage order is the §4 pipeline; 12.11 asserts that DSR runs only after this run's
ledger rows are written. A stage's FAIL does not short-circuit later stages; only
stage 0 aborts.

## 11. Observability

`/metrics` (Prometheus text, added to `app/api/routes/health.py`):
`validation_runs_total{verdict=…}`, `validation_stage_seconds{stage=…}` (histogram),
`gate_failures_total{gate=…}`, `trial_ledger_rows_total{symbol=…}`. Loki pickup via
the existing Alloy `demo-logs` pattern.

## 12. Test plan (`tests/validation/`)

| # | Test | Asserts |
|---|---|---|
| 12.1 | Golden signals per strategy (200-bar synthetic series with known patterns) | exact signal bar indices; **no future-bar access** (on_bar never reads bar > t; adapter invariant) |
| 12.2 | DSR known-answer test | matches DSR hand-computed from the paper's formula (daily Sharpes, T in days, N=100); N=1 → S0 = 0; daily-scale trial Sharpes give a daily-scale S0 |
| 12.3 | WFA window construction (each §4.0 plan) | OOS windows disjoint; IS strictly precedes OOS; no bar in two OOS windows; min-2-windows preflight |
| 12.4 | WFA leak | mutating an OOS bar changes OOS metrics; mutating an IS-only bar does not |
| 12.5 | Shuffle MDD | p95 MDD ≥ single-run MDD; mean MDD within 5% of analytic for a fixed vector; `n_iter < 10k` raises |
| 12.6 | Block bootstrap | for a PnL vector with negative mean, `pnl_p05 < 0` (the gate CAN fail — the v0.1 tautology regression test); `prob_profit < 1` when means near zero |
| 12.7 | Benchmark | a pure B&H strategy → alpha_ann ≈ 0 (± cost band), beta ≈ 1; a flat strategy → gate NA |
| 12.8 | Sizing chain (v0.3) | §4.8 worked example reproduces exactly (**f = 12.5%, binding = `risk`, notional ≈ $1,250, kill_line ≈ 3.5%**); unit test: all four min() terms dimensionless notional/equity; exact-Kelly identity: `½·(pW̄−qL̄)/(W̄L̄)` reduces to textbook `½·(pb−q)/b` when L̄ = 1; negative-expectancy fixture → `f = 0` + FAIL consistency flag; `kelly_reliable` flips at 30 trades |
| 12.9 | Gate boundaries | each frozen threshold at its PASS/FAIL edge; `na_reason` mandatory on NA |
| 12.10 | Verdict matrix | all hard/soft × PASS/FAIL/NA combinations |
| 12.11 | Ledger (v0.3) | append-only (no UPDATE/DELETE paths exist); **dedup: re-running identical (strategy, tf, params) adds no row** and leaves DSR's N unchanged (ON CONFLICT DO NOTHING); every `POST /backtest/run` writes `context='manual'` rows; DSR N reflects cross-strategy rows for the symbol; **stage order**: DSR computed only after all of the run's ledger rows (base + WFA) are written |
| 12.12 | API | 409 duplicate, 422 out-of-range param, approve 422-without-reason, ledger endpoint shape |
| 12.13 | MC gate | `pnl_p05 > 0` is the sole MC gate (a fixture with passing pnl_p05 and huge MDD must PASS); input is daily PnL; median holding 40 days on a 1000-day series → `block_len = 40` |
| 12.14 | WFA v0.4 | each OOS segment uses only its preceding IS params; **leak test: changing data in OOS segment i leaves params for windows ≤ i unchanged**; WFE = annualized profit ratio; no window truncation; grid > 25 rejected |
| 12.15 | Benchmark | alpha_ann > 0 with t_alpha < 2.0 → `benchmark` PASS, `benchmark_significance` FAIL → needs_review; alpha_ann ≤ 0 → rejected; t_alpha identity on a fixed series; flat strategy → NA with full B&H statistics |
| 12.16 | F-04 / F-06 / F-08 | Pardo p.293 example reproduces (57 of 400 = 14.3% → FAIL); absent regime → FAIL; one positive timeframe of three → hard FAIL; 200-day split on 1h = 4800 bars |

## 13. Phases & acceptance (order = review point: statistics first)

| Phase | Deliverable | Acceptance |
|---|---|---|
| **A — statistical core** | profiles (00 §11), §4.0 DoF, §4.1 DSR + ledger, §4.4 MC (both), §4.3 benchmark, §4.6–4.7 gates (regime/single-trade/costs/biases), §4.8 sizing, `validation_runs`, `trial_ledger` | tests 12.2–12.8, 12.10–12.11 green; **negative control:** the full battery on ≥ 100 random-walk series approves ≤ 5%; one `full` validation on existing `rsi`/BTCUSDT/1h stores a complete 00 §5 report incl. DSR + benchmark + bootstrap |
| **B — strategies** | §3.1–3.5 + registry + goldens | test 12.1 green; each strategy ≥ 1 base run on 1h + 4h |
| **C — WFA + timescale** | §5 WFA windows, §4.5, ledger integration | tests 12.3–12.4 green; WFE + per-window table stored |
| **D — API hardening** | §8 endpoints, §11 metrics, 409/422 semantics | tests 12.9, 12.12 green |
| **E — v1.5 bridge** | shared SignalStrategy parity, kill check, F-19 fill loop, F-27 halt line | doc 04 acceptance |

(Phase C moved after B: the gate battery must exist before WFA results are interpreted;
the order still puts **all statistics before any UI work** — WebServer panels come in a
separate UI phase after user re-approval of v0.3, per your instruction.)

## 14. Risks

| Risk | Mitigation |
|---|---|
| DSR N grows as we iterate → later strategies face a tighter gate | correct behavior (that's the point); ledger is per-symbol so cross-asset work doesn't pollute |
| Daily systems yield < 30 OOS trades | `trade_sample` soft gate → needs_review (Pardo: below 30, extra caution) |
| Significance gates may approve little | DSR and bootstrap are hard; the benchmark t-test is soft (with ~6 OOS years `t_alpha ≥ 2` needs IR ≈ 0.8) |
| Insignificant alpha reaches human review | `needs_review → approved` needs actor and reason (F-26); a beta-only strategy with `alpha_ann ≤ 0` is still rejected |
| Bootstrap block length sensitivity | block = median holding period **in days** (v0.4); p05/p50/p95 reported so sensitivity is visible |
| backtrader speed on 1h × multi-year | preflight estimate; separate queue; 4 h ceiling, then preflight FAIL; no silent or automatic shrinkage |
| Kestner/oscillator null results | expected; stored as `rejected` rows with full reports — the report is the deliverable |
| Data edge 2026-12-01 | default run end ≤ 2025-12-31; preflight surfaces coverage gaps |

## 15. Validation profiles (00 §11)

Gate functions take a `Profile` argument; no threshold is a module constant. Where this
document states a number, it is the `baseline` value. Tests: baseline equals 00 §6; an
exploratory run can never store `approved`; an official profile that loosens a
FIRM_RULES limit is rejected (422); earlier runs keep their `run_class` after promotion.
