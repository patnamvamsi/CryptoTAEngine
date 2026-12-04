# 15 — Wave 5: statistical arbitrage and relative value

Needs 13 (C2, C6) and data: at least two aligned series (17 D-02 for crypto, D-01 for
NSE). A short crypto leg needs funding data (13 §2). Research only.
Add `statsmodels` to `requirements.txt` here.

## 0. Spread construction (all entries)

```python
build_spread(a, b, kind) -> Series
# "log_ratio": ln(a/b)            (relative value, Kestner log ratios)
# "regression": a - beta*b - c    (pairs; beta,c from training data only)
```
Position `+1` = long the spread. Leg weights: `log_ratio` ±0.5/∓0.5 (dollar neutral,
**ADAPT**); `regression` weights proportional to `1 : beta*price_b/price_a`, scaled to
gross 1. Indicators on spreads use closes only (`high = low = close`).
`sigma100` = standard deviation of the last 100 one-bar **changes** of the spread.

## 1. SA-01 `statarb_pairs` (Chan Ch.3/7; Wilmott Ch.13)

| Param | Default | Grid |
|---|---|---|
| `entry_z` | 2.0 | 1.5,2.0,2.5 |
| `exit_z` | 0.5 | 0.5,1.0 |
| fixed: `train_days` 252, `adf_p` 0.05, `half_life_max_days` 20, `stop_z` none | | |

```
fit on training data only (the WFA in-sample window, last train_days):
  OLS  log(a) = c + beta*log(b)                 # logs: ADAPT, Chan uses prices
  cointegration test: statsmodels.tsa.stattools.coint(log a, log b), require p < adf_p
  s = residual ; mu, sd of training s
  half-life: regress Δs on s[-1] : slope k ; hl = -ln 2 / k ; require k<0 and hl < 20
  screen fails -> no trading in the following OOS segment (recorded)
trade (frozen beta, c, mu, sd):
  z = (s - mu)/sd
  flat: long spread if z < -entry_z ; short spread if z > entry_z
  open: exit when |z| < exit_z  or sign of z has crossed
  segment end: close
```
Warm-up 252, dof 258, IS 7.5 years (formula of 08 §1: 90 months). On BTC-history
crypto pairs this leaves **at most 1–2 windows**: preflight is expected to fail with
`insufficient_span` for pairs involving assets listed after 2017. Use NSE data, or ask
the owner before changing the window rule. Pair selection among N candidates: every
pair tested is a ledger trial.

## 2. SA-03 `rv_stretch_100` (Kestner Ch.9)
```
s = (x - sma(x,100)) / sigma100(x)
flat: long if s < -2.5 ; short if s > 2.5
long: exit when s >= 0          short: exit when s <= 0
```
`x` = log ratio. Warm-up 101, dof 103, IS 36 m, 10 windows (full BTC span).
Book (30 spread markets, gross): Sharpe .49.

## 3. SA-04 `rv_oscillator` (Kestner Ch.9)
Two separate registrations:
- `rv_stoch`: slow %K(14,3) on `x`. Long when %K crosses back above 20; short when it
  crosses back below 80; reverse only. Book .40.
- `rv_rsi`: RSI14. Long if < 35, short if > 65; reverse only. Book .34.
Warm-up 60, dof 18/16, IS 24 m.

SA-05 and SA-06 reuse this machinery and are specified in 16.

## 4. Gates for market-neutral strategies
Benchmark = zero return (13 §6); regime series = BTC (crypto) or NIFTY 50 (NSE) labels;
report correlation with `donchian_breakout` (F-24 purpose: ballast).

## 5. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-15.1 | synthetic pair `ln a = 0.5 + 1.5 ln b + OU(half-life 5 d)`, b a random walk, 2000 days, seed 3 | beta within 1.5±0.05; screen passes; half-life 3–8 |
| AT-15.2 | 100 independent random-walk pairs (252 days) | screen passes ≤ 12 |
| AT-15.3 | frozen coefficients: alter OOS data | beta, mu, sd unchanged |
| AT-15.4 | AT-15.1 pair, zero costs | positive net; every exit at `|z|<exit_z` or crossing |
| AT-15.5 | failed screen | zero OOS trades, reason recorded |
| AT-15.6 | rv_stretch on series with one injected −3σ excursion | one long, exit at mean |
| AT-15.7 | rv_rsi crossing thresholds | reversal sequence correct |
| AT-15.8 | leg accounting | `equity change = Σ leg pnl - costs`, 4 fills per round trip |
| AT-15.9 | causality for all | pass |
