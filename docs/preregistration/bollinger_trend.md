# Pre-registration — bollinger_trend (TR-22)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Pruitt Ch.2/3. Catalogue 05 entry TR-22.

## Rationale
Bollinger trend cross (Pruitt Ch.2/3): enter on a fresh cross of the upper band, exit
below the mid band. **ADAPT:** the dollar-stop variants and the walk-forward case
(TR-22b) are not built.

## Rules
- Grid: `ma_days ∈ {20, 60}` (2 combinations); `k = 2.0` fixed.
- All bars on 1d; rolling daily on intraday. `(lo, mid, up) = bollinger(close, ma_days, k)`.
- Flat: entry if `close > up` and `close[-1] <= up[-1]` (fresh cross). Long: exit if
  `close < mid`.
- Warmup: 60 days. `dof_used = 63` (spec table; WFA plan: IS 24 months, 12 windows,
  first OOS 2020-01).

## Expected result (honest)
A band-cross trend prior: expect positive expectancy when the band expands with trend,
rejection on mean-reverting chop. The gate battery decides.

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture: ma_days=5, k=1.5; closes [10]*6 + [13,14,15,12,9] →
targets 1 at indices 6–8; upper[6]=12.4 (`test_at_s14`); (b) causality; (c) parity;
(d) invalid params; (e) listing; (f) manifest; (g) manual backtest BTCUSDT 1d.
