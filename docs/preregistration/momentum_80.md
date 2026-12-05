# Pre-registration — momentum_80 (TR-04)

**Date:** 2026-12-05 · **Owner:** DEC-13 ADAPT choices signed off 2026-12-05 ("please proceed now").
**Source:** Kestner Ch.7 (Cooper). Catalogue 05 entry TR-04.

## Rationale
Time-series momentum on an 80-day horizon: past 80-day return sign persists. Kept
separate from `tsmom` (v1, lookback grid 63/126) so v1's registered grid stays as
registered. Book figures (gross, long/short, 1975–2015 US futures/stocks): futures
Sharpe 1.01, stocks 0.43 — **priors only (F-28)**.

## Rules (fixed, no grid)
- `lookback_days = 80` (single value; grid has 1 combination).
- Target: `1` if `close[i] > close[i − n(80)]`; `0` if `close[i] < close[i − n(80)]`;
  else unchanged (persistent state, starts flat).
- Long-only (ADAPT): the book is long/short; the short signal becomes a long exit
  (target 0), never a short.
- Warmup: 80 days. `dof_used = 81` (longest data lookback + 1).

## Window plan (data from 2017-08-17, end 2026-01-01, baseline profile)
IS 30 months, 11 rolling windows, first OOS 2020-07 (file 11 §0 table).

## Expected result (honest)
A trend-following prior: expect positive expectancy on trending stretches, rejection
on chop. The gate battery decides; a `rejected` verdict is a first-class outcome.
Book Sharpe is a prior, not a promise.

## Mandatory tests (file 11 §0)
(a) hand-computed fixture: closes `[10,11,12,11,13,14,13,12,11,15]`, lookback 3 →
`[0,0,0,1,1,1,1,0,0,1]`; (b) causality (AT-05.9 form); (c) reference/backtrader
parity (AT-05.10 form); (d) invalid parameters rejected; (e) appears in
`/backtest/strategies`; (f) causality manifest entry; (g) one manual backtest on
BTCUSDT 1d with summary attached to the report.
