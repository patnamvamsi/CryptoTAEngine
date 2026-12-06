# Pre-registration — breakout_atr_stop (TR-02)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Kestner Ch.8. Catalogue 05 entry TR-02.

## Rationale
Donchian-style channel breakout with an ATR stop measured **from entry** (book text;
the digest's "trailing" is wrong). Entry as donchian_breakout; the long exit is
`close < prior_min(close, exit)` OR `close < entry_price − stop_atr × atr_at_entry`.
All exits are evaluated on the close and filled next open — looser than a resting
stop (said in each report).

## Rules (fixed, no grid)
- `entry_days = 40`, `exit_days = 20`, `atr_days = 20`, `stop_atr = 2.0` (single
  values; grid has 1 combination).
- Entry (flat): `close > prior_max(close, entry_days)` (as donchian_breakout).
- At the entry decision: `state.atr = atr(atr_days)[i]` (rolling daily, Wilder).
- Exit (long): stop checked first — `close < entry_price − stop_atr × state.atr`,
  then `close < prior_min(close, exit_days)`.
- Warmup: 60 days. `dof_used = 66` (spec table; WFA plan: IS 24 months, 12 windows,
  first OOS 2020-01).

## Expected result (honest)
A trend-following prior with a volatility-scaled stop: expect positive expectancy on
trending stretches, rejection on chop. The gate battery decides; a `rejected` verdict
is a first-class outcome.

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture: E=3, X=3, atr=2, stop=1; closes [10,10,10,12,12.5,9,9] →
entry at index 3, ATR(2) at index 3 = 1.0, exit at index 5 (`test_at_s10`);
(b) causality; (c) parity; (d) invalid params; (e) listing; (f) manifest;
(g) manual backtest BTCUSDT 1d.
