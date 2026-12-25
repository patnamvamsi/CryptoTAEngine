# Cross-asset trend on 21 ETFs (time-series momentum), 2008-2026

## Pre-registration (written and committed before any strategy return was computed)

- **Why:** single-market validations of trend rules all failed (US batch, 2026-12-25), and the
  MNQ holdout found no edge. The published evidence for trend following (Moskowitz, Ooi and
  Pedersen 2012, "Time series momentum", JFE; Hurst, Ooi and Pedersen 2017) comes from
  *diversified portfolios* across asset classes, not single markets. Futures history for such
  a portfolio is not loaded (file 17), but the US equity data holds long-lived ETFs for every
  asset class. This is one test of the published rule on that universe.
- **Status before the run:** only data checks were done (session counts, moves over 15%, all
  matching real events: Oct 2008, the 2020 oil crash, silver on 2026-01-30). No signal,
  weight or return of the strategy was computed.

### Fixed in advance

- **Universe (21), picked by asset-class coverage and liquidity, not by performance:**
  equities SPY IWM EFA EEM EWJ; bonds SHY IEF TLT TIP LQD HYG; real estate VNQ;
  commodities GLD SLV USO UNG DBC DBA; currencies UUP FXE FXY.
- **Data:** `us_equity` 1d regular-hours bars from the engine's loader (`market.bars`), back-adjusted
  for splits and cash dividends (total return). T-bill rate: `us_rates` US3M (percent, daily,
  carried forward past its last value 2026-10-26).
- **Signal** at the close of the last session of each month: sign of the asset's excess return
  over the past 252 sessions (sum of daily `log(1+r) - rf/252`). Zero is flat.
- **Risk:** sigma_i = EWMA volatility of daily excess returns, centre of mass 60 days (as MOP),
  annualised with 252. Raw weight `s_i / sigma_i`. The weight vector is scaled so the ex-ante
  portfolio volatility, from the trailing 252-session sample covariance, is 10% a year; then
  scaled down, if needed, to a gross exposure of at most 2.0 (Reg T margin).
- **Execution:** the target is traded at the close of the next session (one-session lag).
  Holdings drift with prices between rebalances.
- **Costs and financing:** 5 bp of traded notional per trade. Cash = equity minus the net
  holdings (short proceeds included); positive cash earns rf, negative cash pays rf + 1%;
  shorts also pay a 1% a year borrow fee on their notional.
- **Start:** first rebalance at the 2008-04-30 close (UNG, the latest listing, has 252 sessions by
  then), so returns start 2008-05-02 and run to the last bar, 2026-12-24. Capital $100,000.
- **Primary window:** 2013-01-02 to 2026-12-24, after the MOP paper was published (May 2012).
- **Pass:** on the primary window, the annualised Sharpe of daily returns in excess of T-bills,
  net of costs, is above 0 **and** its stationary block bootstrap (mean block 21 sessions,
  10,000 resamples, seed 20261225) gives a one-sided p < 0.05 (share of resampled Sharpes <= 0).
  With ~14 years this needs a Sharpe of roughly 0.45 or more.
- **Reported, not part of the verdict:** 2008-05 to 2012-12 and full-period results; costs at
  15 bp; a long/flat variant (shorts set to zero); return by asset class; calendar-year returns;
  correlation with SPY; SPY alone vs 80% SPY + 20% trend book (each daily-rebalanced, excess
  returns).
- **What the result decides:** PASS -> design a portfolio-mode backtest (file 13 C9 is not
  specified yet) and a paper-trading path for this book. FAIL -> drop ETF trend following; the
  rule, universe and parameters are **not** tuned and re-run.
- **Run by a script** (`etf_trend.py`) outside the API: it adds no ledger trial. It counts as one
  trial of its own family (N = 1).

### Known weaknesses, stated up front

- All 21 ETFs still trade in 2026: mild survivorship bias (these are the largest, oldest funds
  of their class).
- The author knew before the run that managed-futures indices did poorly in 2012-2019 and well
  in 2022; the rule above is the published one, not chosen with that in mind.
- 21 ETFs are fewer and more correlated than the 58 futures in MOP; commodity ETFs (USO, UNG)
  carry roll costs that futures trend followers partly avoid. A fail here does not refute the
  futures result; it says this ETF version is not worth building.

## Result (run 2026-12-25, `etf_trend.py`, full output in `output.txt`)

**Pre-registered rule: FAIL.** Primary window 2013-01-02 to 2026-12-24 (3,492 sessions), net of
5 bp: excess Sharpe **0.19**, annual return 2.88%, volatility 6.1%, max DD -13.5%; stationary
bootstrap one-sided p = 0.24 (5th percentile Sharpe -0.25). The pass needed p < 0.05.

Reported, not part of the verdict:

| | excess Sharpe | ann. return | max DD |
|---|---|---|---|
| 2008-05 to 2012-12 | 0.43 | 3.82% | -10.8% |
| full 2008-05 to 2026-12 | 0.27 | 3.11% | -13.5% |
| primary at 15 bp | 0.09 | 2.24% | -13.6% |
| long/flat, primary | 0.06 | 2.06% | -21.9% |

- **The book behaved like trend following is supposed to:** +12.1% in May-Dec 2008 (SPY -33.6%)
  and +17.7% in 2022 (SPY -18.2%); correlation with SPY about 0 daily and -0.17 monthly.
  Outside those crises it earned little; it lost 8.4% in 2016.
- **As a diversifier it helps drawdowns, barely the Sharpe:** 80% SPY + 20% trend book, primary
  window: Sharpe 0.80 vs 0.78 for SPY alone, max DD -27.7% vs -33.8% (full period -40.9% vs -51.4%).
- **Realised volatility was 6%, not the 10% target:** the 2.0 gross cap bound most of the time
  (mean gross 1.91), because bonds and currency ETFs need leverage to reach the target. Turnover
  5.8x equity a year.
- **Post-publication decay, as in the literature:** 2008-2012 Sharpe 0.43, 2013-2026 0.19. Bonds
  earned 3.9%/yr of the book in 2008-2012 and 0.45%/yr after.

**Decision (as pre-registered):** drop ETF trend following as a standalone strategy; the rule
is not tuned and re-run. The crisis-hedge property is real but small at this scale. Using it
as a hedge sleeve next to an equity holding would be a different question with its own
pre-registration.

Interpretation logged: "long/flat variant (shorts set to zero)" clipped signals at zero and kept
the 10% volatility scaling on the remaining longs.
