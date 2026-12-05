# Pre-registration — kestner_ma_system (TR-09)

**Date:** 2026-12-05 · **Owner:** DEC-13 ADAPT choices signed off 2026-12-05 ("please proceed now").
**Source:** Kestner Ch.8 (Cooper). Catalogue 05 entry TR-09.

## Rationale
Dual moving-average trend state machine (Kestner Ch.8): two persistent sub-system
states (short=20d, long=80d), each +1 when close is above a rising high-SMA and
−1 when below a falling low-SMA (slope lag L = n). Entry when both agree +1;
exit when close drops below the long low-SMA. Book figures (gross, long/short,
1975–2015): futures Sharpe 0.95 (11/12 years positive), stocks 0.44 — **priors
only (F-28)**.

## Rules (fixed, no grid)
- `short_days = 20`, `long_days = 80` (single values; grid has 1 combination).
- Sub-system state for length n, slope lag L = n:
  `state := +1 if close > sma(high,n) and sma(high,n) > sma(high,n)[−n];
   −1 if close < sma(low,n) and sma(low,n) < sma(low,n)[−n]; else unchanged (starts 0)`.
  **ADAPT:** persistent state (the book's chart example uses a one-day lag; the
  text says the slope lag is typically the average length — we take L = n).
- Entry (flat): `state(short) == +1 and state(long) == +1`.
- Exit (long): `close < sma(low, long)`. **ADAPT:** long-only — the book's short
  signal becomes a long exit, never a short.
- Warmup: 160 days (2 × long). `dof_used = 166` (spec table; drives the WFA
  window plan: IS 60 months, 5 windows, first OOS 2023-07).

## Window plan (data from 2017-08-17, end 2026-01-01, baseline profile)
IS 60 months, 5 rolling windows, first OOS 2023-07 (file 11 §0 table; reproduced
by `is_months(166, baseline)`).

## Expected result (honest)
A trend-following prior with a state-machine filter: expect positive expectancy on
trending stretches, rejection on chop. The gate battery decides; a `rejected`
verdict is a first-class outcome. Book Sharpe is a prior, not a promise.

## Mandatory tests (file 11 §0)
(a) hand-computed fixture: short=2, long=4, closes rise 10..20 then fall 18..9
then recover, high=close+0.5, low=close−0.5 → state(2)=0×12,−1×6,+1×4;
state(4)=0×7,+1×6,−1×7,+1×2; targets=0×20,1,1 (verified by hand and in
`test_at_s2`); (b) causality (AT-05.9 form); (c) reference/backtrader parity
(AT-05.10 form); (d) invalid parameters rejected; (e) appears in
`/backtest/strategies`; (f) causality manifest entry; (g) one manual backtest on
BTCUSDT 1d with summary attached to the report.
