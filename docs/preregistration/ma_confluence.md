# Pre-registration — ma_confluence (TR-10)

**Date:** 2026-12-05 · **Owner:** DEC-13 ADAPT choices signed off 2026-12-05 ("please proceed now").
**Source:** Kestner Ch.8 (Cooper). Catalogue 05 entry TR-10.

## Rationale
Moving-average confluence breadth (Kestner Ch.8): count how many of n_pairs
fast/slow SMA pairs are aligned (fast > slow); a high confluence percentage marks
a coherent trend. Book figures (gross, long/short, stop-and-reverse): futures
Sharpe 0.87, stocks 0.51 — **priors only (F-28)**. The author's untested 25/75
and exit-at-50 ideas are **not** added (file 11 §3).

## Rules (fixed, no grid)
- `n_pairs = 20`, `enter_level = 60`, `exit_level = 40` (single values; grid has
  1 combination).
- `count = #{ n in 1..n_pairs : sma(close,n) > sma(close,4n) }` (strict).
- `macs = 100 * count / n_pairs`, undefined until 4·n_pairs closes exist.
- `target = 1 if macs >= enter_level; 0 if macs <= exit_level; else unchanged`
  (hysteresis band 40–60 holds the previous target).
- **ADAPT:** long-only — the book is stop-and-reverse; the short signal becomes a
  long exit (target 0), never a short.
- Warmup: 80 days (4 · n_pairs). `dof_used = 121` (spec table; drives the WFA
  window plan: IS 42 months, 9 windows, first OOS 2021-07).

## Window plan (data from 2017-08-17, end 2026-01-01, baseline profile)
IS 42 months, 9 rolling windows, first OOS 2021-07 (file 11 §0 table; reproduced
by `is_months(121, baseline)`).

## Expected result (honest)
A trend-breadth prior: expect positive expectancy when MAs align in trends,
rejection in chop where the confluence oscillates through the hysteresis band.
The gate battery decides; a `rejected` verdict is a first-class outcome.

## Mandatory tests (file 11 §0)
(a) hand-computed fixture: n_pairs=2, closes [10..17,15,13,11,9,8,7,8,10,12,14]
→ macs = NaN×7, 100,50,0,0,0,0,0,0,50,100,100; targets = 0×7,1,1,0×7,1,1
(verified by hand and in `test_at_s3`); 100 strictly rising closes → macs 100;
strictly falling → 0; (b) causality (AT-05.9 form); (c) reference/backtrader
parity (AT-05.10 form); (d) invalid parameters rejected; (e) appears in
`/backtest/strategies`; (f) causality manifest entry; (g) one manual backtest on
BTCUSDT 1d with summary attached to the report.
