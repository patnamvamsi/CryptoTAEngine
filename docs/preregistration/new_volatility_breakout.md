# Pre-registration — new_volatility_breakout (TR-11)

**Date:** 2026-12-06 · **Owner:** Wave 3 authorised 2026-12-06 ("goahead with wave 3").
**Source:** Kestner Ch.12. Catalogue 05 entry TR-11.

## Rationale
Volatility-scaled momentum breakout (Kestner Ch.12): a move over x bars must exceed
`num × sqrt(x) × sigma` (sigma = rolling std of daily changes) to signal. Book (19
futures, long/short): Sharpe .74, all 12 years profitable; `num` was chosen on the
test sample. Book sizing is not used. **Priors only (F-28).**

## Rules (rolling daily bars)
- Grid: `num ∈ {1.0, 1.5, 2.0}` (3 combinations); fixed `x_min = 5`, `x_max = 20`,
  `sigma_days = 100`, `trail_sigma = 2.0`.
- `d = close − close[-1]`; `sigma = std(d, sigma_days, ddof=1)`.
- For x in x_min..x_max (ascending, longest x wins): `mv = close − close[-x]`;
  `th = num × sqrt(x) × sigma`; `sig = +1 if mv > th, −1 if mv < −th, else unchanged`.
- Flat: entry if `sig == +1`; `state.best = close`. Long: `best` tracks bar closes;
  exit if `sig == −1` or `close < best − trail_sigma × sigma` (current sigma).
- Warmup: 101 days. `dof_used = 120` (spec table; WFA plan: IS 42 months, 9 windows,
  first OOS 2021-07).

## Expected result (honest)
A volatility-filtered momentum prior: expect positive expectancy in trends, rejection
in chop where the sigma threshold oscillates. The gate battery decides.

## Mandatory tests (file 11 §0, applied by file 12)
(a) hand-computed fixture: x∈{2,3}, sigma_days=5, num=1, trail=2; closes
[100,101,100,101,100,101,100,104,106,108,109,108,107,103,102,103] → targets 1 at
indices 7–12; sigma[7]=2.049390, sigma[13]=2.302173 (`test_at_s11`);
(b) causality; (c) parity; (d) invalid params; (e) listing; (f) manifest;
(g) manual backtest BTCUSDT 1d.
