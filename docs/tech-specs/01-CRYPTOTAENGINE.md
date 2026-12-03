# 01 — CryptoTAEngine (core spec)

**v0.2** — revised 2026-12-03 after review (see 00 §9 for the change list).
Scope: strategies, validation module, cost wiring, API, Celery, tests.

---

## 1. Goals / non-goals

**v1 goals**
1. New strategies in the existing registry: Donchian, MA-cross, TSMOM (trend),
   Kestner volume-reversal (counter-trend, F-22), oscillator-regime (null-result
   candidate). **Long-only v1.** Parameters expressed in **days** so the same
   economic strategy runs comparably across timeframes (F-06).
2. A **validation module** that turns any backtest into a FIRM_RULES verdict,
   centered on **multiple-testing-corrected inference** (Deflated Sharpe Ratio +
   PBO over a global trial ledger), walk-forward (F-05), a **benchmark gate vs
   buy-and-hold at matched exposure**, Monte-Carlo (shuffle MDD + block-bootstrap
   edge/wealth), regime (F-08), single-trade dependence (F-09 #4), costs (F-11/F-17),
   and risk-based sizing (F-12/F-13). Persisted to `validation_runs` + `trial_ledger`.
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
app/validation/multiple_testing.py          # deflated_sharpe(), pbo_cscv(), ledger I/O
app/validation/gates.py                     # one function per gate + run_all_gates() + derive_verdict()
app/validation/wfa.py                       # walk_forward() — F-05 window presets
app/validation/montecarlo.py                # shuffle_mdd(), block_bootstrap()
app/validation/timescale.py                 # run_timescale()
app/validation/regime.py                    # split_by_regime(), index/daily feeds
app/validation/sizing.py                    # propose_sizing() — risk-per-trade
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

- **Rationale (F-01):** trend persistence; Turtle-style breakout. Kestner Ch.3 trend
  template; Tomasini & Jaekle Ch.3.
- **Entry:** `close[t] > max(high[t−E : t])`, E = entry window (current bar excluded).
- **Exit:** `close[t] < min(low[t−X : t])`. Fixed exit (F-03, F-15 level-1: the exit
  distance is fixed at design).
- **Params (days):** `entry_days` default **40** (range 20–60 step 10); `exit_days`
  default **20** (range 10–30 step 5). DoF = 2 (F-04: reported; the multiple-testing
  gate that actually bites is DSR, §4.1).
- **Timeframes:** 1h, 4h, 1d. **Venues:** binance (primary).

### 3.2 `ma_cross` (S1 — control)

- SMA fast/slow cross, long on golden cross, flat on death cross.
- `fast_days` 10 (5–20 step 5), `slow_days` 40 (20–60 step 10), enforced `fast < slow`.
- DoF = 2.

### 3.3 `tsmom` (S1 — slow momentum)

- Long while `close[t] > close[t−lookback]`, flat otherwise (long-only; no short leg v1).
- `lookback_days` ∈ {63, 126, 252}, default 126 — discrete choices keep DoF = 1.

### 3.4 `kestner_volume_reversal` (S2 counter-trend — F-22 module)

- **Rationale (F-01):** overreaction fade — a multi-day move on **sub-average volume**
  lacks participation and reverts. Kestner Ch.8 (reported Sharpe ≈ 1.15, K 0.49,
  9/12 yrs positive — priors, F-28).
- **Entry (fade of down-moves, long-only v1):**
  1. `move_t = close[t]/close[t−W] − 1`, W = **5 days** (fixed, from the book).
  2. `z_t = (move_t − mean(move, 252)) / std(move, 252)` — **volatility-normalized
     trigger (v0.2 fix)**: the v0.1 fixed 15% threshold was a 5-*hour* 15% move on 1h
     bars, i.e. a threshold that almost never fires and is non-comparable across
     timeframes. The z-score keeps the trigger rate stable across bar lengths and
     vol regimes.
  3. `rel_vol_t = volume[t] / mean(volume[t−20d : t])`.
  4. **Buy** when `z_t < −z_thresh` AND `rel_vol_t < relvol_max`.
- **Exit:** fixed W = 5 days after entry (the book's fixed exit; no stops — F-15:
  the exit is the risk definition).
- **Params:** `z_thresh` default **2.0** (range 1.5–2.5 step 0.25); `relvol_max`
  default **0.75** (range 0.5–0.9 step 0.05). DoF = 2.
- **Timeframes:** 1h, 4h, 1d. **Venues:** binance.

### 3.5 `oscillator_regime` (S3 — null-result candidate)

- Kestner's oscillator results were **negative** (MEOS ≈ −$21M; use the opposite of
  adjusted stochastics). We run this **to test whether the negative result reproduces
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
| S5 seasonality | absent from spec | **excluded v1**: no reliable crypto seasonality evidence in corpus; NSE daily sample too short for a 5y seasonality screen. Revisit criteria (v2): ≥ 5y NSE daily + documented calendar effects (Natenberg/Meissner) + a pre-registered hypothesis |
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
0 preflight        coverage ≥ 95% (existing module)
1 base run         backtrader run, primary TF, default params, costs on (f_base = 1.0)
                   → ledger row (context='base_run')
2 wfa              walk_forward() → per-window IS/OOS + WFE             (hard)
                   → ledger rows (context='wfa_is'), one per evaluated combo
3 multiple_testing DSR + PBO — computed AFTER the ledger is complete for this run,
                   so N includes base + all WFA trials                  (hard)
4 benchmark        vs buy-and-hold at matched exposure                 (hard)
5 montecarlo       shuffle MDD + block bootstrap                       (hard)
6 timescale        3 TFs, same day-params                              (soft)
7 regime           bull/bear split (F-08)                              (hard)
8 single_trade     max-trade dependence (F-09 #4)                      (hard)
9 costs            cost accounting + net PF (F-11/F-17)                (hard)
10 biases          look-ahead screen + survivorship + snooping count   (hard)
11 sizing          risk-per-trade proposal (F-12/F-13)                 (soft)
12 verdict         derive_verdict(gates)
```

(Order matters at stage 3: DSR's N is the multiple-testing domain — counting it before
the WFA trials are logged would understate the snooping. That ordering is enforced in
code and tested in 12.11.)

A stage's FAIL does **not** short-circuit later stages (full report = the audit trail);
only stage 0 failure aborts (nothing to run).

### 4.1 `multiple_testing` (F-04, F-09, F-10 — **replaces the vacuous DoF gate**)

The v0.1 gate (`n_params/n_bars < 0.10`) passed by construction for every strategy and
is **retired as a gate** (retained as an informational number in the gate detail, per
F-04). The real overfitting control is the count of things tried:

```python
def deflated_sharpe(candidate_sharpe: float, T: int, skew: float, kurt: float,
                    N: int) -> float:
    # AFML Ch.12 (Bali et al. 2016):
    LAMBDA = 0.7978845608
    S0 = ((1 - LAMBDA) * norm.ppf(1 - 1/N) + LAMBDA * norm.ppf(1 - 1/(N*math.e)))
    var = 1 - skew*candidate_sharpe + (kurt - 1)/4 * candidate_sharpe**2   # kurt = non-excess
    return norm.cdf((candidate_sharpe - S0) * math.sqrt(T - 1) / math.sqrt(var))
```

- `N` = `trial_ledger` row count for the symbol (all strategies, all TFs) **after**
  inserting this run's trials (00 §4 write rules). First-ever run on a symbol has
  small N — that is correct; the gate tightens as we try more things. **N = 1 → S0 = 0**
  (no multiple-testing correction; the asymptotic formula above is for N ≥ 2).
- `T` = number of period returns of the candidate; `skew`/`kurt` of the same series.
- PASS: `DSR ≥ 0.95` (00 §6, frozen).

```python
def pbo_cscv(variant_sharpes: dict[str, np.ndarray], K: int = 4) -> float | None:
    # AFML Ch.10, CSCV:
    # variants = trial_ledger rows for the symbol (candidate included), each with its
    # full-period return series (recomputed vectorized, no backtrader needed)
    # partitions: K contiguous blocks; for partition p: IS = block p, OOS = the rest
    #   d_p = discordant_pairs(p) / C(V, 2)   (IS rank > OOS rank)
    # PBO = mean over p of 1[d_p > 0.5]
    # returns None (→ gate NA with reason) if V < 2
```

- PASS: `PBO ≤ 0.25` (soft gate — informational while the ledger is thin; NA if < 2
  variants).
- **Snooping is now controlled, not merely logged** (F-10): the DSR gate *consumes*
  the count; the ledger is append-only.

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
    preset: str          # 'intraday_1y_3m' | 'daily_2y_6m'  (F-05 presets)
    windows: list[WfaWindow]
    wfe: float
    oos_trades_total: int
    variants_tested: int
    optimization_metric: str   # always net 'sharpe_ratio'

def walk_forward(strategy: str, symbol: str, exchange: str, timeframe: str,
                 start: str, end: str) -> WfaResult
```

**Window presets (v0.2 fix — F-05 specifies them; the v0.1 generic 75/25 split and
its garbled description are retired):**

| Timeframe class | IS | OOS | Notes |
|---|---|---|---|
| intraday (1h, 4h) | **1 year** | **3 months** | F-05 intraday preset; windows march forward, OOS windows are consecutive and non-overlapping, each IS strictly precedes its OOS |
| daily (1d) | **2 years** | **6 months** | F-05 allows anchored for stable-personality markets; we use rolling 2y/6m for a uniform rule |

- **Window construction (clean, replaces v0.1 §5):** let `O = OOS length`,
  `I = IS length`. Starting at `t0 = end − O`: window 1 OOS = `[t0 − O, t0)`,
  IS = `[t0 − O − I, t0 − O)`. Window *i+1* OOS = `[t_{i+1} − O, t_{i+1})` with
  `t_{i+1} = t0 − O` (slide by one OOS). Windows stop when the IS start would cross
  `start`. Minimum 2 windows; if the span supports fewer, the run fails preflight
  (insufficient sample for WFA — reported, not silently skipped).
- **Leak rule (hard):** no bar used for fitting may appear in any OOS window; IS_i
  strictly precedes OOS_i in time; OOS windows are mutually disjoint. Self-tested in
  12.3.
- **Per-window optimization:** grid = registry `param_ranges` (day values), ≤ 40
  combos (distance sampling: extremes + midpoints), objective = **net** Sharpe on IS
  (costs in, F-03). Every evaluated combo → `trial_ledger` (`context='wfa_is'`).
- **WFE:** `wfe = median(OOS_sharpe) / median(IS_sharpe)`.
  Guards: if any IS_sharpe ≤ 0 → use the OOS/IS **return** ratio for that window
  (documented in `detail`); if both ≤ 0 → FAIL.
- **Gate `wfa`:** PASS iff `wfe ≥ 0.50` AND `median(OOS PF) > 1.0` AND
  `oos_trades_total ≥ floor(tf)` (00 §6: 1h ≥ 40, 4h ≥ 20, 1d ≥ 10, 1m ≥ 100) AND
  `oos_trades_total ≥ 0.5 × expected` (expected = Σ OOS_bars / avg_holding_bars).

### 4.3 `benchmark` (v0.2 addition — the beta problem)

A long-only BTC strategy from 2017–2025 clears "PF > 1" on beta alone. The regime
gate helps; the benchmark gate is what bites.

```python
@dataclass
class BenchResult:
    bh_return_ann: float; bh_maxdd: float; bh_sharpe: float
    beta: float                     # cov(s,b)/var(b) over the run's period returns
    alpha_ann: float                # (r_s − beta·r_b) annualized
    ir_ann: float                   # mean(r_excess)/std(r_excess) × √periods_per_year
    sample_disclosure: dict         # bars, years, regime_cycles, oos_trades
    na_reason: str | None           # e.g. "beta <= 0: strategy not a long-beta proxy"

def benchmark_vs_buyhold(strategy_returns: np.ndarray, bars: pd.DataFrame,
                         costs: CostProfile) -> BenchResult
```

- B&H: enter at first bar open, exit at last bar close, **taker costs charged**
  (2 fills), same initial capital.
- PASS (frozen, 00 §6): `alpha_ann > 0` AND `ir_ann > 0.2`.
- If `beta ≤ 0` (strategy is not a long-beta proxy, e.g. mostly flat): gate **NA**
  with `na_reason` (report only) — the point of the gate is to strip beta from
  long-bias strategies, not to punish flat ones.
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
    # p95 is the F-07 planning number; kill_mdd_limit (F-27) is derived from it (§4.7)
```

**(b) Block bootstrap → wealth + edge (F-14, F-09 #3 — the real wealth distribution):**

```python
def block_bootstrap(trade_pnls: np.ndarray, block_len: int, n_iter: int = 10_000,
                    seed: int = 42, initial_capital: float = 10_000.0) -> dict:
    # block_len = median holding period in trades (fallback 5)
    # per iter: resample blocks WITH REPLACEMENT until len == n_trades
    #   → total_pnl (varies across iters) → final_wealth
    # returns {pnl_p05, pnl_p50, pnl_p95, wealth_p05, wealth_p50, wealth_p95,
    #          prob_profit, n_iter, seed, block_len}
```

- `prob_profit` (F-14: median + probability of profit) is now **meaningful** — under
  bootstrap the totals vary, so it is a real statistic, not a tautology.
- **Gate `montecarlo` (hard):** PASS iff `pnl_p05 > 0` (the edge survives 95% of
  resamples) AND `f_proposed × mdd_p95 ≤ 25%` (F-07 planning number at the proposed
  size; `f_proposed` from §4.7, computed before the gate).
- Vectorized, chunked (2k × 500 trades), peak < 100 MB; floor `n_iter ≥ 10_000`
  enforced in code (raises below).

### 4.5 `timescale` (F-06, soft)

Same **day**-parameters on 1h/4h/1d (comparable by construction, §3 convention).
PASS iff all three have the same sign of net Sharpe AND `max(MDD)/min(MDD) ≤ 2.0`
AND each TF clears its own trade floor (00 §6). Detail: per-TF sharpe/MDD/trades +
the derived bar windows (e.g. "40d = 960 bars @1h = 240 bars @4h = 40 bars @1d").

### 4.6 `regime` (F-08, hard) + `single_trade` (F-09 #4, hard)

```python
def gate_regime(*, bull_trades: int, bear_trades: int, bull_pf: float,
                bear_pf: float, tf: str) -> GateRecord
# split: 200-bar SMA (crypto) / NIFTY 50 daily close (NSE) — regime LABELS only
# PASS: trades >= 5 each (1d: >= 3), max(bull_pf, bear_pf) > 1.0, min >= 0.3
# detail: per-regime trades, PF, P&L contribution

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
# PASS: golden tests green (no future-bar access — §14),
#       survivorship disclosure present in the report (F-10: our universe is
#       survivors; we disclose rather than pretend), ledger_rows > 0 (snooping count exists)
```

### 4.8 `sizing` (v0.2 rework — F-12/F-13 done correctly)

The v0.1 scheme (notional = 1% of equity; Kelly overridden by a 1% *notional* cap)
misread F-13. **F-13: "no single trade risks more than 1% of current equity"** —
1% is **risk**, not notional. F-12: "position size = min(half-Kelly fraction,
fixed-fractional cap)". Both are ceilings on the same quantity.

```python
@dataclass
class SizingProposal:
    loss_pct_median: float     # L: median(|loss%|) over OOS losing trades (robust)
    risk_budget: float         # 0.01 (F-13)
    f_risk: float              # risk_budget / L, capped at 1.0  (position that risks ~1%)
    kelly: float; half_kelly: float   # kelly = (p(b+1) − 1)/b from OOS win-rate p,
                                      # payoff b = avg_win/avg_loss; floored at 0
    f: float                   # min(f_risk, half_kelly, 1.0)
    binding_constraint: str    # 'risk' | 'kelly' | 'both' | 'leverage_cap'
    oos_trades: int
    kelly_reliable: bool       # False if oos_trades < 30 → half_kelly dropped (flagged)
    notional: float; currency: str; price: float; qty: float; lot: str
    kill_mdd_limit: float      # f × mdd_p95_shuffle (at f=1) → F-27 halt line
    basis: str                 # "OOS n=54, p=0.52, b=1.4, L=2.3%"

def propose_sizing(*, oos_trades: list[TradeRecord], initial_capital: float,
                   price: float, venue: str, mdd_p95: float) -> SizingProposal
```

- **Worked example** ($10k, L = 2.3%, p = 0.52, b = 1.4): `f_risk = 1%/2.3% ≈ 43%`;
  `kelly = (p(b+1) − 1)/b = (1.248 − 1)/1.4 ≈ 17.7%`, `half_kelly ≈ 8.9%` →
  `f = min(43%, 8.9%, 100%) = 8.9%` → notional ≈ $890, expected loss per trade
  ≈ L × notional ≈ $20 ≈ 0.2% of equity (under the 1% budget). If the strategy were
  weak (p = 0.45, b = 1.0 → kelly ≤ 0), `f = min(43%, 0, 100%)` would collapse — but
  F-17 rejects negative-expectancy strategies upstream, so the binding case in practice
  is: **1% risk budget is the ceiling when Kelly is optimistic; Kelly is the ceiling
  when the strategy is weak.** Both visible, both frozen.
- **Kelly noise (review point 5):** from ~50 OOS trades the Kelly estimate is wide;
  hence `kelly_reliable = False` below 30 OOS trades and the proposal degrades to
  `f = min(f_risk, 1.0)` with the flag — risk-budget sizing carries it.
- **Gate `sizing` (soft):** PASS by construction when `f ≤ 1.0` and `qty > 0`; FAIL
  only when `kelly ≤ 0` (negative expectancy — then F-17 already rejected it upstream;
  the FAIL is a consistency flag).
- `kill_mdd_limit` is stored and becomes the **F-27 halt line** in v1.5 (00 §8, doc 04).

### 4.9 `tail` (F-16, soft)

Report `var_95, var_99, cvar_95, cvar_99` (per-bar, §8) + sanity `cvar_99 ≤ cvar_95`.

## 5. Walk-forward — window math (clean, replaces v0.1 §5)

```
span = [start, end];  O = OOS_len; I = IS_len          # from the F-05 preset for tf
t = end
windows = []
while (t − O − I) >= start:
    oos = [t − O, t);  is = [t − O − I, t − O)
    windows.append((is, oos));  t = t − O
# windows are OOS-disjoint; every is strictly precedes its oos; no bar is in two windows'
# OOS; a bar may appear in multiple IS windows (anchored-style reuse is the cost of
# rolling IS — disclosed in wfa_result)
```

Per-window: grid opt (≤ 40 combos) → best combo → apply to OOS → record. WFE + floors
per §4.2. Every combo → `trial_ledger`.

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

WFA presets are **derived from timeframe** (F-05) — no client-supplied windowing.
Response 202 `{"validation_id": "…", "status": "queued"}`. Errors: 404 unknown id;
409 duplicate in-flight (returns existing id); 422 param outside `param_ranges`.

## 9. Kill-switch read (00 §8)

`kill_status(exchange)` → `GET {DE_URL}/oms/kill` (X-API-Key, 2 s timeout); raises
`KillStateUnreadable` on 503/timeout. Used **only** by the v1.5 dispatch path.

## 10. Celery (`app/validation/tasks.py`)

```python
@shared_task(bind=True, name="validation.run", queue="validation",
             soft_time_limit=1800, time_limit=2000)
def run_validation_task(self, validation_id: str): ...
```

Queue `validation` (separate from backtest queue; worker `-Q backtest,validation`).
Stage results are written as they complete (crash-safe partials); `code_sha` =
`git rev-parse HEAD` at task start; structured JSON logs (existing loguru) with
`event, validation_id, stage, ms, status`.

## 11. Observability

`/metrics` (Prometheus text, added to `app/api/routes/health.py`):
`validation_runs_total{verdict=…}`, `validation_stage_seconds{stage=…}` (histogram),
`gate_failures_total{gate=…}`, `trial_ledger_rows_total{symbol=…}`. Loki pickup via
the existing Alloy `demo-logs` pattern.

## 12. Test plan (`tests/validation/`)

| # | Test | Asserts |
|---|---|---|
| 12.1 | Golden signals per strategy (200-bar synthetic series with known patterns) | exact signal bar indices; **no future-bar access** (on_bar never reads bar > t; adapter invariant) |
| 12.2 | DSR known-answer test | matches hand-computed DSR for an (Ŝ, T, skew, kurt, N=100) fixture; N=1 → S0 = 0 → DSR = Φ(Ŝ·√(T−1)/√var) boundary; N=2 → S0 = E[max of 2 normals] sanity |
| 12.3 | WFA window construction (both presets) | OOS windows disjoint; IS strictly precedes OOS; no bar in two OOS windows; min-2-windows preflight |
| 12.4 | WFA leak | mutating an OOS bar changes OOS metrics; mutating an IS-only bar does not |
| 12.5 | Shuffle MDD | p95 MDD ≥ single-run MDD; mean MDD within 5% of analytic for a fixed vector; `n_iter < 10k` raises |
| 12.6 | Block bootstrap | for a PnL vector with negative mean, `pnl_p05 < 0` (the gate CAN fail — the v0.1 tautology regression test); `prob_profit < 1` when means near zero |
| 12.7 | Benchmark | a pure B&H strategy → alpha_ann ≈ 0 (± cost band), beta ≈ 1; a flat strategy → gate NA |
| 12.8 | Sizing chain | worked example of §4.8 reproduces (f ≈ 8.9% for the fixture); `kelly_reliable` flips at 30 trades; `kill_mdd_limit = f × mdd_p95` |
| 12.9 | Gate boundaries | each frozen threshold at its PASS/FAIL edge; `na_reason` mandatory on NA |
| 12.10 | Verdict matrix | all hard/soft × PASS/FAIL/NA combinations |
| 12.11 | Ledger | append-only (no UPDATE/DELETE paths exist); DSR N reflects cross-strategy rows for the symbol; **stage order**: DSR computed only after all of the run's ledger rows (base + WFA) are written |
| 12.12 | API | 409 duplicate, 422 out-of-range param, approve 422-without-reason, ledger endpoint shape |

## 13. Phases & acceptance (order = review point: statistics first)

| Phase | Deliverable | Acceptance |
|---|---|---|
| **A — statistical core** | §4.1 DSR/PBO + ledger, §4.4 MC (both), §4.3 benchmark, §4.6–4.7 gates (regime/single-trade/costs/biases), §4.8 sizing, `validation_runs`, `trial_ledger` | tests 12.2–12.8, 12.10–12.11 green; one `full` validation on existing `rsi`/BTCUSDT/1h stores a complete 00 §5 report incl. DSR + benchmark + bootstrap |
| **B — strategies** | §3.1–3.5 + registry + goldens | test 12.1 green; each strategy ≥ 1 base run on 1h + 4h |
| **C — WFA + timescale** | §5 WFA presets, §4.5, ledger integration | tests 12.3–12.4 green; WFE + per-window table stored |
| **D — API hardening** | §8 endpoints, §11 metrics, 409/422 semantics | tests 12.9, 12.12 green |
| **E — v1.5 bridge** | shared SignalStrategy parity, kill check, F-19 fill loop, F-27 halt line | doc 04 acceptance |

(Phase C moved after B: the gate battery must exist before WFA results are interpreted;
the order still puts **all statistics before any UI work** — WebServer panels come in a
separate UI phase after user re-approval of v0.2, per your instruction.)

## 14. Risks

| Risk | Mitigation |
|---|---|
| DSR N grows as we iterate → later strategies face a tighter gate | correct behavior (that's the point); ledger is per-symbol so cross-asset work doesn't pollute |
| Daily systems fail the 10-trade OOS floor | honest outcome (F-09 #2); remedy = earlier start (BTCUSDT data to 2017) or accept rejection |
| Benchmark IR floor 0.2 rejects good-but-beta strategies | pre-registered; changing it is a §9 event, not a tweak |
| Bootstrap block length sensitivity | block = median holding period; p05/p50/p95 reported so sensitivity is visible |
| backtrader speed on 1h × multi-year | WFA runs on 1h/4h/1d (never 1m); vectorized fast path for statistics; grid pre-screen to vectorbt is a documented escape hatch, not the default |
| Kestner/oscillator null results | expected; stored as `rejected` rows with full reports — the report is the deliverable |
| Data edge 2026-12-01 | default run end ≤ 2025-12-31; preflight surfaces coverage gaps |
