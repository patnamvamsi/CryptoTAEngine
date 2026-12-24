# Options bid-ask spreads measured from trade bars (SPY, QQQ, IWM)

**Question.** The us_options cost model (research O2, built 2026-12-24) charges a half-spread of
max(tick, 2% of premium) on every leg, i.e. a round trip of 4% of premium. Is that close to what
these chains really cost?

**Short answer.** No. It is above the measured upper bound in nearly every bucket. Near-money,
20-45 day contracts measured about **0.5-1% of premium round trip in 2015-2021** (point
estimates) against the model's 4%; for 2023-2025 only an upper bound could be measured, and the
model is about 2x above it. Cheap and short-dated contracts are the exception: there the tick
floor dominates and the model is within 1.5-2.5x.

## Data and method

`us_options_ohlcv` holds 1-minute **trade** bars only: no quotes, no trade counts. The spread has
to be inferred from how trade prices bounce.

1. **Roll estimator, hedged.** A spread s makes consecutive trade prices alternate between bid
   and ask, giving the price changes a lag-1 autocovariance of -s^2/4. An option's price also
   moves with the underlying, so each contract-session's minute changes are regressed on the
   underlying's (delta), and the autocovariance is taken of the residuals over three consecutive
   printed minutes.
2. **Timing bias.** The underlying's minute close is not taken at the moment of the option's last
   trade in that minute. That mismatch adds its own negative autocovariance, about
   delta^2 x (underlying variance per minute) x (expected gap from the last trade to the minute's
   end); the gap follows from the share of minutes that printed (Poisson trades). Hence two
   numbers per bucket:
   - **upper bound**: uncorrected, 2 sqrt(-cov); the bias only ever makes it larger;
   - **point estimate**: 2 sqrt(-(cov + bias term)).
3. **Check on simulated trades** (`options_spreads/synth3.py`, mixed trade rates 1-60 a minute,
   0.5-2% daily volatility, delta 0.2-0.8):

   | true spread | upper bound | point estimate |
   |---|---|---|
   | $0.01 | 0.111 | 0.062 |
   | $0.03 | 0.119 | 0.053 |
   | $0.05 | 0.134 | 0.084 |
   | $0.10 | 0.148 | 0.103 |
   | $0.20 | 0.225 | 0.207 |
   | $0.40 | 0.413 | 0.398 |

   The point estimate is accurate from about $0.10 up and floors around $0.05-0.08 below that
   (it overstates small spreads). The upper bound always holds. A plain (unhedged) Roll on SPY
   shares fails outright: a minute's move (~$0.10) swamps the 1-cent spread.
4. **Sample.** SPY, QQQ, IWM; the second Wednesday of Feb, Apr, Jun, Aug, Oct and Dec of 2015,
   2017, 2019, 2021, 2023 and 2025 (108 sessions); every contract with 2-90 days to expiry and at
   least 15 printed minutes: 20,623 contract-sessions. Estimates pool all pairs in a bucket
   (buckets under 200 pairs omitted). Scripts and full output: `options_spreads/`
   (`measure.py`, `analyse.py`, `results.txt`).

## Results (round-trip spread, $)

Days to expiry 20-45 (the default plan), median premium in the bucket; "model" is the full spread
the backtest charges at that premium (2 x max(tick, 2% x premium)).

| | period | moneyness | premium | upper | point | point % prem | model |
|---|---|---|---|---|---|---|---|
| SPY | 2015-17 | ATM +-1% | 2.90 | 0.036 | 0.016 | 0.5% | 0.116 |
| SPY | 2015-17 | OTM 1-3% | 1.55 | 0.027 | 0.013 | 0.8% | 0.062 |
| SPY | 2019-21 | ATM +-1% | 6.25 | 0.067 | 0.033 | 0.5% | 0.250 |
| SPY | 2019-21 | OTM 1-3% | 3.46 | 0.057 | 0.023 | 0.7% | 0.138 |
| SPY | 2023-25 | ATM +-1% | 8.09 | 0.151 | n/r | - | 0.323 |
| SPY | 2023-25 | OTM 1-3% | 4.61 | 0.119 | n/r | - | 0.184 |
| QQQ | 2015-17 | ATM +-1% | 2.27 | 0.030 | 0.017 | 0.8% | 0.091 |
| QQQ | 2019-21 | ATM +-1% | 6.67 | 0.068 | 0.034 | 0.5% | 0.267 |
| QQQ | 2023-25 | ATM +-1% | 8.99 | 0.335 | 0.290 | 3.2% | 0.360 |
| QQQ | 2023-25 | OTM 1-3% | 5.55 | 0.172 | 0.111 | 2.0% | 0.222 |
| IWM | 2015-17 | ATM +-1% | 2.56 | 0.033 | 0.021 | 0.8% | 0.102 |
| IWM | 2019-21 | ATM +-1% | 4.70 | 0.071 | 0.045 | 1.0% | 0.188 |
| IWM | 2023-25 | ATM +-1% | 4.64 | 0.119 | 0.085 | 1.8% | 0.186 |
| IWM | 2023-25 | OTM 1-3% | 3.43 | 0.112 | 0.083 | 2.4% | 0.137 |

n/r: not resolved (the bias correction exceeds the measured autocovariance). In 2023-2025 the
underlying's per-minute variance is large relative to the spread, so the timing bias dominates
and point estimates there (QQQ, IWM included) are least reliable and likely overstated.

At the money by days to expiry (all years): the model is 1.3-3x the point estimate for 2-19 days
(cheap premiums, tick floor) and up to ~11x where resolved for longer dates. By premium (20-45
days): under $1 the model is ~2x the point estimate; $1-3, 1.5-2.7x; $3-10, 1-1.4x for IWM and
QQQ (whose 2023-25 points are likely overstated) and unresolved for SPY.

## Effect on a backtest

tsmom on SPY, 1d, 2017-2025, $100k, default plan (call debit spread, 20-45 days, ATM, 2% wide,
10% risk), same 100 structures, costs scaled with `contract_cost_scale` (scales the half-spread
and commission together):

| scale | half-spread | return | Sharpe | max DD | half-spread paid |
|---|---|---|---|---|---|
| 1.0 (current) | 2% of premium | +55.7% | 0.32 | 58.9% | $135,658 |
| 0.5 | 1% (about the upper bound) | +159.2% | 0.50 | 53.3% | $91,641 |
| 0.25 | 0.5% (about the 2015-21 point estimates) | +235.7% | 0.59 | 52.7% | $53,865 |
| - | tsmom on SPY shares | +137.1% | 0.83 | - | - |

Costs decide whether an options expression of a signal looks viable here.

## Limits

- Estimates come from trade prices only; a print can fall inside the quote (price improvement),
  which makes the bounce, and so the estimate, smaller than the quoted spread. What a backtest
  needs is the cost against the print it fills at, which is what is measured.
- 108 sessions, mid-month Wednesdays; no event days (FOMC, CPI, expiries) on purpose or by luck.
- The data's volume looks far below real SPY volume in the early years (one source's prints), so
  liquidity filters and fill windows are stricter than the real market.
- SPY, QQQ and IWM trade in $0.01 increments at every price (the model's $0.05 tick over $3 is
  conservative for them).

## Options for the default (owner decision)

**Decided 2026-12-24: option 2**, with the costs gate on us_options also requiring a profit at
double the costs.

1. Keep 2% (very conservative; most results will fail on costs).
2. **Half-spread max($0.01, 1% of premium)**: about the measured upper bound for 2015-2021, about
   half the 2023-25 bounds; still conservative against every resolved point estimate.
3. Half-spread max($0.01, 0.5% of premium): about the 2015-2021 point estimates; optimistic for
   2023-25, where it could not be checked.

Whichever default is chosen, the costs gate can run a stress multiple (research O2 suggested
doubling) through a profile's `contract_cost_scale`.
