# 03 — Backtesting Methodology & Data Requirements

The **how** of backtesting (the discipline) and the **what data** (mapped to what's already in
`market_data_dev1` vs. what's missing). This is where the corpus is strictest, and where most
retail backtests quietly fail.

> The discipline comes from: **López de Prado** (Ch.11 WFA, Ch.13 DoF/overfitting),
> **Tomásini & Jaekle** (Ch.4 Monte-Carlo + timescale, Ch.6 WFA), **Chan** (Ch.9 biases),
> **Kestner** (sizing + the negative oscillator results), **Wilmott** (Kelly/VaR), and the
> **FIRM_RULES** F-04…F-17.

---

## 1. The non-negotiable gates (FIRM_RULES F-04…F-17)

A backtest result is **not a result** until it has passed every gate. The engine enforces these
as a hard checklist and writes them into `backtest_runs.full_results.gates`.

| Gate | Rule | Source | What we check |
|---|---|---|---|
| **F-04** | **Degrees of freedom < 10% of sample** | López de Prado Ch.13 | `n_params / n_obs < 0.10`; also the *effective* DoF (params × data-splits) |
| **F-05** | **Walk-Forward Analysis + WFE** | López de Prado Ch.11; T&J Ch.6 | Anchored + rolling WFA; report **WFE = OOS/IS ratio**; gate on WFE > threshold |
| **F-06** | **Timescale test (≥3 bar lengths)** | T&J Ch.4 | Same parameters must work on **≥3** bar lengths (e.g. 1h/4h/1d or 5m/15m/1h); edge that only works on one bar size = curve-fit |
| **F-07** | **Monte-Carlo trade-order shuffle (≥10k)** | T&J Ch.4 | ≥10,000 shuffles of the trade sequence; report **95th-percentile max drawdown**; size to survive it |
| **F-08** | **Bull AND bear regimes** | T&J; Chan | Split sample by regime (e.g. index above/below 200-day MA); edge must not be a pure bull-market artifact |
| **F-09** | **Both-biases screen (look-ahead, survivorship, snooping)** | Chan Ch.9 | Point-in-time data; no future info in signal; survivorship-adjusted universe; pre-registered hypotheses |
| **F-10** | **Explicit cost model** | All | Commission + **slippage** (measured, not assumed) + spread (taker) + borrow (if short) |
| **F-11** | **Profit-factor > 1.0 (after costs)** | Wilmott; T&J | `gross profit / gross loss > 1.0` **net of F-10 costs** |
| **F-12** | **Half-Kelly ceiling** | Wilmott FAQ14 | Sizing ≤ ½ Kelly |
| **F-13** | **1%-of-equity fixed-fractional cap** | Firm | Per-position risk ≤ 1% of equity |
| **F-14** | **Median (not mean) ending wealth** | Kestner Ch.11; Wilmott | Report median across Monte-Carlo paths; mean is dominated by fat tails |
| **F-15/F-16** | **VaR / CVaR (95/99)** | Wilmott FAQ6/8 | Portfolio-level tail risk, two-tier (strategy + portfolio) |
| **F-17** | **Taker, not maker** | Firm (F-18) | Execution model = cross the spread; no maker assumptions |

> **F-28 (meta):** the books are 1994–2016. Every gate *parameter* (thresholds, lookbacks) is a
> **prior to re-test on current data**, not a constant.

---

## 2. The backtest pipeline (engine)

```
bars (from DB)
   │
   ▼
[1] Universe & regime split            (F-08: bull/bear; point-in-time: F-09)
   │
   ▼
[2] Signal generation (strategy)       (S1–S6; no look-ahead)
   │
   ▼
[3] Position & sizing                  (F-12 half-Kelly, F-13 1% cap, F-14 median-wealth view)
   │
   ▼
[4] Cost model applied                 (F-10: commission + slippage + spread + borrow)
   │
   ▼
[5] Backtest loop (vectorized)         → equity curve, trades, drawdown
   │
   ▼
[6] Validation gates (F-04…F-17)       → PASS / FAIL per gate
   │        ├─ WFA + WFE (F-05)
   │        ├─ Timescale ×3 (F-06)
   │        ├─ Monte-Carlo ≥10k (F-07) → 95th-pct MDD
   │        └─ DoF <10% (F-04)
   │
   ▼
[7] Result writer                      → backtest_runs (+ optimization_runs if grid)
   │
   ▼
[8] Observability                      → /metrics, demo-logs/trading-engine.log, Grafana panel
```

### 2.1 Walk-Forward Analysis (F-05) — the heart of it

Two schemes (López de Prado Ch.11; Tomásini & Jaekle Ch.6):

- **Anchored WFA:** in-sample grows from t0; out-of-sample is the next block; repeat. Good for
  trend strategies where the "regime" is the whole sample.
- **Rolling WFA:** fixed-length IS window slides forward. Good for stationary-ish strategies.

For each fold we compute **WFE = OOS performance / IS performance**. A strategy whose OOS
collapses relative to IS is overfit — **rejected on F-05** regardless of how good the in-sample
number looks. We report WFE per fold and the mean; gate on the mean WFE.

### 2.2 Monte-Carlo trade-order shuffle (F-07)

- Take the *actual* trade P&L sequence, **shuffle the order ≥10,000 times** (Tomásini & Jaekle
  Ch.4).
- This isolates **sequence risk** from **edge**: it answers "if the edge is real but the *lucky
  ordering* was luck, how bad can drawdown get?"
- Report the **95th-percentile max drawdown** across shuffles. **Size the position so you can
  survive that drawdown** — not the historical one (F-07 + F-14).

### 2.3 Timescale test (F-06)

- Run the *same* parameters on **≥3 bar lengths** (e.g. resample the 1-min data to 5m / 1h / 1d,
  or 1h / 4h / 1d).
- An edge that only appears on one bar length is almost always a curve-fit or a data artifact.
- The engine's resampler (1m → N) makes this a config flag, not new code.

### 2.4 Cost model (F-10) — explicit, taker

| Cost | Source | Default (re-test per venue) |
|---|---|---|
| Commission | venue schedule | per-venue (Binance taker ~0.02–0.05%; NSE per-broker; configurable) |
| **Slippage** | **measured** from the 1-min bars (entry vs. next-bar open) | estimate from data, not a constant |
| Spread | taker crosses it | venue-typical; higher for illiquid names |
| Borrow | only if shorting equities | venue-specific |

> We **measure slippage** from the 1-min data (the gap between the signal bar close and the
> executable next-bar open) rather than assuming a bps figure — that is the honest version of
> F-10 and uses data we already have.

### 2.5 Regime split (F-08)

- Label each bar **bull** (close > 200-day MA of the index) / **bear** (below).
- Report performance **separately** per regime. A strategy that is only profitable in the bull
  half is a **beta bet**, not an edge → fail F-08.
- This uses the **Nifty 50 / Nifty Bank** index daily data we have (for India) and a BTC
  200-day MA (for crypto).

### 2.6 Degrees of freedom (F-04)

- `DoF ≈ n_free_params` (after accounting for the data splits used in WFA).
- Gate: `DoF / n_obs < 0.10`.
- Also apply the **snooping** control (Chan Ch.9): the *number of hypotheses tried* counts. If we
  sweep 100 parameter combos, that's part of the effective DoF — we report `total_combinations`
  in `optimization_runs` and keep it honest.

---

## 3. Data requirements — mapped to `market_data_dev1`

### 3.1 What we HAVE (verified by probe)

| Need | Table | Coverage | Status |
|---|---|---|---|
| **Crypto 1-min bars** (S1, S2, S3, S4) | `binance_btcusdt_kline_1m`, `binance_ethusdt_kline_1m`, +DOGE/XRP/BNB/RELIANCE | BTC **2017→2026-12-01, 4.65M rows** | ✅ **Excellent** — long history, current, 1-min |
| **India index daily** (regime labels, S1, S5) | `nse_index_daily` | Nifty 50/100/200/500, India VIX, G-Secs **through 2026-03-05** | ✅ Good (daily) |
| **India equity 1-min** (S1, S2, S4) | `zerodha_*_kline_1m` (RELIANCE, HDFCBANK, INFY, ITC, LT, WIPRO, …) | 1-min | ✅ Good (1-min) |
| **India equity daily** (S1, S4) | `nse_equity_daily` | schema present, **currently empty** | ⚠️ **Populate** |
| **Normalized bar store** | `ohlcv` (time, symbol, timeframe, OHLCV) | **currently empty** | ⚠️ **Populate** (engine can feed it) |
| **Symbol universe** | `symbols`, `binance_symbols` | present | ✅ |
| **F&O daily** (S6 options context) | `nse_fo_daily` | present | ⚠️ prices only, **no options chain / implied vol** |

### 3.2 What we still need to procure (data dependencies — **you confirmed these are procurable**)

| Need | Blocks | Plan |
|---|---|---|
| **NSE derivatives — futures + options** (chain, greeks/IV where needed) | **S6 (options desk)** + S4 futures variant | **Procure via `CryptoMarketData`** (NSE F&O feed with IV/greeks). S6 is data-gated, not strategy-gated. |
| **India equity daily (populated)** | S4 stat-arb on NSE pairs | Backfill `nse_equity_daily` (schema already present) via `CryptoMarketData`. |
| **Normalized bar store** | clean single source for the engine | Populate `ohlcv` (schema present) — or have TAEngine read the venue tables directly (simpler v1). |
| **US equities / ETFs bars** | S1–S4 on US | **V2 (your call)** — add a source when US enters scope. Not in DB today; not a v1 blocker. |
| **Fundamentals** (S4 universe selection / S5) | optional | Not needed for v1; defer. |

> **Reframed:** since you've confirmed any instrument data can be procured, these are **procurement
> tasks on `CryptoMarketData`**, not blockers. v1 needs *none* of them (Binance + NSE index +
> Zerodha equities already exist); S6 options + S4 NSE-pairs need the derivatives/equity-daily
> feeds landed first.

### 3.3 Minimum viable dataset for v1 (what we can start backtesting *now*)

> **Crypto (Binance):** BTCUSDT + ETHUSDT, 1-min, 2017→2026 → S1 (trend), S2 (vol-rev),
> S3 (oscillators), S4 (BTC/ETH pair), S5 (time-of-day). **No new data needed.**
>
> **India (NSE):** Nifty 50/100/200/500 + India VIX daily (regime + S1/S5) + Zerodha 1-min
> equities (S1/S2). **No new data needed** for v1; S4 (NSE pairs) wants `nse_equity_daily`
> backfilled, S6 (options) wants the NSE F&O feed — **both procurable**.

So **v1 can start immediately** on Binance + NSE index/equity data. **Options (S6) and NSE
pairs (S4) need their feeds procured first; US is v2.**

---

## 4. Reproducibility & audit (ties into the stack)

- **Every run is immutable:** parameters + data range + code version + gate results written to
  `backtest_runs` (`parameters` json, `full_results` json, `created_at`).
- **Code versioning:** the engine records its git SHA in the run (so a result is reproducible).
- **Logs:** each run's key decisions (regime split, gate pass/fail, sizing) go to
  `demo-logs/trading-engine.log` → Loki → searchable in Grafana.
- **Metrics:** `tradingengine_backtest_runs_total{strategy,venue,status}`,
  `tradingengine_gate_pass_ratio{gate,strategy}`, `tradingengine_wfe{strategy,venue}`,
  `tradingengine_mc_p95_maxdd{strategy,venue}` → Prometheus → dashboards + alerts.
- **Kill switch:** any gate failure or risk breach can set
  `oms_risk_state.kill_engaged` (audited) — the existing `kill_reason`/`kill_venues` columns
  already model this.

---

## 5. What we will NOT do in backtesting

- **No in-sample-only reporting.** A number without its WFA/MC/timescale siblings is not
  reported.
- **No survivorship-biased universes** (F-09) — we use the point-in-time symbol list.
- **No "best of 1000 backtests" presented as a result** (snooping, F-10/F-04) — we report the
  *selection procedure* and its cost in DoF.
- **No maker/latency assumptions** (F-17/F-18) — taker costs only.
- **No full-Kelly sizing** (F-12) — half-Kelly ceiling, 1% cap, leverage-halved.
