# Pre-registration — saitta_sr (TR-15)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Kestner Ch.8. Catalogue 05 entry TR-15.

## Rationale
Saitta SR phase machine on rolling daily bars: a persistent phase (+1/−1/0) driven by
close vs the 20-day high/low SMA; the ended phase's extreme close becomes the top or
bottom. Flat: entry if top defined and close > top. Long: exit if bottom defined and
close < bottom. **ADAPT:** "price rises above" is read as the close.

## Rules (fixed, no grid)
- `band_days = 20` (single value; grid has 1 combination). Rolling daily bars.
- phase: +1 once close > sma(high, band); −1 once close < sma(low, band); else
  unchanged (starts 0). Closes of the current phase are kept; when the phase changes
  from −1, bottom = min(closes of the ended phase); from +1, top = max.
- Flat: entry if top defined and close > top. Long: exit if bottom defined and
  close < bottom.
- Warmup: 200 days. `dof_used = 24` (spec table; WFA plan: IS 24 months, 12 windows,
  first OOS 2020-01).

## Expected result (honest)
A phase/trend prior: expect positive expectancy when the phase machine locks a trend,
rejection on chop where the phase flips frequently. The gate battery decides.

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture: band_days=2; closes [10,12,14,13,11,9,8,10,13,15,16,12,10,7,6],
high/low = close±0.5 → targets [0×9, 1,1,1,1, 0,0]; top=14 from index 4, bottom=8 from
index 7, top=16 from index 11 (`test_at_s12`); (b) causality; (c) parity;
(d) invalid params; (e) listing; (f) manifest; (g) manual backtest BTCUSDT 1d.
