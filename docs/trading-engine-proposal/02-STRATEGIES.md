# 02 — Strategies to Implement

Which strategies we build, ranked by evidence, with venue fit (US / India / Crypto) and the book
citation behind each. Source of truth: `knowledge/strategies/INVENTORY.md` + the 9 digests in
`knowledge/books/`. This is the **proposal** of what to implement, in build order.

> **F-28 reminder:** every figure below is a *prior from 1994–2016 books*, not an expectation.
> We implement the *rule*, then re-test on your current data (Binance 1-min, NSE index daily,
> Zerodha 1-min, **NSE derivatives (futures + options) once procured**) before it earns a place
> in the book. **v1 venues = Binance + NSE (equities + derivatives); US = v2.**
>
> **Note:** `CryptoTAEngine` *already* has `rsi`, `macd`, `bollinger` (in `app/strategies/`
> `STRATEGY_REGISTRY`). S3 below therefore mostly means **wiring those existing strategies through
> the FIRM_RULES gates + costs + sizing** — plus adding the missing trend/vol-reversal/stat-arb
> classes.

---

## 0. Selection criteria (how the ranking works)

Each strategy class is scored on four axes (from `INVENTORY.md`):

- **Edge persistence** — does the edge have a durable economic/behavioral source, or is it a
  data artifact?
- **Book support** — how many independent books describe it with a concrete rule?
- **Feasibility** — can we implement + backtest it with the data in `market_data_dev1` and a
  taker (not maker) execution model?
- **Venue fit** — US / India / Crypto applicability.

**Taker-only constraint (F-18):** anything that *requires* market-making to work (Aldridge's
core HFT decoder content, latency/queue-position edges) is **excluded**. We cross the spread;
we don't quote it.

---

## 1. The proposed stack (build order)

| # | Strategy | Type | Primary venues (v1) | Books | Verdict |
|---|---|---|---|---|---|
| **S1** | **Trend / Time-Series-Momentum** (MA cross, Donchian/channel breakout, TSMOM) | Trend | **Binance (BTC/ETH)**, **NSE index + derivatives**; US=v2 | Kestner, Ruggiero, Pruitt, Tomásini&Jaekle, Chan | **Build first.** Strongest, most-replicated edge. Kestner's own 40/20 channel + 10/40 MA baselines beat most "new" techniques. Data is ready (Binance 1-min + NSE daily/derivatives). |
| **S2** | **Volume Reversal** (fade large 5-day moves on <75% relative volume, fixed 5-day exit) | Mean-reversion / contrarian | Crypto, India equities | **Kestner Ch.8** (the book's "gem") | **Build second.** Only *non-price* signal in the corpus; Sharpe 1.15, K 0.49, 9/12 yrs, **−0.20 correlation to breakouts** → the best diversifier. |
| **S3** | **Mean-reversion oscillators** (RSI / Stochastic / Bollinger band fade) | Mean-reversion | Crypto, India | Kestner, Ruggiero, Pruitt, Natenberg (vol context) | **Build third, with a warning.** Kestner's own test: *most oscillator systems lost money in one or both asset classes.* We implement the *rule* but expect weak/negative raw edge; value is as a counter-trend offset to S1. |
| **S4** | **Statistical arbitrage / cointegration** (Engle–Granger / Johansen, z-score pairs & baskets) | Market-neutral | India (NSE pairs), Crypto (correlated pairs) | Chan, Ruggiero, López de Prado (eval) | **Build fourth.** Needs a *universe* of correlated instruments (NSE equity pairs, crypto pairs). Data present (Zerodha 1-min, NSE). Market-neutral ballast (F-26). |
 **S5** | **Seasonality / time-of-day & day-of-week** filters | Calendar | India (intraday), Crypto (24/7) | Pruitt, Ruggiero, Kestner (time filters) | **Build fifth (optional).** Cheap to implement as a *filter layer* on S1–S4 rather than a standalone strategy. Strong in NSE intraday (open/close effects), weaker in 24/7 crypto. |
| **S6** | **Options desk** (vol targeting, spread construction, Greeks-aware) | Derivatives | **NSE F&O (futures + options)**, Binance options | Natenberg, Pruitt, Wilmott | **Build sixth.** Options/vol data **can be procured** (your call) via `CryptoMarketData`; it's not in `market_data_dev1` yet, so S6 is data-gated, not strategy-gated. Natenberg's PDF is a scan (no OCR) — verify figures against the PDF before relying on them (see README caveats). |
| **S7** | **Portfolio layer** (diversification, vol-target, correlation-drift, Kelly sizing) | Meta / risk | All | Wilmott (Kelly), Kestner (sizing), López de Prado (eval), Chan (portfolio) | **Always-on.** Not a "strategy" but the *envelope* every above strategy runs inside. Half-Kelly + 1% cap + leverage-halving (F-12/F-13). |

**Build order: S1 → S2 → S3 → S4 → (S5) → S6, with S7 wrapping everything.** This matches the
`INVENTORY.md` stack and the data we actually have.

---

## 2. S1 — Trend / Time-Series-Momentum (build first)

**Rule (concrete, from Kestner + Ruggiero + Pruitt):**
- **Channel breakout (Donchian):** long when close breaks the highest high of the last *N* bars
  (Kestner baseline **40-day** channel), exit on the opposite *N/2* channel or a stop.
- **MA cross (Kestner 10/40):** long when fast MA (10) > slow MA (40), short/flat otherwise.
- **TSMOM (time-series momentum):** position sign = sign of the trailing *k*-bar return
  (Ruggiero / Moser-Antoniou style), *k* ∈ {21, 63, 126, 252}.
- **Time filter (Kestner Ch.4/8):** trade only when the longer-trend regime agrees (avoid
  fighting the macro trend).

**Why first:**
- Most-replicated edge in the corpus; Kestner says the *plain* baselines beat most of his 11
  "new" techniques (Ch.4).
- Works on the data we have now (BTCUSDT 1-min, Nifty 50 daily).
- Simple → few degrees of freedom → passes **F-04 (DoF < 10%)** easily.

**Parameters to sweep (guarded by F-04):** N ∈ {20,40,55,90}, MA fast/slow ∈ {10/40, 20/60},
TSMOM k ∈ {21,63,126,252}.

**Venue fit:** Crypto (continuous, 24/7 — best for trend), NSE index daily (clean trend in
Nifty 50), US (not in DB yet — data dependency).

**Book citations:** Kestner Ch.4 & Ch.8; Ruggiero (TSMOM); Pruitt (trend filters); Tomásini &
Jaekle (system discipline); Chan (trend in quantitative context).

---

## 3. S2 — Volume Reversal (build second, the diversifier)

**Rule (Kestner Ch.8, verbatim logic):**
- On a **large 5-day move** (close-to-close over 5 bars beyond a threshold, e.g. > ~2× the 5-day
  ATR or a z-score of the 5-day return),
- **and** the move happened on **< 75% of relative volume** (volume below its recent average —
  i.e. an *exhausted* move),
- → **fade it** (take the opposite position),
- **fixed 5-bar exit** (no discretionary holds).

**Why second (and why it's the gem):**
- Kestner's **Sharpe 1.15, K-ratio 0.49, profitable 9/12 years**, and critically
  **−0.20 correlation to the breakout system** — it earns its keep by *not* being a trend
  strategy. It is the **only non-price signal** in the whole corpus.
- Low parameter count (threshold + volume ratio + 5-day exit) → passes F-04.

**Parameters:** move z-threshold, relative-volume cutoff (0.75), exit horizon (5).

**Venue fit:** India equities (Zerodha 1-min + NSE daily), Crypto (BTC/ETH 1-min → resample to
daily). Weaker in a pure 24/7 trending crypto regime, strong in mean-reverting equities.

**Book citation:** **Kestner Ch.8** (primary). Supporting: Pruitt (volume as a filter),
Ruggiero (reversal).

---

## 4. S3 — Mean-reversion oscillators (build third — with caution)

**Rule:**
- **RSI(14) < 30** → long (fade the dip); **> 70** → short; exit at 50 or on a stop.
- **Stochastic %K/%D** cross in the 20/80 zones.
- **Bollinger(20,2)** close below lower band → long; above upper → short; exit at middle band.

**⚠ The honest caveat (Kestner, Ch.4 & p.222):**
> Kestner's own backtest: **most oscillator systems (RSI, Stochastics, MACD, MEOS, Adjusted
> Stochastic) lost money in one or both asset classes.** He calls Adjusted Stochastic *"so bad
> I'd consider using the exact opposite of the rules"* and reports MEOS **lost ~$21M** in stocks.

**So we implement the rule, but:**
- We do **not** expect a standalone positive edge.
- Its value is as a **counter-trend offset** to S1 (diversification), and as a **mean-reversion
  signal inside the S4 stat-arb basket** (z-score reversion is the rigorous version of this).
- We will *measure* it, and if it fails the gates (F-17 profit-factor > 1, F-05 WFE) it is
  **retired** — that is the system working as designed.

**Venue fit:** Crypto, India. (Oscillators are range-bound-market tools; they underperform in
strong trends — which is exactly when S1 works.)

**Book citations:** Kestner Ch.4 (the negative result), Ruggiero, Pruitt, Natenberg (vol
context for band width).

---

## 5. S4 — Statistical arbitrage / cointegration (build fourth)

**Rule:**
- Build a **universe** of correlated instruments (NSE equity pairs / sectors; crypto pairs).
- **Engle–Granger** (2-leg) / **Johansen** (multi-leg) cointegration test on log-prices.
- Trade the **z-score** of the spread: open at |z| > 2, close at z = 0 (or |z| > 3 stop).
- **Hedge ratio** from the cointegration regression (not 1:1).

**Why fourth:**
- Needs a *universe* + a longer history → more data + more compute than S1–S3.
- **Market-neutral** → the ballast the portfolio needs (F-26).
- The *rigorous* version of S3 (z-score reversion with a cointegration filter instead of an
  oscillator).

**Data:** NSE equities (Zerodha 1-min, NSE daily) + crypto pairs. **US pairs = data dependency**
(no US equities in DB yet).

**Caveats (F-04, F-28):** cointegration is **very** overfit-prone (many pairs × many lookbacks =
huge DoF). We will apply the **DoF < 10% gate** and **snooping bias** control (López de Prado
Ch.13; Chan Ch.9) — i.e. pre-register the pair selection, test on out-of-sample, and use
multiple-testing correction.

**Book citations:** Chan (pairs + biases), Ruggiero, López de Prado (evaluation/optimization +
DoF + multiple testing).

---

## 6. S5 — Seasonality / calendar filters (build fifth, optional)

**Rule:**
- **Intraday (NSE):** open/close auction effects, time-of-day filters (Kestner time filters;
  Pruitt). E.g. avoid the first 15 min, or bias toward the close.
- **Day-of-week / month-end:** test for day-of-week and month-end effects in NSE + crypto.

**Why fifth / optional:**
- Cheap to implement as a **filter layer** on S1–S4 (gate entries by time-of-day) rather than a
  standalone P&L engine.
- Strong candidate for **NSE intraday** (real open/close structure), weaker in 24/7 crypto.
- Highest **snooping risk** of the set (many calendar hypotheses) → apply F-10 (bias screen)
  and F-04 (DoF) strictly.

**Book citations:** Kestner (time filters), Pruitt (seasonality), Ruggiero.

---

## 7. S6 — Options desk (build sixth, later — data dependency)

**Rule (high level, from Natenberg + Pruitt + Wilmott):**
- **Vol targeting** using realized vs. implied (where available).
- **Spread construction** (debit/credit verticals, straddles/strangles) with **Greeks-aware**
  sizing (delta-hedge to market-neutral where the venue allows).
- **Regime filters:** only take premium in high-VIX / low-VIX regimes per the edge.

**⚠ Data dependency:** the probe found **no options table** in `market_data_dev1` (only
`nse_fo_daily` — F&O *daily* prices, not a full options chain / implied vol). So S6 is **blocked
on data** until options/implied-vol data is ingested. We will **design** it (Greeks model,
sizing, risk) but **not backtest** it until the data exists.

**Venue fit:** Crypto (Binance options), India (NSE F&O). Natenberg is the reference for the
pricing/vol framework.

**Book citations:** **Natenberg** (primary — note: digest built from model knowledge, the PDF is
scan-only; verify figures against the book), Pruitt, Wilmott (vol & risk).

---

## 8. S7 — Portfolio & risk layer (always-on)

This is not a "strategy" — it's the **envelope** every strategy runs inside, and where the
books converge hardest.

- **Position sizing:**
  - **Half-Kelly ceiling** (Wilmott FAQ14) — never full Kelly.
  - **Fixed-fractional 1%-of-equity cap** (F-13) — hard max per position.
  - **Leverage-halving rule** (Kestner Ch.11–12): size by $/100-day-σ, compute optimal
    dollar-vol, then **halve it as a cushion** → the standing cap for NSE F&O and Binance margin.
  - **Median (not mean) ending wealth** is the decision metric (Kestner Ch.11, Wilmott).
- **Diversification:** mix **trend (S1) + counter-trend (S2/S3) + market-neutral (S4)** so the
  book doesn't become one bet (F-25 trend + counter-trend mix).
- **Vol targeting:** scale gross exposure to a target portfolio vol (risk parity lite).
- **Correlation-drift monitor** (F-24): track realized correlation of the strategy book over
  time; alert when diversification decays.
- **Two-tier risk** (F-15/F-16): strategy-level stops + portfolio-level VaR/CVaR (Wilmott
  FAQ6/8) and the **kill switch** (`oms_risk_state`).

**Book citations:** Wilmott (Kelly, VaR/CVaR), Kestner (sizing, leverage paradox),
López de Prado (evaluation), Chan (risk).

---

## 9. Explicitly EXCLUDED (and why)

| Excluded | Why |
|---|---|
| **Market-making / HFT latency edges** (Aldridge core) | We are a **taker, not a maker** (F-18). Queue-position, latency, and co-location edges don't apply to our execution model. |
| **MEOS, Adjusted Stochastic as *primary* systems** | Kestner's own results: **lost money** / "use the opposite". We may use their *inverse* as a signal, not as a system. |
| **Pyramiding & aggressive profit-taking** | Kestner: both **measurably underperformed** plain exits. |
| **US-equity strategies** | **V2** (your call) — not in v1 (Binance + NSE only). |
| **Options-dependent edges** | **Data-gated, not dropped** — NSE F&O + Binance options data can be procured via `CryptoMarketData`; S6 proceeds once it lands. |

---

## 10. What "done" looks like per strategy

A strategy is **done** only when it produces, for each target venue:
1. A backtest run written to `backtest_runs` (metrics + `full_results`).
2. **Gate results** (F-04 DoF, F-05 WFA+WFE, F-06 timescale, F-07 Monte-Carlo, F-08 both
   regimes, F-10 bias screen, F-11 costs, F-17 profit-factor) — all **PASS** or an explicit,
   documented **FAIL with reason**.
3. A **sizing proposal** (half-Kelly, 1% cap, leverage-halved) for the portfolio layer.
4. A **`CryptoWebServer` React panel** (extended `/backtesting` results) showing the equity
   curve, drawdown, and the gate checklist.

If a strategy **fails** the gates, it is **retired** (recorded in `backtest_runs` with
`status='rejected'`) — that is the system working correctly, not a failure of the system.
