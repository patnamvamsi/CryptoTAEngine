# US futures and options backtests: rules to decide before building

Date: 2026-12-23. Status: research and recommendations, nothing built. Live US trading and a
live US feed stay disabled.

Each section lists the options for one rule and a recommendation. The recommendations are
chosen to fit what the data can support today; where the data limits the choice, it says so.
Exchange figures (margins, fees) change often: they are configuration, read from CME, Cboe
and the broker when the venue is built, never constants in code.

---

## 1. What the data supports (measured on market_data, 2026-12-23)

### Futures: `us_futures_ohlcv`, `us_futures_tick`

| Symbol | 1m bars | Ticks |
|---|---|---|
| ES | 2016-05-29 to 2026-10-20 (3.6 M) | 2025-09-19 to 2026-10-16 (215 M) |
| NQ | 2016-05-29 to 2026-10-20 (3.6 M) | 2025-09-19 to 2026-10-16 (120 M) |
| GC | 2025-09-19 to 2026-10-08 (0.37 M) | 2026-07-20 to 2026-10-08 (13 M) |
| SI | 2025-09-19 to 2026-10-09 (0.36 M) | 2025-09-19 to 2026-10-08 (14 M) |
| VIX | (none) | 2026-07-01 to 2026-10-02 (0.3 M) |

- **One series per root with no contract code**, and it is **not roll-adjusted**. Measured
  against the ETF at 15:00-16:00 ET each day:

  | Roll | ES / SPY ratio | NQ / QQQ ratio |
  |---|---|---|
  | 2024-03 (Fri 03-08 to Mon 03-11) | 10.0185 to 10.1431 (+1.24%) | |
  | 2025-06 (Fri 06-13 to Mon 06-16) | 10.0172 to 10.1077 (+0.90%) | 41.0915 to 41.5085 (+1.01%) |

  The series switches to the next contract at the Sunday-evening open of **expiry week**. A
  long position held through a year of rolls would book about 4-5% of phantom return (the
  carry in the calendar spread), and a short would lose it.
- The largest 1-minute moves in ES are real events (2020-03, 2025-04 tariffs, CPI days), so
  there are no bad prints of note.
- Only ES and NQ have enough history for the walk-forward and timescale gates (10 years).
  GC and SI have about one year: enough for a smoke test, not for a verdict.

### Options: `us_options_ohlcv`

- 5,995 underlyings, 2014-06 to 2026-10, 1-minute **trade** bars per contract
  (underlying, expiry, right, strike). **No bid/ask, no open interest, no greeks, no IV.**
- Liquid names are sparse at the contract level. SPY on 2025-06-10: 4,741 contracts traded, on
  average 24.9 one-minute bars each out of 390, across 33 expiries. The median underlying has
  about 5,000 bars in 12 years.
- **Strikes are as traded.** Across NVDA's 10:1 split (2024-06-10) the 2024-12-20 chain moves
  from a median strike of 1,130 to 120, because OCC adjusts the contracts. Following one
  contract across a split needs a mapping (strike / ratio, quantity x ratio).
- No `(symbol, time)` index until the build started on 2026-12-23 finishes (hours). Until then a
  chain query scans whole weekly chunks.
- The underlying's bars (us_equity) and splits and dividends (us_corporate_actions) are
  available. A risk-free rate is not loaded; h0d4r1's `fed_rate` dataset has one.

---

## 2. Futures rules

### F1. Continuous series and rolls (the decision that matters most)

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Back-adjust the stored series** | Roll at the Sunday open of expiry week (as observed). Gap = change in the future/ETF ratio across the roll, net of the ETF's own ex-dividend step. Shift all earlier bars by the gap (difference adjustment) | Uses the data we have; ES and NQ get 10 years; quick | Gap measured through a proxy (error around 0.05% of price); needs an ETF twin (SPY/ES, QQQ/NQ, GLD/GC, SLV/SI). Roll days for GC and SI still need detecting |
| B. Contract-level data | Buy per-contract history (e.g. Databento or CME DataMine). Roll by a rule (N days before expiry or first notice, or a volume crossover), back-adjust from the actual spread | Exact; any roll rule; also gives open interest | Cost and a provider choice (file 17, the owner's); new loader |
| C. No adjustment, never hold across a roll | Strategies must be flat over the roll window (Friday before to Monday of expiry week) | Simple; exact for intraday strategies | Rules out swing and trend strategies, which are the ones worth testing on futures |

**Recommendation: A now for ES and NQ, with difference (additive) adjustment.** Futures P&L
is points times multiplier, and additive adjustment keeps every trade's point P&L exact.
Ratio adjustment keeps percentage returns but distorts points. Charge a roll: a position held
across the roll pays one extra round trip (2 x commission plus 1 tick of slippage per leg).
Store the detected roll dates and gaps in a table so they can be checked. Treat B as the
upgrade path if futures become a focus. GC and SI wait (one year of data).

### F2. Contract specifications

Rules: integer contracts; prices rounded to the tick; P&L = points x multiplier.

| Root | Exchange | Multiplier | Tick | Tick value | Settlement | Contract months |
|---|---|---|---|---|---|---|
| ES | CME | $50 x index | 0.25 | $12.50 | Cash, Special Opening Quotation on the 3rd Friday | Mar, Jun, Sep, Dec |
| NQ | CME | $20 x index | 0.25 | $5.00 | Cash, as ES | Mar, Jun, Sep, Dec |
| MES / MNQ | CME | $5 / $2 | 0.25 | $1.25 / $0.50 | Cash | as ES / NQ |
| GC | COMEX | 100 oz | $0.10 | $10 | **Physical** | Active: Feb, Apr, Jun, Aug, Oct, Dec |
| SI | COMEX | 5,000 oz | $0.005 | $25 | **Physical** | Active: Mar, May, Jul, Sep, Dec |
| VIX | CFE | $1,000 x index | 0.05 | $50 | Cash, Wednesday settlement | Monthly |

**Recommendation:** model the micros (MES, MNQ) as the default instruments. Their price series
equal the minis, and 1/10 the size lets volatility-targeted sizing work at realistic capital
(one ES contract is about $300k notional). Keep the minis selectable.

### F3. Capital, margin and leverage

| Option | Rule |
|---|---|
| A. Notional cap only | Contracts so that notional is at most k x equity |
| **B. Margin plus a notional cap** | Initial margin per contract (configuration, from CME or the broker) x contracts must be at most a fraction of equity (e.g. 50%), **and** notional at most k x equity (e.g. 2x). Mark to market every bar; below maintenance margin, liquidate at the next bar's open plus slippage |
| C. Full SPAN | Exchange risk arrays |

**Recommendation: B.** SPAN is overkill for single-root strategies. The liquidation rule
matters because it is what ends a leveraged strategy in a crash such as March 2020. Credit idle
cash with a T-bill rate (load h0d4r1 `fed_rate`, or a configured constant). A futures strategy
holds about 90% of its capital as cash, and without that interest it is compared unfairly with
equities.

### F4. Sessions, calendar, bars

- CME Globex trades Sunday 18:00 to Friday 17:00 ET, with a daily halt from 17:00 to 18:00.
- Recommendation: bars over the full session. Daily bars by **trade date**: the session that
  opens at 18:00 belongs to the next day. The web server already labels ES daily bars this way.
- Holidays and early halts come from the CME holiday calendar. That is a new calendar module:
  the NYSE one does not fit futures.
- Equity-index futures have price limits (overnight +/- 7%; regular-hours circuit breakers at
  7/13/20% in step with equities). The backtest should not fill through a limit-locked bar.
  This is rare enough to log as an interpretation rather than build first.

### F5. Costs

**Recommendation:**
- Commission all-in per contract per side, as configuration. Retail is about $2.00-2.50 for
  minis and about $0.50-0.75 for micros, including exchange and NFA fees.
- Slippage: 1 tick in regular hours and 2 ticks overnight.
- The roll cost from F1.
- The costs gate (cost x2) applies unchanged.

### F6. Expiry and delivery

- ES, NQ and VIX are cash-settled: holding to expiry is safe but never needed, since the series
  rolls first.
- GC and SI are physically delivered. Rule: never hold past the day before **first notice
  day** (the last business day of the month before the contract month), and roll earlier.
  F1-A only works if the stored series rolls before first notice day; that needs checking when
  GC and SI have enough history.

### F7. Direction, benchmark, gates

- Shorting is allowed (no borrow), so LongShort strategies fit.
- **Benchmark: the roll-adjusted future held long**, not SPY. For ES that is SPY-like minus
  dividends plus cash interest; F3's interest credit makes the comparison fair.
- 252 periods a year; regime labels from the future itself.
- The multiple-testing gate pools trials per venue as now.

---

## 3. Options rules

### O1. Scope

| Option | What |
|---|---|
| **A. Defined risk only** | Long calls and puts, and vertical spreads (debit or credit); later iron condors and calendars. Max loss known at entry |
| B. Add covered calls and cash-secured puts | Needs share positions and assignment handling |
| C. Naked short premium | Needs Reg-T / portfolio-margin models, and assignment risk dominates |

**Recommendation: A, on liquid ETFs (SPY, QQQ, IWM), then single names with enough prints.**
The capital needed is the debit, or the spread width x 100 - credit, so no margin model is
required.

### O2. Fills without quotes (the second decision that matters most)

The data has trades only, so a backtest cannot see the spread it would pay.

| Option | Fill rule | Pros | Cons |
|---|---|---|---|
| **A. Next print plus a half-spread charge** | Enter or exit at the contract's next traded bar after the signal (its open), plus a modelled half-spread against you. No print within N minutes (e.g. 15): no fill, signal dropped (entry) or retried (exit) | Every fill is anchored to a real trade; honest about illiquidity | Needs a spread model; drops trades in thin contracts |
| B. Model mid plus a half-spread | Price from an implied-volatility surface (fitted to recent prints), plus a half-spread | Fills at any time | IV fitting on sparse prints is fragile, and the result depends on the model |
| C. Last trade | Fill at the last print, however old | Simple | Stale prints make the results fiction |

**Recommendation: A.** Half-spread model, configurable and deliberately conservative:
- max(one tick, p x premium);
- tick is $0.01 under $3 and $0.05 above for penny-program classes such as SPY, QQQ and IWM;
  $0.05/$0.10 otherwise;
- p is about 2% for near-dated near-money liquid ETF options and 5-10% for out-of-the-money or
  single names.

Then double it in the costs gate. Mark open positions at the last print, flag them stale after
N minutes, and use intrinsic value when the stale mark is below intrinsic.

### O3. Choosing the contract

| Option | Rule |
|---|---|
| **A. DTE and moneyness** | e.g. expiry 20-45 days out, strike nearest to x% out of the money of the underlying's price at the signal bar |
| B. Delta | Needs IV and greeks per contract (O7) |

**Recommendation: A first** (no model needed), **B once O7 exists.** Liquidity filter: the
contract printed at least N bars and V contracts on the previous session (e.g. 10 bars, 200
contracts). Otherwise step to the next strike toward the money, and give up after k steps.

### O4. Expiry, exercise, assignment

- US equity and ETF options are American style, 100 shares, physically settled, and expire
  after the close on expiry day. SPX index options are European and cash-settled (AM for
  monthlies, PM for SPXW). SPY and QQQ have daily expiries.
- **Rule: close every position by 15:45 ET on expiry day.** Anything still open is settled at
  intrinsic value from the underlying's 16:00 close (OCC exercises contracts $0.01 or more in
  the money automatically). This avoids modelling share delivery.
- **Early assignment of short legs:** assume a short call is assigned at the close before an
  ex-dividend date when its extrinsic value is below the dividend (dividends come from
  us_corporate_actions). Assume a short put is assigned when it is deep in the money with no
  extrinsic value left. Settle assignment against the long leg at intrinsic: the max loss of a
  spread is unchanged, but the trade ends early.
- 0DTE: technically supported (daily expiries are in the data), but fills at that horizon are
  where O2's spread model is weakest. Recommendation: exclude DTE below 2 until the fill model
  has been checked against real fills.

### O5. Corporate actions

- Strikes are stored as traded (NVDA 1130 to 120 across the split).
- Recommendation: when an underlying splits while a position is open, map the contract (strike
  / ratio, quantity x ratio for even splits). Refuse windows with uneven adjustments (odd
  ratios, special dividends, mergers), which carry non-standard deliverables.
- The underlying's bars for signals use the engine's adjusted series. Contract selection uses
  the **raw** underlying price, because strikes are raw.

### O6. Costs

**Recommendation:**
- Commission about $0.65 per contract, plus exchange and regulatory fees of about $0.02-0.05,
  as configuration. There is no per-trade minimum for spreads.
- O2's half-spread charge on every leg.
- The costs gate doubles both.

### O7. Pricing model (needed for delta selection, greeks and risk reports)

- Implied volatility per print from the price, the underlying price at the same minute, DTE,
  the risk-free rate (F3's T-bill series) and dividends (us_corporate_actions), with an American
  approximation (Bjerksund-Stensland or Barone-Adesi-Whaley) or a binomial tree.
- Fit a per-expiry smile from that day's prints. Greeks come from the smile.
- **Recommendation:** build it after O1 to O6. Not needed for the first version (moneyness
  selection).

### O8. Capital, sessions, gates

- Capital at risk per trade = max loss. Position count is capped by available cash.
- Sessions 09:30-16:00 ET (some index and ETF options trade to 16:15). Signals from the
  underlying's regular-hours bars.
- Benchmark: the underlying held long (adjusted). Periods: 252.
- Walk-forward and timescale gates apply to the underlying's signal timeframe.
- Trial counts are pooled per venue as for other venues. Every new choice (DTE, moneyness,
  spread width) is a trial parameter and counts toward the multiple-testing pool.
- Live trading later: the pattern-day-trader rule ($25k minimum for frequent day trades in a
  margin account) applies. Noted only, since live US trading stays disabled.

---

## 4. Suggested order

1. **Futures F1-A plus F2 to F7 for ES and NQ (MES and MNQ default)**: the data supports
   10-year validations now. About one build wave.
2. **Options O1 to O6 on SPY, QQQ, IWM**: depends on the options index finishing. About one to
   two waves.
3. Options O7 (IV, greeks, delta selection).
4. Contract-level futures data (F1-B) and GC/SI, VIX when the data allows.

## 5. Decisions for the owner

1. Futures roll method: **A** (proxy back-adjust of the stored series, recommended), B (buy
   contract-level data, a provider choice), or C (flat over rolls only).
2. Default futures instrument: **micros** (recommended) or minis.
3. Interest on idle cash: **yes, T-bill rate** (recommended; needs `fed_rate` loaded) or none.
4. Options scope: **defined risk only** (recommended), or also covered calls and cash-secured puts.
5. Options fill rule: **next print plus modelled half-spread** (recommended), or model mid.
6. Minimum DTE: **2** (recommended) or allow 0DTE.

**Decided 2026-12-23** ("go with the recommendations"): 1 A, 2 micros, 3 T-bill interest, 4
defined risk only, 5 next print plus modelled half-spread, 6 minimum DTE 2. Futures built the same
day (PROGRESS 2026-12-23), with one change measured during the build: ratio rather than
difference back-adjustment (difference adjustment raised ES 2016 prices by ~40% and understated
early percentage returns by ~2.5%/yr against SPY).

**Options built 2026-12-24** (PROGRESS 2026-12-24): O1-A on SPY, QQQ, IWM; O2-A with the
half-spread model above; O3-A; O4 expiry close at 15:45 ET, intrinsic settlement and the
early-assignment rules; O5 windows with splits refused (no mapping yet); O6 costs; O8 sizing by
max loss. Not built: O7 pricing model and delta selection, single names, covered calls/CSPs.
