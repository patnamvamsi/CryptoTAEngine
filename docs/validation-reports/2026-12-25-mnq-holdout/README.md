# Holdout: momentum_20 on MNQ, 2026-01-01 to 2026-10-20

## Pre-registration (written and committed before the run)

- **Why:** `momentum_20` MNQ passed every hard gate in the US batch (`bfb1ed83`), then failed
  the deflated Sharpe (0.929 < 0.95, `d380de3d`) once the batch's own trials were in the pool.
  The futures data after 2025-12-31 has not been used by any validation; this spends it, once.
- **Fixed in advance:** strategy `momentum_20`, `lookback_days` 20 (the only grid value and the
  WFA choice in every window), MNQ (data root NQ, roll-adjusted), 1d bars, us_futures cost
  profile at x1, $100,000, the same simulator as the validation's reference run, trading from
  2026-01-01 (warm-up before that) to the last bar, 2026-10-20. Buy-and-hold MNQ over the same
  span is the comparison. Run by a script, outside the API, so it adds no ledger trial.
- **Pass:** net P&L > 0 **and** net profit factor > 1 over the holdout's closed trades
  (an open position at the end is marked to the last close and counted).
- **Read with care:** ten months is ~8-10 trades at the validation's rate (79 OOS trades in
  9 years); a pass is weak evidence, a fail is weak evidence too. Neither changes the
  validation verdict, which stays `rejected`; approval remains the owner's decision.
- **No second look:** whatever the result, the parameters and the pass rule above are not
  changed and the holdout is not re-run with variations.
