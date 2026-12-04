# 03 — CryptoMarketData (data spec)

> **v0.4 (2026-12-04):** revised against the book corpus; changes in `00` §9, deviations
> and open decisions in `00` §10. Older version notes below are history.

**v0.2** — benchmark corrected (index ≠ tradable), survivorship wording fixed,
universe caveat added.

Scope: what the engine's strategies and gates consume, what exists, what's missing, and
the backfill plan. **No schema changes in v1** — everything new is population + one
read-side coverage extension.

---

## 1. Data inventory (verified 2026-12-03)

| Table | Grain | Status | Range |
|---|---|---|---|
| `binance_btcusdt_kline_1m` | 1m kline | **populated** | 4,646,019 rows; 2017-08-17 → 2026-12-01 |
| `zerodha_reliance_kline_1m` | 1m kline | populated | (Zerodha RELIANCE) |
| `nse_index_daily` | daily | **populated** | NIFTY 50/100/200/500, India VIX, G-Secs; through 2026-03-05 |
| `nse_equity_daily` | daily | **empty** (schema ready) | — |
| `ohlcv` | generic | empty (schema ready) | — |
| options chain / IV tables | daily | absent | — (S6 gate, out of scope) |

Note: `binance_ethusdt_kline_1m` was **not confirmed** in the probe. If absent, v1
crypto universe = BTCUSDT only; ETHUSDT backfill is a one-command reuse of the existing
Binance loader (same pattern as BTCUSDT) — see §4 gap G2.

## 2. Requirements matrix (per strategy/gate)

| Consumer | Needs | Table | Grain | Min history | Status |
|---|---|---|---|---|---|
| S1 trend (all 3) | OHLCV + volume | `binance_btcusdt_kline_1m` | 1m (resampled to 1h/4h/1d in-engine) | ≥ 5 years (TSMOM: 4y IS + OOS) | **have** |
| S2 Kestner reversal | OHLCV + volume (relative volume) | same | 1m→1h/4h/1d | ≥ 4 years (3y IS + OOS) | **have** |
| S3 oscillator-regime | OHLCV + 200-**day** SMA series (v0.3; 01 §3.5 regime filter) | same | 1h/4h/1d | ≥ 7.5 years (6y IS + OOS) | **have** |
| F-08 regime (crypto) | BTC daily close (for the 200-day MA split) | resample of 1m table | 1d | 200 days | **have** (derived) |
| F-08 regime (NSE) | NIFTY 50 daily close | `nse_index_daily` | 1d | 200 trading days | **have** |
| Benchmark (NSE) | NIFTY 50 daily | `nse_index_daily` | 1d | full run | **have** |
| F-19 slippage | 1m gaps at signal bars | 1m tables | 1m | same as run | **have** |
| S4 stat-arb (v1.5) | NIFTY-100 constituent daily OHLCV | `nse_equity_daily` | 1d | 5 years × ~100 symbols | **GAP G1** |
| S4 short leg (v1.5) | F&O / IV history | options tables | 1d | 2+ years | **GAP G3 (later)** |

## 3. Regime + benchmark feeds (new read path, no ingest)

The engine (01 §4.6) needs one series: **NIFTY 50 daily close** for NSE runs, and the
**resampled BTC daily close** for crypto runs.

**Tradability (v0.2 fix):** the NIFTY 50 index is **not tradable**. It is used **only
as a regime label / index reference** and never as a benchmark. The NSE v1 tradable
universe is RELIANCE, so the **NSE benchmark is RELIANCE buy-and-hold** (01 §4.3) —
the strategy's active edge over holding the asset itself. A NIFTY ETF proxy
(NIFTYBEES/ITBEF) would be the better benchmark if that data existed; it does not, so
we say so in the report rather than pretend it does.

- NSE: `app/data/providers/index_provider.py::fetch_index_daily(index='NIFTY 50',
  start, end) -> pd.Series` — plain SQL against `nse_index_daily` (read-only), cached
  24 h in `data_cache` (existing table).
- Crypto: `resample_1m_to_1d()` helper in `app/validation/regime.py` (no provider
  change; the 1m table is already the source of truth per `coverage.py`'s own
  comment).
- Both feeds are **inputs to the regime split only** — never to signal generation
  (prevents an accidental look-ahead path: the split is computed on the *full* series
  but only *partition labels* are passed to gate functions; gate functions never see
  the index series itself).

## 4. Gaps & backfill plan

| # | Gap | Blocks | Plan | Owner |
|---|---|---|---|---|
| **G1** | `nse_equity_daily` empty | S4 (v1.5) | Run existing `nse_bhavcopy_ingest` over NIFTY-100 constituents, 5y window, daily. **Survivorship caveat (F-10, v0.2):** the available data only covers instruments that survived to today; document the constituent list + as-of date in the ingest config; the bias is **disclosed in every report** (`bias_disclosures`), not corrected — we do not claim a point-in-time universe we don't have. | MarketData |
| **G2** | ETHUSDT/BNBUSDT/XRPUSDT/DOGEUSDT 1m (probe confirmed only BTCUSDT) | broader crypto universe | If present, add to the v1 universe; if absent, reuse the BTCUSDT Binance klines loader per symbol, same 1m granularity, start 2017-08-17. **Correlation caveat (v0.2):** crypto majors are one correlated bet — adding them grows DSR's trial count N (00 §4) but is **not diversification** (F-21). Uncorrelated ballast comes from NSE equities (v1.5 S4), not from adding correlated coins. | MarketData |
| **G3** | Options chain/IV | S6 (later) | Out of v1/v1.5 scope. Re-spec when a source (exchange API or bhavcopy F&O) is chosen. | MarketData |
| **G4** | `ohlcv` population | nothing in v1 | Leave empty; it is a schema placeholder. Populate only if a consumer appears (YAGNI). | — |

Backfill jobs must: (a) write through the existing ingest entry points (never ad-hoc
SQL), (b) record row counts + date ranges in `data_cache`, (c) be idempotent
(on-conflict upsert on the existing PK), (d) run in a Celery task with a log line
`{"event":"backfill.complete","table":"…","rows":…,"range":"…"}`.

## 5. Coverage API extension (read-side)

`GET /data/coverage` (TA Engine, existing) gains:

```
?table_kind=daily&symbol=NIFTY 50&start=…&end=…
```

- `expected_bars(daily) = trading_days(start, end)` = weekdays minus NSE holidays
  (existing `app/data/nse_holidays.py::is_nse_holiday`) minus index-specific
  non-trading days if discoverable — else assume all weekdays (conservative).
- Threshold stays 95% (00/coverage module).
- Crypto daily: `expected_bars = calendar days` (24/7) — no holiday math.
- Response shape unchanged (existing `CoverageReport.to_detail()`), plus
  `table_kind` field.

## 6. Notes (v0.2)

- **F-20 (time-of-day filter):** NSE intraday liquidity is non-stationary across the
  session; a LUXOR-style session-window filter is a v1.5 candidate for NSE intraday
  strategies. Not needed for v1 (v1 NSE = daily RELIANCE only). Crypto is 24/7 — N/A.
- **F-25 (periodic re-optimization):** the WFA window plan (01 §4.0) is the
  re-optimization schedule — intraday quarterly, daily semi-annual; static parameters
  are declared to fail, so the operational cadence is part of the spec, not an afterthought.

## 7. What does NOT change

- Kline 1m tables: schema, PKs, hypertable configuration — untouched.
- Ingest cadence: BTCUSDT 1m continues on its existing schedule; the engine's default
  run end (≤ 2025-12-31) keeps a 12-month buffer before the data edge (2026-12-01),
  so the edge never contaminates OOS windows (01 §14 risks).
- Kafka/Redis: no new topics/queues for v1 (validation runs are DB-queried, not
  event-sourced).

## 8. Acceptance

1. `fetch_index_daily('NIFTY 50', …)` returns a clean daily close series ≥ 250 trading
   days for 2024-01-01 → 2025-12-31 (test in TA Engine, read-only connection).
2. Daily coverage query returns ≥ 95% for the NIFTY 50 window above.
3. G1 backfill (when executed for v1.5): 100 symbols × 5y rows present, `data_cache`
   entry written, idempotent re-run changes 0 rows.
4. G2 (if executed): ETHUSDT 1m coverage query passes for 2019-01-01 → 2025-12-31.
