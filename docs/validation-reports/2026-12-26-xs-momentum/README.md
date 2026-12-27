# Cross-sectional momentum on a point-in-time US large-cap universe, 1994 to March 2026

## Pre-registration (written and committed before any strategy return was computed)

- **Why:** stock momentum (Jegadeesh and Titman 1993; the "12-1" form in Fama-French UMD) is
  one of the most replicated return anomalies. It needs a universe of stocks, including
  the ones that later died, which file 17 (D-01/D-08) was waiting for. The equity
  minute data holds 82k symbols with delisted names, so the universe can be built from the
  data itself: at each date only stocks that were trading then can be picked.
- **Status before the run:** daily bars and the return panel were built and checked
  (`scripts/build_us_daily.py`, `scripts/us_daily_panel.py`, data checks below). No signal,
  portfolio or strategy return was computed.

### Fixed in advance

- **Data:** the panel from `scripts/us_daily_panel.py`, built from daily bars by
  `scripts/build_us_daily.py` (engine loader `raw_minutes_sql`, with the h0d4r1 split fix of
  commits 3d35eaa/8ed8598). Entities = symbols split at gaps of more than 90 days. Recorded
  Yahoo splits are applied only where the raw prices show them; Yahoo is authoritative (no
  inferred splits) where it knows the company; elsewhere only forward 2:1, 3:1, 4:1 and reverse
  1:4 or more are inferred, within 6%; bad closes (a >50% move undone the next day, or on a
  bar with < 10 minutes of trades) are carried into the next day; a >2x move across a gap of
  more than 20 days starts a new entity (rules and measurements in the script's docstring).
- **Universe at each month-end t** (last session of the month): common-stock entities with a
  bar at t, a raw close >= $5 at t, at least 273 sessions of history, and at least 200
  non-missing returns in the signal window; of those, the **1,000 with the highest average
  dollar volume over the last 63 sessions** (ranked against each other on the same dates, so
  changes in volume coverage across sources do not matter). "Sessions" are the entity's own
  bars. **Not common stock, excluded:** test issues (Nasdaq Trader test flag, `TEST`,
  `Z?ZZ.T`); preferreds, units, warrants, rights and when-issued lines (symbol suffix, or the
  listing's security name); ETFs and ETNs (Nasdaq Trader ETF flag). Listing flags come from
  the Nasdaq Trader symbol directory of 2026-12-24 (`nasdaqtrader/`, SHA256SUMS) and are
  applied only to a ticker's last entity (today's holder).
- **Signal:** compounded return from session t-252 to t-21 (12 months, skipping the last month).
- **Portfolios:** *winners* = top decile of the universe by signal (100 names), equal weight;
  *benchmark* = the whole universe (1,000), equal weight. Both traded at the close of session
  t+1, held for the month with weights drifting with prices.
- **Costs:** 10 bp of traded notional per trade, for both portfolios.
- **Delisting:** a held entity with no more bars is closed at its last close and the proceeds
  stay in cash until the next rebalance. No delisting return is added (none in the data):
  stated weakness.
- **Primary statistic:** daily active return = winners minus benchmark (both net). Information
  ratio = annualised mean / standard deviation (252).
- **Window:** first rebalance at the 1993-12-31 close, returns from 1994-01-04 to 2026-03-31,
  the last day of the raw source (mito0o852). After it the minute data is a split-adjusted gap
  fill covering ~10k instead of ~16k names (April-October 2026), then a 5-week hole and a
  ~4k-name live feed (December): not used.
- **Pass:** information ratio > 0 **and** stationary block bootstrap (mean block 21 sessions,
  10,000 resamples, seed 20261226) one-sided p < 0.05 (share of resampled IRs <= 0).
- **Reported, not part of the verdict:** sub-periods 1994-2008, 2009-2026Q1 and 2013-2026Q1;
  calendar-year active returns (2009 is the known momentum crash); long-short decile spread
  (winners minus losers, with a 1%/yr borrow fee on the short side); Sharpe over T-bills of
  winners, benchmark and SPY; turnover; costs at 25 bp; share of universe names that later
  delisted.
- **What the result decides:** PASS -> specify the file 13 C7 cross-section mode (and a
  point-in-time universe from this data) so the strategy can be validated and paper-traded.
  FAIL -> drop stock momentum; no re-tuning (decile, lookback, universe size) and re-run.
- **Run by a script** outside the API: no ledger trial; one trial of its own family.

### Known weaknesses, stated up front

- No delisting returns: a stock that collapses into delisting loses only up to its last
  print. This flatters any portfolio that holds such stocks; winners rarely do.
- Delisted names that Yahoo does not know have no dividends; their returns are price-only.
- Split inference is imperfect both ways: unrecorded 3:2 splits on delisted names stay as
  -33% days; a split day with a large move of its own stays (MOT 3:1 on 2000-06-02 reads
  -63%); an inferred 2:1/3:1/4:1 can remove a real crash of that size (about 1 in 4 such
  moves on liquid names was not a split where Yahoo can tell).
- Tickers re-assigned without a 90-day gap are not separated (HON 1999, T 2005).
- ETFs that no longer trade are not in today's listing and stay in the universe; so do
  closed-end funds (not flagged as ETFs).
- The author knew before the run that momentum has weakened since 2000 and crashed in 2009.

## Data checks

The first check run (2026-12-27, before this file was committed; no signal or return
computed) found problems that changed the rules above, so the pre-registration was revised:

- **Prices after 2026-03-31 were wrong** for split stocks: the engine loader multiplied raw
  h0d4r1 gap-fill bars by splits h0d4r1 had not adjusted for (VUG 436 -> 2650 on 2026-04-01,
  IWF x4, CTVA x6.7). h0d4r1 is split-adjusted for some symbols only (NVDA, MLI, WMT yes; ETFs,
  MTH no). Fixed in the loader (each split checked against h0d4r1's own closes); window ends
  2026-03-31 anyway (coverage).
- **The old split inference** (any ratio within 3%, 218k fixes) removed real moves on exactly
  the names momentum ranks (SNAP +47% 2018-02-07, OKTA -34% 2022-09-01, RIOT, GME). Replaced
  by the rules in `scripts/us_daily_panel.py`, measured on Yahoo-covered liquid names.
- **Yahoo splits of a later company** were applied to an earlier holder of the ticker (T,
  HON): recorded splits now need the raw prices to show them.
- **Test issues (ZVZZ.T, ZXZZ.T), preferreds and ETFs** (incl. leveraged) were in the top
  1,000: excluded.

- **Bad prints and ticker switches** (found in a second run): the daily close is the last
  minute bar, sometimes a bad tick (NVR 2008-06-11 at 0.01, MAM 2008-01-18 at 199,999.99);
  tickers changed hands after short gaps (ADP 2000, MS 2006, CIT 2009). Added: bad-close
  filter and a ticker-switch entity break (`scripts/us_daily_panel.py`).
- Unilever (UN) was wrongly flagged as an ETF (a 2x ETF took the ticker in 2026-07): the
  "last entity" test now looks at all the data, not only up to the window end.

Final check run (2026-12-28; output `checks.txt`), on the rebuilt bars (3,273 split symbols
rebuilt with the loader fix) and panel:

- Daily bars: 80.9M from 81,902 symbols (the other 462 catalog symbols have no regular-hours
  minutes). Panel: 123,286 entities; 71,519 inferred splits, 447 recorded splits rejected (the
  raw prices do not show them), 703,430 bad closes carried (almost all thin bars of illiquid
  names: 598 of them on names >= $5 with >= $5m a day, mostly test symbols).
- Exclusions: 11,307 preferred/unit/warrant/right/when-issued entities by symbol, 912 by
  listing name, 4,767 ETFs, 307 test issues. They remove 39,276 of 388,000 universe
  member-months (SPY, MDY, DIA, QQQ, sector ETFs ...).
- Universe: 388 rebalances, always 1,000 names; 6,814 distinct entities, 70.7% of which
  stopped trading before the window ends (delisted names are in). Samples look right
  (1994: INTC, TMX, MSFT, IBM, GM, MO; 2000: CSCO, MSFT, SUNW, JNPR, JDSU; 2008: AAPL, XOM,
  GOOG, GE, JPM; 2016: AAPL, AMZN, FB, BAC; 2026: NVDA, TSLA, MU, MSFT). QQQQ (the old
  Nasdaq-100 ETF ticker, no longer listed) is still in: stated weakness.
- Residual: 403 of 38,800 winner picks (1.0%) have a day above +200% in their signal
  window, some real (ENMD 1998), some switches without a gap or Yahoo-missed reverse splits
  (H 1993, NKLA 2024). Universe-member daily returns: |ret| > 50% on 4,555 of 21.0M rows.

These residuals were accepted without looking at any return of the strategy.

## Result (run 2026-12-28, `xs_momentum.py`, full output in `output.txt`)

**Pre-registered rule: FAIL.** 1994-01-04 to 2026-03-31 (8,114 sessions), net of 10 bp:
winners minus equal-weight universe **+3.99%/yr**, tracking error 17.9%, information ratio
**0.22**; stationary bootstrap one-sided p = **0.108** (5th percentile IR -0.07). The pass
needed p < 0.05.

Reported, not part of the verdict:

| | active /yr | IR | Sharpe winners | Sharpe benchmark | Sharpe SPY | long-short /yr (Sharpe) |
|---|---|---|---|---|---|---|
| 1994-2026Q1 | 3.99% | 0.22 | 0.36 | 0.34 | 0.49 | 9.57% (0.32) |
| 1994-2008 | 3.00% | 0.16 | 0.14 | 0.08 | 0.22 | 11.56% (0.39) |
| 2009-2026Q1 | 4.86% | 0.28 | 0.59 | 0.57 | 0.76 | 7.83% (0.26) |
| 2013-2026Q1 | 7.47% | 0.41 | 0.60 | 0.51 | 0.76 | 13.41% (0.43) |

- **The premium is there but too noisy to tell from zero at this size.** A 17.9% tracking
  error on a 100-name decile means 33 years give an IR standard error of about 0.17; the
  measured 0.22 is 1.3 of those.
- **It comes in bursts:** 1999 +126.5% active, 2020 +42.2%, 2024 +20.1%, 2025 +15.5%;
  against 1996 -18.0%, 1997 -22.2%, 2000 -22.2%, 2009 -19.6% (long-short -51.1%: the known
  momentum crash), 2016 -12.0%, 2021 -12.2%. Without 1999 the active return averages
  about +0.6%/yr (mean of the other calendar years' active returns).
- **More risk, not better risk:** winners max drawdown -77.0% vs -60.5% for the benchmark;
  winners' Sharpe over T-bills 0.36 vs 0.34. SPY (cap-weighted, 0.49) beat both.
- **Costs are not what kills it:** IR 0.17 at 25 bp; winners turnover 8.1x a year.
- **The recent stretch is the strongest** (2013-2026Q1 IR 0.41), the opposite of the decay seen
  in other tests; the author knew momentum had a good 2020s before the run, and this is one
  sub-period of four, chosen in advance but not tested.

**Decision (as pre-registered):** drop long-only stock momentum; no re-tuning of decile,
lookback or universe size and re-run. File 13's C7 cross-section mode is not specified on the
strength of this test. Before any other cross-sectional study, the residual data issues in
the "Data checks" section (no-gap ticker switches, Yahoo-missed reverse splits, unlisted
ETFs) would need their own fix.
