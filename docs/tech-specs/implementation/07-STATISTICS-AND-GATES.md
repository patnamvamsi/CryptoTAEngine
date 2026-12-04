# 07 — Statistics, gates, sizing, verdict

**Goal:** pure functions from a gate series to a report. No I/O except where stated.
Every gate takes a `Profile` and returns a `GateRecord`.

## 1. Gate list

Hard: `dof, multiple_testing, wfa, benchmark, montecarlo, timescale, regime,
single_trade, costs, biases`.
Soft: `benchmark_significance, timescale_consistency, trade_sample, pbo, tail, sizing`.

```
if any hard FAIL:                      rejected
elif any soft FAIL or any hard NA:     needs_review
else:                                  approved
exploratory run_class: stored verdict "approved" is replaced by "needs_review",
    verdict_reason "exploratory profile"
```

## 2. Basic statistics — `stats.py`

```python
def daily_sharpe(r) -> float          # mean/std(ddof=1); 0 if len<2 or std==0
def annualised_sharpe(r, ppy)         # daily_sharpe*sqrt(ppy)
def max_drawdown_from_returns(r)      # positive fraction; equity starts at 1.0
def profit_factor(trade_rets)         # sum(pos)/sum(|neg|); no losses & gains -> inf; no trades -> 0
def var_cvar(r, level)                # var = percentile(r,(1-level)*100); cvar = mean(r<=var)
def deflated_sharpe(sr_hat, T, skew, kurt, trial_srs) -> (S0, dsr)
```

```
N = len(trial_srs)                      # includes the candidate's own parameter trials
if N == 1: S0 = 0
else: g = 0.5772
      S0 = sqrt(var(trial_srs, ddof=0)) * ((1-g)*ppf(1-1/N) + g*ppf(1-1/(N*e)))
var_sr = 1 - skew*sr_hat + (kurt-1)/4*sr_hat**2          # kurt non-excess
if T < 30 or var_sr <= 0: raise InsufficientSample
dsr = cdf((sr_hat - S0)*sqrt(T-1)/sqrt(var_sr))
```
All Sharpes here are **daily, not annualised**.

## 3. Benchmark — `benchmark.py`

```python
def buy_and_hold(daily_bars, span, cost) -> pd.Series   # daily returns; entry at first
    # day's open, fills and commission on first and last day
def benchmark_vs_buyhold(strat_daily, bench_daily, trades, ppy) -> BenchResult
```
Align on dates (inner join; the join must cover ≥ 99% of strategy days else error).

```
beta      = cov(s,b,ddof=1)/var(b,ddof=1)
x         = s - beta*b
alpha_ann = mean(x)*ppy
t_alpha   = mean(x)/std(x,ddof=1)*sqrt(T)
ir_ann    = mean(x)/std(x,ddof=1)*sqrt(ppy)
```
`beta ≤ 0` or `std(x)=0` → both benchmark gates NA with reason; B&H statistics are
still filled in. Also report `corr_to_breakout`: correlation with the daily returns of
default `donchian_breakout` over the same span.

## 4. Monte Carlo — `montecarlo.py`

```python
def shuffle_mdd(trade_rets, n_iter, seed) -> dict
# per iteration: permutation p; equity = cumprod(1+p) from 1.0; mdd
# returns mdd_p50, mdd_p90, mdd_p95, mdd_p99, observed_mdd, n_iter, seed
def block_len(holding_days: list[float], n: int) -> int
# clamp(round(median(holding_days)), 5, max(5, floor(0.10*n)))
def block_bootstrap(daily_rets, block, n_iter, seed, initial=10_000.0) -> dict
# per iteration: draw ceil(n/block) starts uniformly from [0, n-block]; concatenate
# blocks; truncate to n; wealth = initial*prod(1+r); pnl = wealth - initial
# returns pnl_p05/p50/p95, wealth_p05/p50/p95, prob_profit, block_len, n_iter, seed
```
Use `numpy.random.default_rng(seed)`; process in chunks of 1000; peak memory < 200 MB.
`holding_days = bars_held / bpd`. `n < 30` days or no trades → NA.

## 5. Gates — `gates.py`

Inputs come from a `GateContext` dataclass assembled by 08 (gate series `daily`,
`trades`, `bench`, `mc`, `wfa`, `timescale`, `regime`, `ledger` stats, meta, profile).

### 5.1 `dof` (F-04; Pardo Ch.13)
`ratio = max over windows(dof_used / IS_days)` (basis `ohlc` divides by `4*IS_days`).
PASS iff `ratio < max_ratio`. actual = ratio.

### 5.2 `multiple_testing` (F-09/F-10)
Inputs: `sr_hat, T, skew, kurt(fisher=False)` of gate-series daily returns;
`trial_srs` from 08 §4; `N`. PASS iff `dsr ≥ dsr.min`. `InsufficientSample` → NA.
detail must contain `N, var_trial, S0, sr_hat, T`.

### 5.3 `wfa` (F-05, F-09, F-17)
```
wfe     = (Σ oos_net_return_w / Σ oos_years_w) / (Σ is_net_return_w / Σ is_years_w)
          net_return = final/initial - 1 of the window run; is_* uses the chosen params
oos_n   = number of trades in the gate series
expected= Σ_w ( is_trades_w / is_days_w * oos_days_w )                      # DEC-03
```
PASS iff all: pooled IS profit > 0 and `wfe ≥ wfe_min`; gate-series
`profit_factor > oos_pf_min`; `oos_n ≥ trade_floor[tf]`;
`oos_n ≥ expected_trade_fraction * expected`. detail lists each sub-result.
actual = wfe.

### 5.4 `benchmark` (hard) / `benchmark_significance` (soft)
PASS iff `alpha_ann > alpha_min`. / PASS iff `t_alpha ≥ t_min`. detail includes `ir_ann`.

### 5.5 `montecarlo` (F-07, F-09)
PASS iff `pnl_p05 > pnl_p05_min * initial`. Nothing about drawdown. `n_iter` below the
profile value → `ValueError`.

### 5.6 `timescale` (hard) / `timescale_consistency` (soft) (F-06)
Per frame (08 §3): Sharpe, MDD, trades. PASS iff `count(sharpe>0) ≥ min_positive`. /
PASS iff all frames positive, `max(mdd)/min(mdd) ≤ mdd_ratio_max` (min 0 → FAIL) and
each frame meets its trade floor. A frame that cannot run → NA for both, reason given.

### 5.7 `regime` (F-08)
`regime.py`:
```python
def regime_labels(daily_close) -> pd.Series   # +1 bull if close > sma(close,200) else -1; NaN warm-up
def split_by_regime(daily_close, span, trades) -> RegimeStats
```
A trade takes the label of the last **completed** day before its entry date. Day
counts are over the span. `regime_cycles` = number of label changes in the span.
Input series: the asset's own daily closes (crypto); NIFTY 50 for NSE (labels only).
FAIL if `require_both` and (bull_days == 0 or bear_days == 0), or either side's trades
< minimum, or `max(pf) ≤ pf_best_min`, or `min(pf) < pf_worst_min`.
Labels unavailable for part of the span → NA.

### 5.8 `single_trade` (F-09 #4)
`share = max(ret)/Σret`. PASS iff `Σret > 0 and share < max_share`.

### 5.9 `costs` (F-11, F-17)
`cost_share = Σ cost_ret / Σ gross_ret[gross_ret>0]`. PASS iff costs charged
(commission+slippage > 0 in the profile, unless the venue's commission is 0 and
slippage > 0), net `profit_factor > pf_min`, `cost_share < max_cost_share`.
No positive gross trades → FAIL.

### 5.10 `biases` (F-10)
PASS iff the causality test of this strategy is registered as passed
(`validation/golden_manifest.json`, written by the test suite: strategy id → code hash
that passed; compare with current hash), survivorship disclosure present, ledger rows
for the symbol ≥ 1. Missing or stale manifest → FAIL with reason.

### 5.11 `trade_sample` (soft)
PASS iff `oos_n ≥ trade_sample.min`.

### 5.12 `pbo` (soft)
Always NA, reason `"not implemented in v1"`.
**Note:** this alone must not force `needs_review`: only **hard** NA and soft **FAIL**
affect the verdict.

### 5.13 `tail` (F-16, soft)
Report `var_95, var_99, cvar_95, cvar_99` of daily returns; PASS iff all finite and
`cvar_99 ≤ cvar_95`.

### 5.14 `sizing` (soft)

## 6. Sizing — `sizing.py`
Every quantity is **position notional / equity**.

```
p = share of trades with ret > 0 ; q = 1-p
W = mean(ret>0) ; L = mean(|ret|, ret<=0) ; L_max = max(|ret|, ret<0)
f_risk     = risk_per_trade / L_max                       # no losses: leverage_cap, flag
half_kelly = max(0, kelly_fraction*(p*W - q*L)/(W*L))     # no losses: leverage_cap, flag; no wins: 0
f_dd       = dd_budget / mdd_p95                          # mdd_p95 = 0: leverage_cap
f          = min(f_risk, half_kelly, f_dd, leverage_cap)
binding    = name of the smallest ('risk'|'kelly'|'drawdown'|'leverage_cap')
notional = f*equity ; qty = notional/price (NSE: floor)
risk_per_trade_worst = f*L_max ; kill_line = f*mdd_p95
kelly_reliable = n_trades >= 30
```
Report also `L_p95`, `L_median`, `basis` string. PASS iff `0 < f ≤ leverage_cap and qty > 0`;
no trades → NA.

## 7. Disclosures
`bias_disclosures` always contains: survivorship sentence, sample sentence (years,
regime cycles, OOS trades), slippage sentence "slippage is an assumed floor, not
measured", and for walk-forward "each segment starts flat and is force-closed".
`slippage_diagnostic = {gap_bps_median, charged_bps, diagnostic_only: true}` where gap
= `|open[t+1]/close[t]-1|` at signal bars.

## 8. Acceptance tests (`tests/unit/test_stats.py`, `test_gates.py`)

`TR = numpy.linspace(-0.05, 0.05, 100)`.

| ID | Test | Expected (±1e-6) |
|---|---|---|
| AT-07.1 | `deflated_sharpe(0.12,1000,0,3,TR)` | S0 = 0.0737862630, dsr = 0.9272270283 → gate FAIL |
| AT-07.2 | `deflated_sharpe(0.08,1000,0,3,TR)` | dsr = 0.5777277360 |
| AT-07.3 | `deflated_sharpe(0.08,1000,0,3,[0.08])` | S0 = 0, dsr = 0.9942071941 → PASS |
| AT-07.4 | `deflated_sharpe(0.12,1000,-1,8,TR)` | dsr = 0.9138638489 |
| AT-07.5 | trials ±1 repeated, N = 25 / 100 / 500 (odd N padded with 0) | S0 ≈ 1.957 / 2.531 / 3.053 (±0.001) |
| AT-07.6 | `b=[.01,-.02,.03,-.01,.02,0,-.015,.025]`, `s=0.5b+[.002,.001,.003,0,.002,.001,.002,.001]`, ppy 365 | beta .5254901961; alpha_ann .5009803922; t 4.9285605922; ir 33.2905935 (±1e-5) |
| AT-07.7 | `s == b` | beta 1, std(x)=0 → NA |
| AT-07.8 | flat strategy | NA, B&H stats present |
| AT-07.9 | trade rets `[.05,-.02,.03,-.01,.10,-.04]` | PF 2.5714285714; MDD .04; single share .9090909091 → `single_trade` FAIL |
| AT-07.10 | shuffle on those rets, 10k | `mdd_p50 ≤ p95 ≤ p99`; every MDD ≤ 1-(0.99·0.98·0.96) ; same seed → same output |
| AT-07.11 | bootstrap, daily mean negative | `pnl_p05 < 0` → FAIL |
| AT-07.12 | bootstrap, all daily returns +0.001 | `pnl_p05 > 0`, prob_profit 1 → PASS |
| AT-07.13 | bootstrap passes while shuffled MDD is 0.9 | gate PASS |
| AT-07.14 | `block_len([40]*5, 1000)` / `([1]*5,1000)` / `([300],1000)` | 40 / 5 / 100 |
| AT-07.15 | sizing with p=.52, W=.032, L=.023, L_max=.08, mdd_p95=.28, equity 10000 | f_risk .125; half_kelly 3.8043478 ; f_dd .8928571; **f .125**, binding `risk`, notional 1250, kill_line .035 |
| AT-07.16 | p=.45, W=L=.023 | half_kelly 0, f 0, FAIL |
| AT-07.17 | exact Kelly with L=1, W=b | equals `0.5*(p*b-q)/b` |
| AT-07.18 | dof: used 57, IS 400, max .10 (Pardo p.293) | ratio .1425 FAIL; used 64, IS 730 → PASS |
| AT-07.19 | wfa numbers: windows IS ret `[.40,.20]` over 2y each, OOS `[.06,.04]` over .5y each | wfe = (.10/1)/(.60/4) = .6667 PASS; OOS `[.03,.02]` → .333 FAIL |
| AT-07.20 | expected trades: IS 20 trades/730 d, OOS 182 d, 2 windows | expected 9.97; oos_n 5 passes the fraction, 4 fails |
| AT-07.21 | each threshold at, just below, just above (parametrised from the profile) | boundary semantics exactly as written (`>` vs `≥`) |
| AT-07.22 | regime: no bear day in span | FAIL |
| AT-07.23 | regime: trade entered the day the label flips | takes the previous day's label |
| AT-07.24 | verdict matrix over all gates × {PASS,FAIL,NA} single deviations | per §1; `pbo` NA alone → approved |
| AT-07.25 | exploratory run with all PASS | `needs_review` |
