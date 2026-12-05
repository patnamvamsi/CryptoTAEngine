# Pre-registration — mas_pullback (MR-10)

**Date:** 2026-12-05 · **Owner:** DEC-13 ADAPT choices signed off 2026-12-05 ("please proceed now").
**Source:** Pruitt Ch.3. Catalogue 05 entry MR-10.

## Rationale
Moving-average-envelope pullback (Pruitt Ch.3): buy a %B trough (smoothed) while
price holds above the long trend; exit when %B recovers past the exit level or the
ATR stop is breached. **ADAPT:** the book's stop is $2,000 per point value;
replaced by `stop_atr × ATR(atr_days)` — a scale-free stop that works across
venues and timeframes. The book evaluates the exit on the close; ours fills next
open (framework rule, 04 §1).

## Rules (fixed, no grid)
- `entry_level = 0.25` (grid: 0.25 only); fixed `trend_days = 200`, `pb_days = 5`,
  `pb_k = 2.0`, `smooth_days = 3`, `exit_level = 0.75`, `stop_atr = 3.0`,
  `atr_days = 20`. Grid has 1 combination.
- Rolling daily bars for %B (`percent_b(close, 5, 2.0)`, population sd), its
  3-day average `m`, and ATR(20); the 200-day trend SMA is computed on all bars
  (01 §3 day convention).
- Entry (flat): `close > sma(trend) and m < entry_level`.
- Exit (long): `%B > exit_level` OR `close < entry_price − stop_atr × atr_at_entry`
  (`atr_at_entry` = ATR at the decision bar of the entry, stored in state).
- **ADAPT:** long-only — the book's short signal becomes a long exit, never a
  short. The same regime-gate caveat as DEC-09 applies: long entries only above
  the 200-day average.
- Warmup: 200 days. `dof_used = 205` (spec table; drives the WFA window plan:
  IS 72 months, 3 windows, first OOS 2024-07).

## Window plan (data from 2017-08-17, end 2026-01-01, baseline profile)
IS 72 months, 3 rolling windows, first OOS 2024-07 (file 11 §0 table; reproduced
by `is_months(205, baseline)`).

## Expected result (honest)
A trend-filtered mean-reversion prior: expect positive expectancy when the trend
filter holds and pullbacks revert; rejection when the filter is breached or the
stop fires repeatedly. The gate battery decides; a `rejected` verdict is a
first-class outcome. Book figures are priors, not promises.

## Mandatory tests (file 11 §0)
(a) hand-computed fixture: trend_days=20, atr_days=3, stop_atr=1; 40 closes
rising by 1, then −5,−5,−5 and recovery → one entry at the first bar where
m < 0.25; exit at the first bar where %B > 0.75 (verified in `test_at_s4`);
second case with a −15 gap bar → exit by stop (`test_at_s4_stop_exit`);
(b) causality (AT-05.9 form); (c) reference/backtrader parity (AT-05.10 form);
(d) invalid parameters rejected; (e) appears in `/backtest/strategies`;
(f) causality manifest entry; (g) one manual backtest on BTCUSDT 1d with summary
attached to the report.
