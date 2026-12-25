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

## Result (run 2026-12-25, `holdout.py`, full output in `output.txt`)

**Pre-registered rule: PASS** - net P&L +$2,389 (+2.39%) and net profit factor 1.04 over 12
closed trades (201 sessions, 2026-01-02 to 2026-10-20; Sharpe 0.42, max DD 7.4%, exposure 49%).

**But the pass is not support for the strategy:**

- The trades themselves lost money: their net P&L sums to **-$735**; the account is positive only
  because idle collateral earned T-bill interest (~$3.1k). The rule said "net P&L", which the
  validation's reference run also measures with interest, so the verdict stands as written -
  but the trading edge in the holdout is about zero or negative.
- The profit factor of 1.04 is on per-trade returns (as the gates compute it); on dollars it
  is 0.93. One trade (2026-04-10 to 06-10, +$7,864) carries the period; 3 of 12 trades won.
- Holding MNQ made +14.5% over the same span (one contract +$7,547) against +2.4%.

**Reading:** consistent with the deflated-Sharpe rejection - the 2017-2025 result does not
show up out of sample. The verdict stays `rejected`; the holdout is spent and is not re-run.
