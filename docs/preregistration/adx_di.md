# Pre-registration — adx_di (TR-18)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Pruitt Ch.2. Catalogue 05 entry TR-18.

## Rationale
ADX/DI trend entry (Pruitt Ch.2): enter on strong ADX with +DI dominance; when ADX is
not strong, exit on a close below the prior N daily closes. **Priors only (F-28).**

## Rules (fixed, no grid; rolling daily bars)
- `adx_days = 14`, `adx_level = 35`, `exit_lookback = 3` (single values; grid has 1
  combination).
- strong = adx > adx_level. Flat: entry if strong and +DI > −DI. Long: if strong,
  exit when −DI > +DI; when not strong, exit when close < prior_min(close, exit_lookback).
- Warmup: 100 days. `dof_used = 31` (spec table; WFA plan: IS 24 months, 12 windows,
  first OOS 2020-01).

## Expected result (honest)
A trend-strength prior: expect positive expectancy when ADX confirms a trend, rejection
on chop. The gate battery decides.

## Fixture note (mismatch with the spec's description, reported to the owner)
The spec's fixture says "20 flat bars and a close below the prior three → exit" and
"alternating ±1 closes → never enters". **Neither holds for the Wilder ADX in
`core.adx` on those synthetic series:** flat bars preserve the +DI/−DI ratio (TR=0
decays numerator and denominator at the same rate), so ADX stays pinned at 100 and the
DI-flip exit never fires; alternating closes make the highs monotone, so +DI dominates
and −DI stays 0 (dx=100) → the strategy enters. The tests assert the as-built
behaviour (`test_at_s13`); the weak-ADX exit path is exercised by the parity/causality
tests on random-walk data (adx_di trades there).

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture (`test_at_s13`, with the mismatch note above);
(b) causality; (c) parity; (d) invalid params; (e) listing; (f) manifest;
(g) manual backtest BTCUSDT 1d.
