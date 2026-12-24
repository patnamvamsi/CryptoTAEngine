# US batch validation, 2026-12-24/25

Every strategy whose venue fit includes the US venues (21), baseline profile, daily bars, $100k:

- **us_equity** SPY, QQQ, IWM, 2005-01-01 to 2025-12-31 (QQQ 2005-2011 arrived in market-data
  during the batch; the 16 QQQ runs refused for coverage were re-run once it was there).
- **us_futures** MES, MNQ, 2016-06-01 to 2025-12-31.
- **us_options** (default plan, 1% half-spread) for the six closest SPY/QQQ results,
  2016-06-01 to 2025-12-31.

111 jobs, 109 completed; `ma_triple` on MES/MNQ cannot fit two walk-forward windows in the
futures history (insufficient_span). `ranking.txt` sorts by the number of failed hard gates;
`results.jsonl` has every gate per run; `run.py`/`rank.py` reproduce it (`KEY` = service key).

## Result: nothing approved

| | runs | 0 hard fails | 1 hard fail |
|---|---|---|---|
| us_futures | 40 | 1 (`momentum_20` MNQ, at the time) | 10 |
| us_equity | 63 | 0 (after the QQQ re-runs) | 20 |
| us_options | 6 | 0 | 0 |

- **The multiple-testing gate is the wall**: it failed 105 of 109 runs, and is the only hard
  failure in 29 of them. Most single-fail runs have Sharpe ~ buy-and-hold with small alpha.
- **`momentum_20` on MNQ** (20-day momentum, long only, one fixed parameter) was the only run to
  pass every hard gate: OOS PF 2.59 over 79 trades, alpha 8.6%/yr at beta 0.32 (t 2.25),
  Sharpe 1.27/1.21/1.26 on 1h/4h/1d, both regimes PF > 2.3; verdict `needs_review` only because
  one MNQ contract (~$51k notional) exceeds the 1%-risk size at $100k (sizing qty 0).
  **Re-validated after the batch** (`d380de3d`): the batch had added ~100 trials to the
  all-symbol pool (N 58 -> 95 effective clusters) and the deflated Sharpe fell from 0.968 to
  0.929: `rejected`. MES: 0.92 -> 0.85. This is the gate doing its job - a strong result found
  by searching 100+ strategy/market pairs is weaker evidence than the same result found first.
- **Options** do not rescue any signal: the best (`tsmom` QQQ, alpha 15%/yr on the options
  P&L) fails multiple testing, Monte Carlo and single-trade; four of six fail costs at 2x.
- Strong-looking but failing: `ma_single` MES (Sharpe 1.87, alpha 9.4%) fails regime;
  `oscillator_regime` MNQ (1.55) and `mas_pullback` MES (1.45) fail regime with ~17% exposure.

## Fixed along the way

- `ma_confluence` raised KeyError('target') when a window began inside its hysteresis band
  (453e535).
- The trials stage counted N after re-running, so trials written meanwhile by a parallel
  validation of the same symbol showed as "unrunnable" and the multiple-testing gate went NA
  (two QQQ runs reached `needs_review` that way; re-run: `rejected`) (73bf5f8).
