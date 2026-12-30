# Forward test: near-miss strategies on futures data nobody has seen

## Pre-registration (frozen 2026-12-25, before any forward bar exists)

- **Why:** no strategy is approved. The near-misses were rejected mainly by the deflated
  Sharpe, which grows stricter with every trial in the pool. Data that did not exist when they
  were chosen is the one test that more trials cannot weaken. This costs nothing to set up:
  the code, parameters and candidate list are frozen in git now, and `forward.py` runs the
  frozen code on later bars whenever they are loaded. No recorder or live feed is needed.
- **Candidates, chosen by a fixed rule** (`freeze_candidates.py`, output `candidates.json`): for each
  (strategy, symbol, exchange, timeframe), the most recent completed full validation that is not
  exploratory; kept if it has at most one hard-gate failure **and** a deflated Sharpe >= 0.90.
  Three qualify:

  | validation | strategy | market | params (last WFA window) | failed gate | DSR |
  |---|---|---|---|---|---|
  | `c5bc7326` | `ma_single` | MES 1d | n_days 39 | regime | 0.966 |
  | `712bb150` | `tsmom` | MES 1h | lookback_days 126 | multiple_testing | 0.948 |
  | `d380de3d` | `momentum_20` | MNQ 1d | lookback_days 20 | multiple_testing | 0.929 |

  All three are futures. No crypto or US equity validation met the rule.
- **Fixed in advance:** strategy code at the commit that adds this file (strategy hashes in
  `app/validation/golden_manifest.json`); the parameters above; baseline profile costs; $100,000;
  the validation simulator (`validation.runner.run_params`), as in the MNQ holdout.
- **Forward window:** from 2026-10-22, the first daily bar with no minute loaded before the
  freeze (futures data ended 2026-10-20 23:00 UTC; the bar labelled 2026-10-21 holds some of
  those minutes). The 2026 holdout ran to 2026-10-20, so it does not overlap. **Verdict after
  12 months of forward data (2027-10-22).** Earlier runs are interim and descriptive only.
- **Pass, per candidate:** trade P&L (closed trades, open position marked to the last close,
  **excluding interest on cash**) > 0 **and** dollar profit factor > 1. The MNQ holdout showed
  why interest is excluded: it turned losing trades into a "positive" account.
- **What it decides:** a candidate that passes goes back to the owner with its validation and
  forward record for an approval decision (approval stays the owner's). A fail closes it. No
  candidate is added, re-parameterised or swapped after this commit.
- **Run outside the API:** no ledger trials.

## Blocked on data

Futures bars after 2026-10-20 are not loaded (the live US feed is disabled; futures came from
seed files). Until they are, `forward.py` prints "no forward data yet" (`output-2026-12-25.txt`).
Loading futures data is the owner's call; once it is loaded the forward window fills from
2026-10-22.

## Results

(Appended per run, with the date. Nothing above changes.)

### 2026-12-29 — interim 1 (data loaded; descriptive only)

**Data (owner decision 2026-12-29: enable the live feed).** Futures after the seed come from
Yahoo's continuous front-month tickers (`ES=F`, `NQ=F`) via CryptoMarketData's top-up
(`backfill.py --dataset futures`, daily cron): 1-minute bars from 2026-11-30 (Yahoo keeps ~30
days), and for 2026-10-21..11-29 one 60-minute bar per hour (`source='yahoo_60m'`). Yahoo's
series is the same unadjusted contract series as the seed: hourly closes 2026-10-01..20 match the
seed's minutes (median difference 0.000%, p99 < 0.08%). All three candidates run on 1h or 1d
bars, which are exact over the hourly-filled weeks. Yahoo switched NQ to the March contract
mid-session (2026-12-14 ~11:30 ET, +1.03%); roll detection v2 (`us_futures.ROLL_METHOD`) finds it
and leaves the 85 earlier ES/NQ rolls unchanged. No candidate, parameter or rule above changed.

| candidate | forward bars | trades | trade P&L | dollar PF | buy & hold |
|---|---|---|---|---|---|
| ma_single MES 1d | 46 (to 12-28) | 2 | −$598 | 0.36 | −3.73% |
| tsmom MES 1h | 1,045 (to 12-29 07:00) | 8 | −$5,404 | 0.04 | −4.47% |
| momentum_20 MNQ 1d | 46 (to 12-28) | 2 | +$392 | 1.40 | −4.06% |

Two months of a twelve-month window: no verdict (`output-2026-12-29.txt`).
