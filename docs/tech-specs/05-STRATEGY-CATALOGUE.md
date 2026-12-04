# 05 — Strategy Catalogue

**Date:** 2026-12-04 · **Status:** reference catalogue. It adds nothing to the v1 build.
**v1 scope is unchanged:** the five strategies in `01` §3 (plus `statarb_pairs`, data-gated v1.5).

This document lays out every strategy found in the knowledge-base digests, plus the
ones found in the book texts that the digests omit. It records the rules, parameters,
reported evidence, gaps, and what each would need before it could run here.

## 0. How to read this

### 0.1 Status codes (proposals, except V1 / V1.5)

| Code | Meaning |
|---|---|
| **V1** | In the v1 build (`01` §3). |
| **V1.5** | Specified in `01`, blocked on data or a short leg. |
| **NEXT** | Rules complete enough, runs on BTC data, modest engine work. Candidate for a later wave. |
| **ENGINE** | Needs a capability the v1 engine lacks. |
| **DATA** | Needs data we do not hold. |
| **LOW** | Runnable, but weak or negative source evidence, or near-duplicate of another entry. |
| **INCOMPLETE** | Sources do not give enough rules to code without inventing them. |
| **EXCLUDED** | Out of firm scope. |

### 0.2 "Needs" tags

`C` closes only · `HL` high/low · `V` volume · `STOP` resting stop/limit orders ·
`SHORT` short selling · `UNITS` multiple units/pyramiding · `INTRA` session or
time-of-day logic · `CAL` calendar logic · `MULTI` two or more series ·
`UNIV` cross-section of many names · `EXT` external feed · `OPT` option chain / IV ·
`LOB` tick and order book · `ML` model training pipeline · `META` needs a base
strategy's simulated trade history

### 0.3 Reading the evidence

- All book results are **priors only** (F-28). Most are 1975–2015 US futures or
  stocks, long **and** short, many **gross of costs**. A long-only BTC version is a
  different strategy.
- **Kestner:** 1990–2001, gross of costs. `F` = futures portfolio, `S` = 34 stocks.
  Figures are annualized Sharpe / K-ratio.
- **Ruggiero:** figures come from OCR'd tables; treat them as approximate.
- **Natenberg:** the PDF is a scan; its digest was written from model knowledge, not
  from the text. Verify against the book before building anything from it.
- **"Not stated"** means I did not find the rule in the text I read. Any value chosen
  later is ours, and must be recorded as an adaptation.
- Coverage method: all digest strategy sections, plus targeted searches of the
  Kestner, Pruitt, Chan and Tomasini texts. It is **not** a page-by-page reading of
  the nine books (see §12).

## 1. Coverage table

### 1.1 Trend following and momentum

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| TR-01 | Channel breakout 40/20 | Kestner 7 | C | **V1** `donchian_breakout` | Primary trend benchmark |
| TR-02 | 40/20 breakout + 2×ATR20 stop | Kestner 8 | C HL | NEXT | Book improves Sharpe F .41→.66, S .16→.36 |
| TR-03 | 20-day momentum | Kestner 7 | C | LOW | Dominated by TR-04; .86 correlated with breakout |
| TR-04 | 80-day momentum | Kestner 7 | C | NEXT | Best futures Sharpe among the standard set (1.01) |
| TR-05 | Time-series momentum 63/126d | INVENTORY §7 | C | **V1** `tsmom` | Slow-momentum baseline |
| TR-06 | 12-1 momentum, multi-lookback blend | INVENTORY §7 | C | LOW | Rules not in any digest strategy section; 12-1 fails DoF on BTC history |
| TR-07 | Dual MA 10/40 | Kestner 7 | C | **V1** `ma_cross` | Control |
| TR-08 | MA families: single, dual, triple | Pruitt 3 | C STOP | LOW | Same family as TR-07; single-MA versions lose |
| TR-09 | Kestner moving-average system | Kestner 8 | C HL | NEXT | Strongest futures trend system in the book (.95) |
| TR-10 | Moving Average Confluence | Kestner 8 | C | NEXT | Sharpe .87 / .51; no tunable parameter needed |
| TR-11 | New Volatility Breakout | Kestner 12 | C | NEXT | Full worked case study; profitable all 12 years |
| TR-12 | 1-day volatility breakout | Kestner 7 | C | LOW | Futures Sharpe .02 |
| TR-13 | Second Order Breakout | Kestner 8 | C | LOW | Weak (.21 / .16) |
| TR-14 | Three in a Row (weeks) | Kestner 8 | C | LOW | .55 / .55, but author advises against standalone use |
| TR-15 | Saitta support/resistance | Kestner 8 | C HL | NEXT | .66 / .51 |
| TR-16 | MACD 12/26/9 cross | Kestner 7 | C | LOW | .39 F, −.90 S |
| TR-17 | LUXOR | Tomasini & Jaekle 3 | HL STOP INTRA SHORT | ENGINE | Intraday FX system with stop entries |
| TR-18 | Wilder ADX/DI | Pruitt 2 | C HL SHORT | NEXT | Simple regime-gated direction |
| TR-19 | Donchian 20 + slope filter + ATR trail | Pruitt 7 | HL STOP | ENGINE | Intrabar stop entry and trailing stop |
| TR-20 | Turtle System 1 | Pruitt 3 | HL STOP META | ENGINE | Needs shadow-trade filter and stop orders |
| TR-21 | Turtle System 2 (55/20) | Pruitt 3 | HL STOP | ENGINE | Stop entries; short-exit rule looks inconsistent |
| TR-22 | Bollinger band trend follower | Pruitt 2, 3 | C | NEXT | Complete rules, close-based |
| TR-23 | Keltner channel trend follower | Pruitt 2 | C HL | LOW | Near-duplicate of TR-22 |
| TR-24 | CCI trend following | Pruitt 2 | C HL | LOW | Complete rules, no results read |
| TR-25 | MA with slope agreement + staged stops (13/65) | Pruitt 1 | C HL STOP | LOW | Illustrative "sold for $10K" system |
| TR-26 | Pivot-point sequence entry | Pruitt 1 | HL | INCOMPLETE | State machine shown as a teaching example |
| TR-27 | Momentum Surge Strategy | Pardo 3 | HL STOP SHORT | ENGINE | Stop-style intrabar trigger |
| TR-28 | Adaptive channel breakout | Ruggiero 7 | C HL STOP | INCOMPLETE | Needs the MEM spectral estimator specified |
| TR-29 | MEM cycle prediction trading | Ruggiero 7 | C | INCOMPLETE | Same estimator dependency |
| TR-30 | Runaway gap | Ruggiero 4 | HL STOP INTRA | DATA | Crypto trades 24/7: no session gaps |

### 1.2 Mean reversion and counter-trend

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| MR-01 | Volume Reversal | Kestner 8 | C V | **V1** `kestner_volume_reversal` | Best stock Sharpe (1.15), low correlation |
| MR-02 | Oscillator + 200-day regime filter | Composite (`01` §3.5) | C HL | **V1** `oscillator_regime` | Null-result candidate; our construction |
| MR-03 | Stochastic 14 slow %K 20/80 | Kestner 7 | C HL | LOW | Negative (−.23 / .01) |
| MR-04 | RSI14 35/65 reversal | Kestner 7 | C | LOW | Negative (−.57 / −.26) |
| MR-05 | MACD histogram retracement | Kestner 8 | C | LOW | Negative; author: not ready to trade |
| MR-06 | Divergence Index (trend pullback) | Kestner 8 | C | NEXT | .73 / .40; exit rule not stated |
| MR-07 | Normalized Envelope Indicator | Kestner 8 | C | INCOMPLETE | Negative, and band formula as printed has a unit problem |
| MR-08 | Multiple Entry Oscillator | Kestner 8 | C HL UNITS | LOW | Trades with the oscillator; weak |
| MR-09 | Adjusted Stochastic (and its inverse) | Kestner 8 | C HL | LOW | Very negative; inverting it is a post-hoc hypothesis |
| MR-10 | MAS: 200-day trend + %B pullback | Pruitt 3 | C | NEXT | Book's strongest mean-reversion construction |
| MR-11 | Wilder RSI 30/70 + ATR bracket | Pruitt 2 | C HL | LOW | Overlaps MR-02; author expects disappointment |
| MR-12 | RSI failure swing | Pruitt 2 | C HL | LOW | Mixed by market |
| MR-13 | Lane slow stochastic + ATR bracket | Pruitt 2 | C HL | LOW | Printed text and code disagree |
| MR-14 | CCI ±100 reversal + ATR bracket | Pruitt 2, 7 | C HL | LOW | No results read |
| MR-15 | MACD histogram pivot | Pruitt 2 | C HL | LOW | No results read |
| MR-16 | Intraday Bollinger reversion | Chan 2 | C | LOW | Book: Sharpe ≈3 gross, ≈−3 at 1 bp cost |
| MR-17 | Cross-sectional 1-day reversal | Chan 3 (Ex. 3.7, 3.8) | C UNIV SHORT | DATA | Needs a large stock universe; very cost-sensitive |
| MR-18 | OOPS gap fill | Ruggiero 4 | HL STOP INTRA | DATA | No session gaps in crypto |
| MR-19 | Key reversal day | Ruggiero 4 | HL STOP | INCOMPLETE | "Market set up" condition undefined |
| MR-20 | Mini-Russell narrow-range day trade | Pruitt 3 | HL STOP INTRA UNITS | ENGINE | Session system with scale-outs |

### 1.3 Statistical arbitrage and relative value

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| SA-01 | Cointegration pairs, z-score | Chan 3, 7; Wilmott 13 | MULTI SHORT | **V1.5** `statarb_pairs` | Data-gated |
| SA-02 | Distance-method pairs (GGR), 2σ | Aldridge 13 | MULTI SHORT UNIV | DATA | Alternative selector for SA-01 |
| SA-03 | Relative value: 100-day stretch | Kestner 9 | MULTI SHORT | ENGINE | Best RV result (.49) |
| SA-04 | Relative value: oscillators on spreads | Kestner 9 | MULTI SHORT | ENGINE | Stochastic .40, RSI .34 |
| SA-05 | Relative value: 10/40 stretch | Kestner 9 | MULTI SHORT | LOW | −.18 |
| SA-06 | Relative value: trend rules on spreads | Kestner 9 | MULTI SHORT | LOW | All negative; useful as a control |
| SA-07 | PCA factor strategy | Chan 7 (Ex. 7.4) | UNIV SHORT | LOW | Book's own test loses |

### 1.4 Intermarket, cybernetic and machine-learned

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| IM-01 | Intermarket divergence (lead-lag) | Ruggiero 1, 7 | MULTI EXT | DATA | No bond, dollar or equity-index feeds |
| IM-02 | Correlation-filtered intermarket | Ruggiero 8 | MULTI EXT | DATA | Same |
| IM-03 | Predictive-correlation filter | Ruggiero 8 | MULTI | DATA | The indicator itself is reusable (OV-09) |
| IM-04 | Intermarket + MEM confirmation | Ruggiero 7 | MULTI EXT | INCOMPLETE | Data and estimator both missing |
| IM-05 | Genetic-algorithm rule evolution | Ruggiero 20 | MULTI ML | ENGINE | Huge trial count; see §11 |
| IM-06 | Neural-network timing | Ruggiero 17–19 | MULTI ML | INCOMPLETE | Architecture and inputs not captured |
| IM-07 | Candlestick pattern recognition | Ruggiero 12–14 | HL MULTI | INCOMPLETE | One example only |
| IM-08 | Commitment of Traders / fundamentals | Ruggiero 3, 5; Pruitt 3 | EXT | INCOMPLETE | Chapters not extracted |

### 1.5 Seasonality, calendar and macro timing

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| SE-01 | Walk-forward seasonal index | Ruggiero 2 | C CAL | LOW | Excluded v1 (`01` §3.7) |
| SE-02 | Day-of-week | Ruggiero 2; Kestner 10 | C CAL | LOW | Highest data-mining risk, cheapest to test |
| SE-03 | K-data time line | Ruggiero 2 | C CAL | INCOMPLETE | Turning-point rule not specified |
| SE-04 | Day-of-month windows | Kestner 10 | C CAL | LOW | In-sample observation |
| SE-05 | Last-bar-of-month pattern | Pruitt 3 | C HL CAL STOP | LOW | Equity-index pattern |
| SE-06 | Commodity seasonals (corn, gasoline) | Ruggiero 2; Chan 7 | CAL EXT | DATA | Instruments not held |
| SE-07 | January effect | Chan 7 (Ex. 7.6) | UNIV CAL SHORT | DATA | Small-cap universe |
| SE-08 | Year-on-year same-month | Chan 7 (Ex. 7.7) | UNIV CAL SHORT | DATA | Book: effect has disappeared |
| MT-01 | Rate and price timing of equities | Kestner 10 | EXT | DATA | Needs Treasury yields |
| MT-02 | VIX score timing | Kestner 10 | EXT | DATA | Needs VIX; crypto analogue is untested |
| MT-03 | VIX band and level rules (Headley, Gross) | Kestner 10 | EXT | DATA | Third-party rules quoted by Kestner |

### 1.6 Events, options, market making

| ID | Strategy | Source | Needs | Status | Reason |
|---|---|---|---|---|---|
| EV-01 | News/earnings event arbitrage | Aldridge 12 | EXT INTRA | DATA | No news or consensus feed; latency race |
| EV-02 | Post-earnings announcement drift | Chan 2, 7 | EXT UNIV | INCOMPLETE | Named, no usable rule captured |
| OP-01 | Gamma scalping / short premium | Natenberg | OPT | DATA | No IV history |
| OP-02 | Long straddle / strangle | Natenberg | OPT | DATA | Same |
| OP-03 | Vertical spreads | Natenberg | OPT | DATA | Same |
| OP-04 | Calendar spreads | Natenberg | OPT | DATA | Same |
| OP-05 | Butterflies and risk reversals | Natenberg | OPT | DATA | Same |
| OP-06 | Protective put, collar | Natenberg | OPT | DATA | Hedge layer, not alpha |
| MM-01 | Options market making / premium business | Natenberg | OPT LOB | EXCLUDED | F-18 taker only |
| MM-02 | Avellaneda–Stoikov and related quoting | Aldridge 10 | LOB | EXCLUDED | F-18 taker only |

## 2. Trend following and momentum — detail

Notation: `C` close, `H` high, `L` low, `SMA(x,n)`, `ATR(n)`, `σ100` = standard
deviation of the last 100 one-bar price changes, `max(C, n prior)` excludes the
current bar. On crypto, price-difference measures should be read against recent price
level (BTC is not stationary in price units).

### TR-01 Channel breakout 40/20 — V1
Long when `C` is the 40-day highest close; short when lowest; exit on the opposite
20-day extreme. Evidence: F .41/.12, S .16/.06. Build rules: `01` §3.1 (long only).

### TR-02 Breakout with 2×ATR20 stop — NEXT
- **Rules:** TR-01 plus a stop two 20-day ATRs from entry, cutting losers before the
  20-day exit triggers.
- **Evidence:** F .66/.21, S .36/.15.
- **Source conflict:** the text says the stop is 2×ATR "away from the entry"; the
  digest table describes it as trailing open profit. Use the text; confirm the figure
  caption before building.
- **Adaptation:** v1 fills at next open; a close-evaluated stop is looser than a
  resting stop.

### TR-03 / TR-04 Momentum, 20 and 80 days
- **Rules:** long when `C > C[n]`; reverse (short) when `C < C[n]`.
- **Evidence:** n=20: F .53/.32, S .10/.03. n=80: F 1.01/.53, S .43/.18. Stock
  futures-style results are weak in 1999–2001.
- **Note:** TR-04 is `tsmom` with an 80-day lookback. Cheapest way to add it is as a
  third value in the `tsmom` grid, which adds one trial per timeframe.

### TR-05 Time-series momentum — V1
Long while `C > C[lookback]`, lookback 63 or 126 days. See `01` §3.3.

### TR-06 12-1 and blended momentum
Long if the 12-month return excluding the latest month is positive; or blend 1, 3, 6
and 12 month signals. Listed in INVENTORY; weighting and rebalance rules are not
given. Treat as externally sourced. Cross-sectional momentum (rank assets, long top
quartile, short bottom) is listed in the same place and needs `UNIV SHORT`.

### TR-07 Dual moving average 10/40 — V1
10-day SMA crossing 40-day SMA. F .68/.13, S .44/.13. See `01` §3.2.

### TR-08 Moving-average families
| Variant | Entry | Exit | Parameter sets | Evidence ($1M, ~15y futures) |
|---|---|---|---|---|
| Single | close crosses MA | opposite cross | 19, 39, 100, 200 | 200: +$487,626, PF 1.13; 19: −$922,061 |
| Dual | fast crosses slow | opposite | 9/19, 19/49, 49/99 | 49/99: +$996,693, PF 1.24 |
| Triple | short and mid above long, short crosses above mid | short below mid, or $3,000/point-value stop | 9/19/49 … 49/199/399 | ≈+$1.12M, PF ≈2.0 |
| Donchian | N-day extreme | N/2-day extreme, or $3,000 stop | 20/10, 40/20, 100/50 | positive; table not captured |

Fixed-dollar stops must be re-expressed as percent or ATR multiples on BTC.
Ruggiero's warning applies: the three best MA pairs for D-Mark 1975–89 all lost in
1990–96.

### TR-09 Kestner moving-average system — NEXT
- **Sub-system (n = 20, 80):** long when `C > SMA(H,n)` and the average is rising;
  short when `C < SMA(L,n)` and falling. The text sets the rising/falling lag equal to
  n, but its chart example compares with the prior day. **Decide and record.**
- **Entry:** only when the 20 and 80 sub-systems agree.
- **Exit:** long exits on `C < SMA(L,80)`; short on `C > SMA(H,80)`.
- **Evidence:** F .95/.43 (11 of 12 years), S .44/.18.

### TR-10 Moving Average Confluence — NEXT
- **MACS:** 20 pairs `SMA(n)` vs `SMA(4n)`, n = 1…20; add 5 for each pair with short
  above long (range 0–100).
- **Entry:** long at MACS ≥ 60, short at ≤ 40. Stop-and-reverse.
- **Evidence:** F .87/.18, S .51/.19.
- **Author's untested ideas:** enter on 25/75 with a neutral zone, or exit on 50. Each
  is a separate trial.

### TR-11 New Volatility Breakout — NEXT
- **Entry:** for x = 5…20, buy if `C − C[x] > num·√x·σ100`, sell if below the negative.
  When signals conflict, the longer x wins.
- **Exit:** trail 2×σ100 from the best price in the trade.
- **Parameters:** num 1.0 chosen (tested 1.0, 1.5, 2.0).
- **Evidence (19 futures):** num 1.0 with stop: Sharpe .74, K .42, $8.74M, all 12
  years profitable, win rate 35–40%, correlation .63 to breakout.
- **Sizing in book:** $10,000/σ100 per contract, scaled to optimal volatility and
  halved to $375/σ100. We use `01` §4.8 sizing instead.
- **Selection bias:** num was picked on the test sample.

### TR-12 One-day volatility breakout
Long if today's price change exceeds 2×σ100; mirror short; reverse only.
F .02/−.09, S .24/.07.

### TR-13 Second Order Breakout
- **Statistic:** the largest lookback (up to 80 days) for which today's close is the
  highest (positive) or lowest (negative) close.
- **Entry:** long when the statistic is its own 40-day high and above 20; short when a
  40-day low and below −20.
- **Exit:** not captured. F .21/.07, S .16/.04.

### TR-14 Three in a Row
Long if `C > C[5] > C[10] > C[15]` (days); short mirrored. Exit not stated.
F .55/.26, S .55/.17.

### TR-15 Saitta support and resistance — NEXT
- **Phase:** positive once price rises above `SMA(H,20)`; negative once below
  `SMA(L,20)`.
- **Levels:** at the start of an uptrend the prior downtrend's lowest close is a
  bottom; at the start of a downtrend the prior uptrend's highest close is a top.
- **Entry:** long on a close above the last top; short below the last bottom.
- **Evidence:** F .66/.30, S .51/.19.

### TR-16 MACD cross
MACD(12,26), signal EMA 9; buy cross above, sell cross below. F .39/.18, S −.90/−.45.
The app's existing `macd` strategy is a relative of this.

### TR-17 LUXOR — ENGINE
- **Market:** GBP/USD 30-minute, Oct 2002 – Jul 2008, $30 per round turn.
- **Setup:** fast SMA crosses above slow SMA. Place a buy stop one point above that
  bar's high, valid while fast > slow and close is below `high + 5 points`. Mirror short.
- **Time filter:** entries only 09:30–13:30 GMT (F-20).
- **Exits:** 0.3% stop, 0.8% trailing stop, 1.9% profit target (target judged barely
  useful).
- **Parameters:** fast 1, slow 44 after optimization (initial 3/30). WFA runs show
  drift (3/21, 1/39, 1/21).
- **Evidence:** about $116k with stop, $127k adding the trail; drawdown $18.9k → $10.3k.
  All exit levels and the window were chosen in sample.
- **Needs:** stop-limit entries, intrabar exits, 30m bars (v1 uses 1h/4h/1d), short leg.

### TR-18 Wilder ADX/DI — NEXT
ADX(14) > 35: long if +DI > −DI, short if −DI > +DI. When ADX < 35, exit long on a
close below the lowest close of the prior 3 bars (mirror short). Parameters: 14, 35, 3.

### TR-19 Donchian with slope filter — ENGINE
Buy stop at the 20-bar highest high when the 14-bar regression slope of closes is
positive (mirror short). Stop 3×ATR10; once open profit reaches 5×ATR10, trail
2×ATR10 from the best level.

### TR-20 Turtle System 1 — ENGINE
20-day breakout; exit on 10-day opposite breakout or a 2%-of-capital stop, whichever
is closer. Skip the entry if the previous (real or simulated) trade won. Unit sizing
from N (ATR) and pyramiding are not captured.

### TR-21 Turtle System 2 — ENGINE
Buy stop above the 55-day high, short below the 55-day low. Long exit: the higher of
the 20-day low and entry − 2% of initial capital. **Short exit as printed uses the
10-day high**, which is asymmetric with the long side; verify. No last-trade filter.
**Evidence (S1 filtered + S2 together):** $587,797, PF 1.15, Sharpe .13, 33% winners,
4,048 trades.

### TR-22 Bollinger trend follower — NEXT
Buy on a close crossing above `SMA(C,60) + 2σ`; short below the lower band; exit on a
cross of the 60-bar average. Pruitt's variants: MA 20/50/200 with a dollar stop.
**TR-22b walk-forward case:** [length, σ multiple, dollar stop] re-optimized yearly;
OOS 2010 +$35k, 2011 −$57k, cumulative ≈+$45k with ≈$90k drawdown. Parameters drift
badly.

### TR-23 Keltner trend follower
Centre `SMA(TP,60)`, `TP=(H+L+C)/3`; bands ±2×ATR(60). Same entry and exit pattern as
TR-22.

### TR-24 CCI trend following
`m = SMA(CCI(20), 9)`. Long if m stayed above 100 for 3 bars; short if below −100 for
3 bars. Target 5×ATR, stop 3×ATR, evaluated on the close.

### TR-25 13/65 moving average with staged stops
Long when SMA13 > SMA65 and both rise (next open). Initial stop: 13-day low. Move to
breakeven after $700 profit. Then use the highest of breakeven, initial stop and the
23-day low. Mirror short.

### TR-26 Pivot-point sequence
Pivot high, then a 2% pullback, then a higher pivot high, then a further pullback and
breakout. Only partly captured.

### TR-27 Momentum Surge Strategy
Long on a rally of 55% of the 3-day average daily range from the prior close; short on
a fall of 75%; exit on the opposite signal. Pardo uses it to illustrate the process:
"modestly profitable".

### TR-28 Adaptive channel breakout
Channel length = current dominant cycle (MEM; window 30, 6 poles). Stop entry at the
cycle-length extreme. D-Mark $99k / 94 trades; Yen $162k; Swiss franc $131k (1980–96,
$50 costs). Blocked on a specified, tested cycle estimator.

### TR-29 MEM prediction trading
Enter long when `pred > pred[2]` and `pred[4] > pred[2]`; exit after a quarter of the
dominant cycle. Weekly D-Mark: window 24, 12 poles, lookahead 4; $75.6k, 255 trades.
Author: works only in cycle mode, so it requires OV-10.

### TR-30 Runaway gap
If the open is above yesterday's high, buy stop at open + k×ATR(3); mirror short; exit
at the close. S&P 500 1982–96: $80k, 384 trades; $86k with a 5-day-down filter.

## 3. Mean reversion and counter-trend — detail

### MR-01 Volume Reversal — V1
5-day move larger than 100-day σ of price changes, with 5-day average volume below 75%
of the 5-day average starting 10 days earlier; fade it; exit on day 5. S 1.15/.49,
9 of 12 years, correlation −.20 to breakout. Futures result not quoted here. See `01` §3.4.

### MR-02 Oscillator with regime filter — V1
Our composite, described in `01` §3.5. It is **not** a book system.

### MR-03 / MR-04 Standard oscillators
- Stochastic: long when 14 slow %K rises back above 20; short when it falls below 80.
  F −.23, S .01.
- RSI: long when RSI14 < 35; short when > 65; reverse only. F −.57, S −.26.
- Both are about −.84 correlated with breakout: largely the other side of trend.
- Both turn positive on relative-value spreads (SA-04).

### MR-05 MACD histogram retracement
Long after the histogram goes below −½σ (of its 20-day values) and retraces 25% of the
trough; mirror short. F −.23, S −.48.

### MR-06 Divergence Index — NEXT
`DI = mom10 × mom40 / σ40²`, σ40 of price changes. Long if DI < −10 and mom40 > 0;
short if DI < −10 and mom40 < 0. DI > 150 suggested as exhaustion (untested idea).
**Exit not stated.** F .73/.26, S .40/.15.

### MR-07 Normalized Envelope Indicator
`NEI = (C − SMA50)/σ50`. Rank the last 50 values; bands = SMA50 plus the 10th and 40th
ranked values. Fade a cross back inside. As printed, a unitless value is added to a
price; it probably needs rescaling by σ. F −.45, S −.38.

### MR-08 Multiple Entry Oscillator
20-day slow %K. Long 1/2/3 units above 55/70/85; short 1/2/3 units below 45/30/15.
Despite the family name it follows strength. F .34, S −.39.

### MR-09 Adjusted Stochastic
`AS = (slow%K14 − 50) × range14/range100 + 50`. Long on a dip below 35 and recovery;
short on a rise above 65 and fall back. F −1.08, S −.97. The inverse is the author's
suggestion; it would be a new, post-hoc hypothesis and needs its own trial entry and
rationale (F-01).

### MR-10 MAS band pullback — NEXT
- `%B` over 5 days; `m = SMA(%B, 3)`.
- Long next open if `C > SMA200` and `m < 0.25`. Short if `C < SMA200` and `m > 0.75`.
- Exit long on close if `%B > 0.75` or `C < entry − $2,000/point value`. Short mirror
  (`%B < 0.25`).
- Book runs it on stock indices. The dollar stop must become percent or ATR.
- F-22 fit: a second counter-trend module with complete rules.

### MR-11 RSI 30/70 with ATR bracket
Long RSI14 < 30, short > 70, at the close. Target 3×ATR10, stop 1×ATR10.

### MR-12 RSI failure swing
RSI pivot high ≥ 70 → pivot low → lower pivot high → RSI breaks that pivot low: short.
Reset on RSI < 30 or a higher RSI high. ATR bracket as MR-11. 39–55 trades per market:
KC +$11k, CC +$19k, C +$6k; ES −$20k, CT −$21k, DX −$23k. Long mirror is not given in
the captured text.

### MR-13 Lane slow stochastic
Buy when slow %K crosses above slow %D with %D < 20; short on the opposite cross with
%D > 80; bracket as MR-11. The printed description box states the buy as a downward
cross above 80; the flowchart direction and code support the version here.

### MR-14 CCI reversal
Buy when CCI(20) crosses above −100; short when it crosses below +100; bracket as MR-11.

### MR-15 MACD histogram pivot
Buy on a 5-bar pivot low of the MACD histogram below zero; short on a pivot high above
zero. Target 3×ATR, stop 1×ATR.

### MR-16 Intraday Bollinger reversion
On 5-minute ES: fade ±2σ, exit within ±1σ. Chan's example of costs destroying an edge.
Worth keeping as a cost-model sanity test rather than a strategy.

### MR-17 Cross-sectional one-day reversal
Buy yesterday's worst stocks, short the best (Khandani–Lo). 2006: Sharpe .25 gross,
−3.19 at 5 bp; trading at the open: 4.43 gross, .78 net.

### MR-18 / MR-19 Gap fill and key reversal
- OOPS: open above yesterday's high → sell stop at that high (mirror); exit at close;
  $600 stop said to matter a great deal.
- Key reversal: new low but close above prior close → buy stop at yesterday's high,
  only in a suitably stretched market.

### MR-20 Narrow-range day trade
If yesterday's true range is below its 10-day average, trade tomorrow in the direction
of yesterday's close change with a stop at open ± 0.2×average range, two units; scale
one out on a 4-point move; breakeven or close for the second.

## 4. Statistical arbitrage and relative value — detail

### SA-01 Cointegration pairs — V1.5
Chan's example (GLD/GDX): hedge ratio by regression on a 252-day training set, enter
at |z| ≥ 2, exit at |z| ≤ 1. Our spec (`01` §3.6) uses an ADF and half-life screen and
exits at 0.5. A crypto pair version needs a second symbol and shorting.

### SA-02 Distance-method pairs
Choose pairs minimizing `Σ(ΔS)²`; trade when the spread leaves `mean ± 2σ`; close on
reversion, stop if it widens. At least 500 daily observations recommended, 90%
confidence. Cited result: Sharpe above 4, 1967–97 US equities. Do not expect it now.

### SA-03 – SA-06 Kestner relative value (30 spread markets, 1990–2001, gross)
Universe: yield-curve and swap spreads, commodity and index log ratios, 15 stock
pairs, equity-versus-commodity ratios, volatility. Size: $10,000/σ100.

| ID | Rule | Sharpe |
|---|---|---|
| SA-03 | `s = (C − SMA100)/σ100`; long s < −2.5, short s > 2.5, flat at 0 | .49 |
| SA-04a | Stochastic: long on recovery above 20, short on fall below 80 | .40 |
| SA-04b | RSI14: long < 35, short > 65 | .34 |
| SA-05 | `s = (SMA10 − SMA40)/σ100`; long < −2, short > 2, flat at 0 | −.18 |
| SA-06 | 10/40 MA; 40/20 breakout; 80-day momentum | −.10; −.42; −.92 |

Sector note from the text: credit and index spreads trend more; others are mixed.
The Kestner digest says this chapter has no backtests. That is wrong (§12).

### SA-07 PCA factor strategy
252-day window, 5 principal components, long the 50 highest and short the 50 lowest
expected next-day returns (S&P 600). Chan reports a negative return.

## 5. Intermarket, cybernetic and machine-learned — detail

- **IM-01:** long S&P when T-bonds trend up and S&P down; short on the reverse. Crude:
  long when the dollar index is below its 40-day MA, short above.
- **IM-02:** the crude/dollar rule only while 40-day correlation < −0.5: PF 2.07 → 3.07,
  trades 167 → 55. Monday-long S&P when T-bonds are above their 26-day MA: PF 1.57;
  with Friday bond close > open 1.86; with 20-day correlation > .40, 2.01.
- **IM-03:** take the Monday trade only when the 35-day *predictive* correlation is
  positive: PF 3.75, 88 trades, 66% winners.
- **IM-04:** buy when both MEM predictions are positive and both price-minus-MA
  oscillators negative (lengths 20/30, window 30, 6 poles, lookahead 6); PF 8.02 on 54
  trades, long side 93% winners. A figure this high on this few trades is what the
  DSR and trade-count gates exist to question.
- **IM-05:** three-gene chromosomes drawn from momentum, EMA and stochastic templates
  over three series; example exit `low − 5×ATR` after 4 bars. Developed 1986–94,
  tested 1995–96.
- **IM-06 / IM-07 / IM-08:** neural network on intermarket features; dark-cloud pattern
  with RSI and correlation filter (31% → 75% winners); COT positioning ("trade only
  with commercials' net side"). All need source extraction first.

**Possible crypto analogues** (my suggestion, not from the books): ETH or total-market
series for IM-01/02; funding rate or open interest in place of COT. Each is a new
hypothesis requiring F-01 rationale.

## 6. Seasonality, calendar and macro timing — detail

- **SE-01:** for each day of year, forward N-day return × fraction positive, scaled to
  [−1, 1], updated walk-forward. S&P: long when < −0.20 and price below 10-day MA, hold
  5 days. T-bonds: 8-year window, hold 6, 6-period momentum negative.
- **SE-02:** S&P 1983–96: Monday and Wednesday carried the return, Friday was
  negative. Kestner, a different period, finds Monday much worse than Friday. The two
  disagree, which argues for instability.
- **SE-03:** cumulative average price change by weekday and month; buy troughs, sell
  peaks.
- **SE-04:** long calendar days 1–5 and 27–31, optionally 12–18. $100 from 1990: $454
  and $758 against $419 buy-and-hold.
- **SE-05:** on the first trading day of a month, fade a prior-day move beyond ±0.2%
  confirmed by today's candle; exit at the open of day 5 or a dollar stop.
- **SE-06:** corn short 21 June–1 Nov, flipping long if unprofitable after 21 July;
  long gasoline futures close of 13 April to 25 April (Chan: profitable every year from
  1995 to his writing).
- **SE-07 / SE-08:** January loser reversal in small caps; same-month-last-year winners.
- **Seasonal acceptance criteria (Ruggiero):** beats the average-day bias; not one
  dominant trade; enough cases (57–58% on hundreds, 80% on ten); fundamental sense.
- **MT-01:** monthly S&P long/cash, 1970–2001. Best: long when the 10-year yield is
  below its 3-month average (14.1% a year vs 11.9% buy-and-hold). A combined rate and
  price filter earned 12.8% while invested 38% of the time. Best of 25 variants, so
  heavily selected.
- **MT-02:** `score = (VIX − SMA120)/σ120(ΔVIX)`; long above +2, cash below −2; in the
  market 53% of the time, 1990–2001. Thresholds derived from the same sample.
- **MT-03:** Headley: five days after VIX drops back below its 21-day 2σ upper band,
  long if S&P 100 is above its 10-day MA. Gross: long when VIX crosses above 30, cash
  below 20.

## 7. Events, options, market making — detail

- **EV-01:** regress market-adjusted return on surprise (`R = α + βX`); trade the
  unabsorbed move in corporate, industry or macro news.
- **EV-02:** hold in the direction of an earnings surprise for weeks.
- **OP-01:** sell premium when implied volatility exceeds expected realized; delta
  hedge. **OP-02:** buy straddles or strangles when IV is at a low percentile ahead of
  an event. **OP-03:** debit or credit verticals for a directional view with bounded
  loss. **OP-04:** trade near against far expiry on term structure. **OP-05:**
  butterflies for pinning; risk reversals for skew. **OP-06:** protective put or collar
  on a long book. None has thresholds precise enough to code as written.
- **MM-01 / MM-02:** quoting with inventory control (Garman, Stoll, Ho–Stoll,
  Avellaneda–Stoikov). Excluded by F-18; the cost decomposition still informs slippage
  modelling. Aldridge's other high-frequency microstructure chapters (10–11) fall under
  the same exclusion and are not catalogued individually.

## 8. Exits, filters and overlays (components, not strategies)

Each variant applied to a strategy is a **new trial** in the ledger.

| ID | Component | Source | Content | Evidence / status |
|---|---|---|---|---|
| EX-01 | Fixed ATR stop | Kestner 8 | 2×ATR20 | Helps (see TR-02) |
| EX-02 | Profit target on breakout | Kestner 8 | 3×ATR20, no re-entry for 5 days | Hurts: F .41 → .24 |
| EX-03 | Pyramiding | Kestner 8 | add a unit per new 40-day extreme | Hurts: F .41 → .16 |
| EX-04 | ATR bracket | Pruitt 2 | 1× stop, 3× target; author also notes trend systems want a wider stop than target | Used by MR-11–15 |
| EX-05 | Two-stage ATR trail | Pruitt 7 | 3× stop, trail 2× after 5× | Used by TR-19 |
| EX-06 | Stops from adverse excursion | Ruggiero 9; Tomasini 3 | place stop where few eventual winners are lost | D-Mark: DD −$22k → −$10k; in-sample unless done inside WFA |
| EX-07 | Bar-N stop / breakeven | Ruggiero 9 | $500 or breakeven on day 5 | DD cut over 50% |
| EX-08 | Other exits | Ruggiero 15 | N-bar extreme, fixed money, trailing, parabolic, shrinking range stop, first profitable open, divergence | Library items |
| FL-01 | Recent-extreme filter | Kestner 8 | longs only if the 40-day high is newer than the 40-day low | Tested |
| FL-02 | Range expansion filter | Kestner 8 | 10-day range exceeds the one starting 20 days ago | Tested |
| FL-03 | Overlap trend statistic | Kestner 8 | share of past 100 bars whose range holds today's close; take breakouts below .15 | F .41 → .52, S .16 → .22 |
| FL-04 | ADX / VHF filter | Kestner 6; Pruitt | the two behave nearly identically | Judge against unfiltered baseline |
| FL-05 | Time-of-day filter | Tomasini 3 | F-20 | Needs intraday focus |
| FL-06 | Last-trade-was-loser filter | Pruitt 3 | Turtle rule; suits frequent systems | Needs shadow trades |
| OV-09 | Predictive correlation | Ruggiero 8 | correlation of lagged indicator with later change | Reusable indicator |
| OV-10 | Cycle phase mode | Ruggiero 7 | phase-rate ratio < .67 trend, > 1.33 consolidation | Needs MEM |
| OV-11 | Seasonal volatility, trend, failure detection | Ruggiero 2 | day-of-year volatility and ADX; 15-day expected-vs-actual correlation | With SE work |
| OV-12 | Equity-curve feedback | Ruggiero 10 | trade only the side whose simulated equity is rising (130/150) or above its MA; switch between systems | D-Mark PF 1.57 → 2.53, trades halved. Needs META |
| OV-13 | Online re-optimization of cycle channel | Ruggiero 7 | adaptive parameters | Covered by F-25 WFA |

## 9. Portfolio and money management

| ID | Item | Source | Where it lives |
|---|---|---|---|
| PF-01 | Trend + counter-trend mix | Tomasini 8; Pruitt 3 | F-22; v1 has both types |
| PF-02 | Same system across markets and timescales | Tomasini 8; Ruggiero | Later: portfolio layer (F-21) |
| PF-03 | Kelly-weighted multi-strategy portfolio | Chan 6; Aldridge 14 | Later |
| PF-04 | Correlation drift monitoring | Tomasini 8 | F-23 |
| PS-01 | Fixed fractional, half-Kelly, drawdown ceiling | F-12, F-13, F-07 | `01` §4.8 |
| PS-02 | Volatility-based units | Kestner 12; Turtle | Later alternative to PS-01 |
| PS-03 | Fixed size, optimal f, profit-risk, martingale, anti-martingale | Tomasini 7 | Comparison only; martingale conflicts with F-13 |
| PS-04 | GA money-management search | Ruggiero 20 | Not planned |

Methodology-only sources (no strategies of their own): **Pardo** (apart from TR-27),
**Wilmott**. Their content is in the validation pipeline (`01` §4).

## 10. Suggested order if more are built

Not a scope change; for your decision.

| Wave | IDs | What it unlocks | Engine work |
|---|---|---|---|
| v1 | TR-01, TR-05, TR-07, MR-01, MR-02 | as specified | as specified |
| 2 | TR-04, TR-09, TR-10, MR-10 | two more trend forms, one complete counter-trend | none beyond v1 close-based logic |
| 3 | TR-02, TR-11, TR-18, MR-06, TR-15, TR-22 | exits and regime-gated entries | close-evaluated trailing state |
| 4 | TR-19, TR-20, TR-21, TR-17 | order-level fidelity | stop orders, intrabar fills, shadow trades |
| 5 | SA-01, SA-03, SA-04 | market-neutral ballast (F-24) | second series, short leg |
| gated | IM, SE, MT, EV, OP | per data availability | new feeds |

## 11. What building more of these costs statistically

The Deflated Sharpe gate counts every distinct strategy/timeframe/parameter
combination tried on a symbol (`00` ledger). The hurdle grows with that count, in
units of the spread of trial Sharpes:

| Trials N | Expected best-by-luck (× σ of trial Sharpes) |
|---|---|
| 25 | ≈2.0 |
| 100 | ≈2.5 |
| 500 | ≈3.1 |

The v1 grids are about 60 combinations per timeframe, about 180 if all run on 1h, 4h
and 1d. Running this whole catalogue on BTC would raise the bar for every strategy,
including the v1 five. Therefore:

1. Writing a strategy down here costs nothing; **running** it does.
2. Add strategies in small, pre-registered waves with a stated rationale (F-01).
3. Prefer the book's default parameters with narrow or no grids.
4. Variants from §8 and inversions such as MR-09 count as trials.

## 12. Known gaps and corrections

**Digest errors or omissions found while writing this**

| Digest | Finding |
|---|---|
| Kestner | Says chapter 9 has no backtests; it has seven rules on 30 spread markets (SA-03–06). Chapter 10 has tested timing rules (SE-04, MT-01–03), not only ideas |
| Kestner | 2×ATR stop described as trailing; text says measured from entry |
| Pruitt | Omits Boxes 1.3, 1.7, 2.6–2.9, 3.2, 3.5, 3.6 (TR-21–26, MR-15, MR-20, SE-05); Turtle System 2 is available |
| Chan | Calls the book methodological; examples 3.6–3.8, 7.4, 7.6, 7.7 and a gasoline seasonal are concrete |

The digests themselves have not been edited.

**Still unread or unspecified**

- Ruggiero chapters 3, 5, 12–14, 17–19: not extracted.
- Pruitt chapters after 3: only the digest's code samples; searches found no further
  boxed system descriptions.
- INVENTORY lists Williams %R, KDJ, stochastic-RSI and parabolic-SAR entries; I found
  no complete rules for them, so they have no catalogue entry.
- Natenberg: needs OCR of the scan.
- Missing exit rules: TR-13, TR-14, MR-06.
- Ambiguities to settle before coding: TR-02 stop anchor, TR-09 slope lag, TR-21 short
  exit, MR-07 band units, MR-13 direction.

## 13. Template for promoting an entry into the build

Before an entry moves to `01` §3: rationale (F-01) · exact rules including exit and
every ambiguity resolved · parameters in days with narrow ranges · long-only variant
stated as an adaptation · fixed-dollar and price-difference quantities converted ·
`dof_used` and window plan (`01` §4.0) · engine capabilities · pre-registered
expectation, including "expected to fail" where that is the point.
