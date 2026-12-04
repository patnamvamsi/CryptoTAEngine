# 17 — Data-gated strategies (20) and data work packages

Build the data package first, prove coverage, then the strategy. Ingest belongs in
`CryptoMarketData` through its existing entry points; the TA Engine only reads.
Providers, licences and credentials are **owner decisions** — ask; do not sign up for or
scrape any source on your own. Data work is not authorised by this document alone.

## 1. Data packages

| ID | Content | Table (grain) | Used by |
|---|---|---|---|
| D-01 | NIFTY-100 constituent daily OHLCV, 5 y+, via existing `nse_bhavcopy_ingest` | `nse_equity_daily` | SA-01, SA-02, SA-07, MR-17 |
| D-02 | ETHUSDT and further majors, 1m from listing, via existing Binance loader | `binance_<sym>_kline_1m` | SA pairs, IM analogues |
| D-03 | Intraday session data for a liquid NSE set | `zerodha_<sym>_kline_1m` | TR-30, MR-18, EV-01 |
| D-04 | External daily series: government bond future/yield, dollar index, crude, S&P 500/100, VIX, corn, gasoline | `external_series_daily` | IM-01..03, SE-06, MT-01..03 |
| D-05 | Perpetual funding rate (8 h), open interest | `external_series_daily` | shorts (13 §2), COT analogue |
| D-06 | News and earnings surprise with publication timestamps | `event_feed` | EV-01 |
| D-07 | Option chain and implied-volatility history | `option_chain_daily` | OP-01..06 |
| D-08 | Point-in-time universe membership | `universe_membership(symbol, from_date, to_date)` | SE-07, SE-08, MR-17, SA-02, SA-07 |

```sql
CREATE TABLE IF NOT EXISTS external_series_daily (
  series_id TEXT NOT NULL, ts TIMESTAMP NOT NULL,
  open DOUBLE PRECISION, high DOUBLE PRECISION, low DOUBLE PRECISION, close DOUBLE PRECISION NOT NULL,
  available_at TIMESTAMP NOT NULL, source TEXT NOT NULL,
  PRIMARY KEY (series_id, ts));
```
**Point-in-time rule:** a decision at bar close `t` may use a row only if
`available_at ≤ t`. Revised series store first-release values.

Data tests (every package): idempotent re-ingest changes 0 rows (AT-17.D1); coverage
≥ 95% for the intended window (D2); no row with `available_at < ts` (D3); a
spot check of 10 dates against the source, recorded (D4); survivorship statement in the
report when D-08 is absent (D5).

## 2. Strategies

Common: 11 §0; external series are extra inputs to `prepare` (C6), never traded unless
stated.

| ID | Rules to implement | Data / caps | Check |
|---|---|---|---|
| TR-30 `runaway_gap` | if `open > H[prev session]`: buy stop `open + k*ATR3`; exit at session close; mirror short; filter variant: after 5 down days. **k not captured — extract before building** | D-03, C1, C2, C4 | gap day triggers; non-gap none |
| MR-17 `xs_reversal_1d` | weights ∝ `-(r_i - mean r)` of yesterday's returns, gross 1, daily rebalance (Khandani–Lo); open-to-open variant | D-01, D-08, C7, C2 | weights sum 0; costs on turnover; book: very cost-sensitive |
| MR-18 `oops_gap_fill` | `open > H[prev]`: sell stop at that high (mirror: `open < L[prev]` → buy stop at `L[prev]`); exit at session close; protective stop A: 0.5·ATR (book $600, said to matter) | D-03, C1, C2, C4 | fill only if price returns |
| SA-02 `distance_pairs` | formation: normalised prices, pick pairs minimising `Σ(ΔS)²` (≥ 500 obs preferred); trade when spread leaves `mean ± 2σ`; close at mean; A: stop at 4σ; every candidate pair set is a trial | D-01, D-08, C6 | nearest synthetic pair chosen |
| IM-01 `intermarket_divergence` | equity: long when bond trend up and equity trend down; short reverse. Crude: long when dollar index < SMA40, short above. A: "trend" = close vs SMA40 | D-04, C6 | truth table |
| IM-02 `intermarket_corr_filter` | IM-01 crude rule only while `corr40 < -0.5`; Monday-long equity when bonds above SMA26; variants: bond Friday close > open; `corr20 > .40` | D-04, C6 | filter gates entries |
| IM-03 `predictive_corr_filter` | IM-02 Monday trade only if 35-day predictive correlation (OV-09) > 0 | D-04 | causality of OV-09 |
| SE-06 `commodity_seasonals` | corn: short 21 Jun–1 Nov, flip long if unprofitable after 21 Jul; gasoline: long close of 13 Apr to 25 Apr | D-04 tradable futures series | dates honoured on non-trading days (next session) |
| SE-07 `january_effect` | at year end rank small caps by prior-year return; long losers, short winners through January. **Decile cut not captured; A: decile** | D-01-type small-cap universe, D-08 | rebalance dates |
| SE-08 `same_month_yoy` | each month long the decile that did best in the same month a year earlier, short the worst. A: decile | universe, D-08 | book: effect gone |
| MT-01 `rate_price_timing` | monthly, long/cash: long when 10-year yield < its 3-month average; variant combines price filter (**rule not captured — extract**) | D-04 | monthly only; best of 25 in sample: ledger all variants tried |
| MT-02 `vix_score` | `score = (VIX - sma120)/std120(ΔVIX)`; long above +2, cash below −2, else unchanged | D-04 | thresholds boundary |
| MT-03 `vix_rules` | Headley: five days after VIX closes back below its upper `sma21+2σ` band, long if S&P 100 > SMA10 (A: exit after 5 days). Gross: long when VIX crosses above 30, cash when below 20 | D-04 | both separately registered |
| EV-01 `news_surprise` | `R_adj = α + β·surprise` fitted on past events; trade sign of unabsorbed `β·surprise - R_adj` with fixed horizon. **Horizon and threshold are not in the sources — owner must set** | D-06, D-03 | uses only `available_at` |

## 3. Options (OP-01 … OP-06, Natenberg)

The digest came from model knowledge of a scanned book, and no entry has codeable
thresholds. **Do not build.** Deliverables once D-07 exists and the owner asks:

1. OCR and read the source; produce a rules sheet per strategy with entry, exit, strikes,
   expiry, hedge frequency and limits — approved by the owner.
2. Pricing library (Black-Scholes/Black-76, greeks, implied vol solver) with tests:
   put-call parity within 1e-8; IV round trip within 1e-6.
3. Options simulator (multi-leg, bid/ask fills, expiry, margin) — separate spec.

| ID | Intent | Missing |
|---|---|---|
| OP-01 | short premium / gamma scalp when IV > expected realised | RV forecast, margin, hedge band, loss limit |
| OP-02 | long straddle/strangle at low IV percentile before events | percentile, tenor, exit |
| OP-03 | debit/credit verticals | direction source, strikes |
| OP-04 | calendar spreads on term structure | trigger |
| OP-05 | butterflies, risk reversals | trigger |
| OP-06 | protective put, collar (hedge, not alpha) | coverage policy |
