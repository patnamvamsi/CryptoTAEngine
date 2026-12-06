# Pre-registration — divergence_index (MR-06)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Kestner Ch.8. Catalogue 05 entry MR-06.

## Rationale
Divergence index (Kestner Ch.8): `di = momentum(close,fast) × momentum(close,slow) /
std(d,slow,ddof=1)²`. Enter on a negative divergence index while slow momentum is
positive. **ADAPT:** the book gives entries only ("sell signals" at the mirror
condition), read here as stop-and-reverse; the 40-day maximum hold is ours, to bound a
position the mirror signal may never close. Book: futures .73, stocks .40.
**Priors only (F-28).**

## Rules (fixed, no grid; rolling daily bars)
- `fast_days = 10`, `slow_days = 40`, `level = -10`, `max_hold_days = 40` (single
  values; grid has 1 combination). `level` is a signed threshold — the base positive-
  value guard is overridden for this parameter only.
- `d = close − close[-1]`; `di = momentum(close,fast) × momentum(close,slow) /
  std(d,slow,ddof=1)²` (sd 0 → NaN).
- Flat: entry if `di < level` and `momentum_slow > 0`. Long: exit if `di < level` and
  `momentum_slow < 0`, or when the max hold expires (`i − entry_index + 1 >= n(max_hold)`).
- Warmup: 41 days. `dof_used = 44` (spec table; WFA plan: IS 24 months, 12 windows,
  first OOS 2020-01).

## Expected result (honest)
A divergence/mean-reversion prior: expect positive expectancy when the divergence
resolves with the slow trend, rejection when the mirror condition fires repeatedly.
The gate battery decides.

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture: fast=2, slow=5, level=-1; closes rising +1,+3 alternately
for 12 bars then two falls of 3; di computed independently in-test; entry at the first
bar satisfying both conditions; max-hold exit with max_hold_days=3 (`test_at_s15`);
(b) causality; (c) parity; (d) invalid params; (e) listing; (f) manifest;
(g) manual backtest BTCUSDT 1d.
