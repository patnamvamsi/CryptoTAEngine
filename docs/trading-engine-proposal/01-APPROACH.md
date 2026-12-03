# 01 — Integration Approach

How the trading engine fits into the **real Vritti platform** — extending the services you already
run (`CryptoTAEngine`, `CryptoWebServer`, `CryptoMarketData`) with `monitoring` in its proper
ops/alerts role — what is reused vs. new, and the rollout phases.

> **Corrected from the first draft:** this is **not** "a new service in the monitoring stack."
> You already have an engine (`CryptoTAEngine`) and a UI (`CryptoWebServer`). We **extend** them.
> `monitoring` stays where it is: operational monitoring + alerting.

---

## 1. The real platform (verified, not assumed)

`~/Dev/Projects/` is a full trading platform. The pieces that matter here:

| Service | Stack | What it does today | Git |
|---|---|---|---|
| **`CryptoTAEngine`** | **FastAPI + Celery + Backtrader** + TimescaleDB | Backtest engine: strategy registry (`rsi/macd/bollinger`), `PerformanceMetrics` (Sharpe/Sortino/Calmar/VaR/CVaR/PF/…), `/backtest/run`, data provider from TimescaleDB | `github.com/patnamvamsi/CryptoTAEngine` |
| **`CryptoWebServer`** | **Django (DRF + Channels) + React 17** | The **UI microservice**: `/backtesting` (form→results→comparison→history), `/portfolio`, `/orders`, `/signals`, `/marketdata`, `oms/kill`+`oms/risk`; submits to TAEngine, caches `BacktestJob` | `github.com/patnamvamsi/CryptoWebServer` |
| **`CryptoMarketData`** | Django | **Ingestion/sync** of Binance / NSE / Zerodha bars into TimescaleDB (`run_bulk_load.py`, `full_db_sync.sh`, FII/DII, fundamentals) | `github.com/patnamvamsi/CryptoMarketData` |
| **`CryptoDecisionEngine`** | FastAPI + alembic | OMS / decision layer | (in platform) |
| **`trading_app`** | **Flutter** (android/ios/web) | Mobile/web client | `github.com/patnamvamsi/trading_app` |
| **`shared`** | Python pkg (`vritti_shared`) | shared code | — |
| **`monitoring`** | Prometheus + Grafana + Loki + Alertmanager + Alloy | **Ops monitoring + alerting** (the stack I was first pointed at) | **not yet a git repo** |

**Shared backbone:** TimescaleDB `market_data_dev1` — the bars, `backtest_runs`, `home_backtestjob`,
`optimization_runs`, `oms_*`, `paper_accounts`, `signal_intents`.

**Key conclusion:** the engine and the UI **already exist**. The work is to **add the book's
strategies + the FIRM_RULES gates + proper sizing into `CryptoTAEngine`**, and **surface the
results, the gate checklist, the portfolio, and the kill switch in the `CryptoWebServer` React
UI** — with `monitoring` handling ops/alerts. No new stack.

---

## 2. Architecture (real)

```
┌────────────────────────────────────────────────────────────────────────────┐
│  CryptoWebServer   (EXISTING UI microservice — we EXTEND)                 │
│   React: /backtesting (Form·Results·Comparison·History) /portfolio         │
│         /orders /signals /marketdata   + NEW: Gates·WFA·Regime·Risk        │
│   Django API: /api/backtest/* /api/oms/{kill,risk} /api/signals/intents    │
└──────────────┬─────────────────────────────────────────────────────────────┘
               │ HTTP (apiFetch, auth refresh already handled)
┌──────────────▼─────────────────────────────────────────────────────────────┐
│  CryptoTAEngine   (EXISTING engine — we EXTEND)                           │
│   app/strategies/   rsi·macd·bollinger  +  trend·vol-rev·stat-arb·season  │
│   app/backtesting/  engine·metrics  +  WFA·Monte-Carlo·timescale·GATES     │
│   app/sizing/ (new) half-Kelly · 1% cap · leverage-halving                 │
│   Celery workers run backtests; results → backtest_runs                    │
└──────────────┬─────────────────────────────────────────────────────────────┘
               │ SQL (read bars)                    │ writes backtest_runs
┌──────────────▼─────────────────────────────────────────────────────────────┐
│  TimescaleDB  market_data_dev1   (EXISTING, SHARED)                       │
│   binance_*_kline_1m · nse_index_daily · nse_equity_daily · zerodha_*      │
│   backtest_runs · optimization_runs · paper_accounts · oms_* · risk_state  │
│   ← fed by  CryptoMarketData  (Binance / NSE equities / NSE F&O / Zerodha) │
└────────────────────────────────────────────────────────────────────────────┘
   +  monitoring/  =  Prometheus · Grafana · Loki · Alertmanager  (OPS + ALERTS)
      engine GET /metrics → Prometheus ; engine logs → Loki ;
      rules → kill-switch / gate-fail / VaR-breach / service-down alerts
```

**Division of labor (who does what):**
- **CryptoTAEngine** — strategies, disciplined backtest, gates, sizing. *We extend it.*
- **CryptoWebServer** — user-facing UI for research, portfolio, risk. *We extend it.*
- **CryptoMarketData** — ingests/procures bars (Binance, NSE equities + derivatives). *Data lives here.*
- **monitoring** — ops metrics, logs, **alerts**. Not the research UI.

---

## 3. What is reused vs. new

| Concern | Reuse (existing) | New (we add) |
|---|---|---|
| Backtest engine | `CryptoTAEngine` (FastAPI + Celery + Backtrader, `app/backtesting/engine.py`) | **FIRM_RULES gate runner** (WFA, Monte-Carlo, timescale, DoF, regime) wired into the backtest pipeline |
| Strategies | `app/strategies/` (rsi, macd, bollinger) + `registry.py` | **New strategy classes**: trend (Donchian/MA-TSMOM), volume-reversal, stat-arb (cointegration), seasonality — registered in `STRATEGY_REGISTRY` + `STRATEGY_META` with **book citations** |
| Metrics | `app/backtesting/metrics.py` (Sharpe/Sortino/Calmar/VaR/CVaR/PF/win-rate/alpha/beta/…) | **Median ending wealth**, **WFE**, gate pass/fail — a thin extension of `PerformanceMetrics` |
| Sizing | — (not present) | **Sizer**: half-Kelly ceiling, 1%-of-equity cap, leverage-halving (F-12/F-13) |
| Costs | commission already in the form | **Cost model**: measured slippage + spread + borrow, net-of-cost equity (F-10) |
| Results store | `backtest_runs`, `optimization_runs`, `home_backtestjob` (schema already matches) | Result writer adds `gates`, `wfa`, `wfe`, `timescales`, `regime`, `montecarlo`, `dof` to `full_results` |
| UI | `CryptoWebServer` React (`/backtesting`, `/portfolio`, `/signals`, `/marketdata`) | **Extend** `BacktestForm/Results`, add **Gates/WFA/Regime/Risk** panels (see 04) |
| Data | `CryptoMarketData` → TimescaleDB (Binance/NSE/Zerodha) | **Procure** NSE **derivatives** (futures + options) + any missing instruments via CryptoMarketData |
| Ops/alerts | `monitoring` (Prometheus/Grafana/Loki/Alertmanager) | Engine `GET /metrics` + structured logs + **alert rules** (kill-switch, gate-fail, VaR) |
| Kill switch | `oms_risk_state` + `/api/oms/kill`+`/api/oms/risk` (already exist) | **Wire the UI control** + engine reads `kill_engaged` before any signal (v2) |

**Net: no new services. We extend three existing ones (TAEngine, WebServer, MarketData) + add
alert rules to monitoring + procure a few NSE-derivatives feeds. No new infrastructure.**

---

## 4. Service contracts (concrete, to be finalized in the tech spec)

### CryptoTAEngine (the engine) — extend
| Endpoint | Change |
|---|---|
| `GET /strategies` (existing `list_strategies()`) | return **S1–S6** + params + **book citations** |
| `POST /backtest/run` (existing) | accept `cost`, `sizing`, `gates`, `wfa`, `timescales`, `mc_n`, `regime` |
| `GET /backtest/<id>/results` | add `gates`, `wfa`, `wfe`, `timescales`, `regime`, `montecarlo`, `dof` |
| `GET /backtest/<id>/gates` (new) | FIRM_RULES gate results only |
| `GET /portfolio/metrics` (new) | book sizing, VaR/CVaR, correlation-drift, median wealth |
| `GET /metrics` (new) | Prometheus text (strategy/gate/sizing/backtest gauges) |

### CryptoWebServer (Django `home` app) — extend
| Endpoint | Change |
|---|---|
| `api/backtest/strategies` | extended S1–S6 catalog (proxy TAEngine) |
| `api/backtest/submit` | forward `cost/sizing/gates/wfa/timescales/mc_n/regime` |
| `api/backtest/<id>/results` | include gates/wfa/wfe/timescale/regime/mc |
| `api/backtest/<id>/gates` (new) | gate checklist + verdict |
| `api/portfolio` (new) | book + sizing + VaR + correlation |
| `api/oms/kill`, `api/oms/risk` | **already exist** — wire the UI controls to them |
| `api/signals/intents` | **already exists** — extend the Signals page |

> All mutating endpoints stay **auth-gated** (existing `api.js` handles `auth/refresh` + 401
> retry) and **audited**.

---

## 5. The platform DB (verified by probe) — unchanged from before

**Market data (hypertables):**

| Table | Granularity | Coverage (verified) |
|---|---|---|
| `binance_btcusdt_kline_1m` (+ ETH/DOGE/XRP/BNB/RELIANCE) | **1-min** | BTCUSDT **2017-08-17 → 2026-12-01, 4,646,019 rows** |
| `zerodha_*_kline_1m` (RELIANCE, HDFCBANK, INFY, …) | **1-min** | Indian equities (Zerodha feed) |
| `nse_index_daily` | **daily** | Nifty 50/100/200/500, India VIX, G-Secs, **through 2026-03-05** |
| `nse_equity_daily` | daily | **present, currently empty** (schema ready) |
| `ohlcv` (normalized) | any | **present, currently empty** |
| `symbols`, `binance_symbols` | — | universe / metadata |

> **Gap for v1:** NSE **derivatives** (futures + options) are not in the DB yet — **procure them
> via `CryptoMarketData`** (you confirmed data can be procured). US equities/options → **V2**.

**Platform state (unchanged):** `backtest_runs`, `home_backtestjob`, `optimization_runs`,
`paper_accounts`, `live_trades`, `signal_intents`, `runner_cursors`, `oms_orders/fills/positions/
audit`, `oms_risk_state` (kill switch: `kill_engaged/reason/venues/engaged_at/by`).

---

## 6. Rollout phases (aligned to your v1 / v2 split)

> **v1 = backtesting + paper. v2 = OMS drivers (live execution).** US equities = v2.

**Phase 0 — Foundations (read-only, in `CryptoTAEngine`).**
Read-adapter for Binance + NSE bars; `/strategies` extended; one **trend** backtest on Binance
BTCUSDT 1-min + Nifty 50 daily; results to `backtest_runs`; `GET /metrics` + scrape job in
`monitoring`; one ops panel. **No writes beyond `backtest_runs`.** Proves the extension is clean.

**Phase 1 — Backtest core + gates.**
Full **FIRM_RULES gate runner** (WFA+WFE, Monte-Carlo, timescale, DoF, regime, costs) wired into
the TAEngine pipeline; **trend** + **volume-reversal** strategies; `BacktestForm/Results` extended
in `CryptoWebServer` (gates panel, WFA, regime, MC). **Backtest + paper only.**

**Phase 2 — Strategy breadth + optimization.**
Add **stat-arb** (NSE pairs / cointegration), **seasonality** (optional), **options** (NSE F&O +
Binance options, data procured). `optimization_runs` grid search with the **DoF guard (F-04)**.
Portfolio panel (sizing, VaR/CVaR, correlation-drift, median wealth).

**Phase 3 — Paper + risk wiring.**
Paper-trading loop (no real orders) sized by half-Kelly/1%/leverage-halving; kill-switch read
before any signal; alert rules (gate-fail, VaR-breach, kill-engaged) in `monitoring`.

**Phase 4 — v2: live (OMS drivers) — separate, explicit go/no-go.**
Taker-only order flow via the **existing OMS** (`signal_intents` → `oms_*`), half-Kelly + 1% cap +
leverage-halving enforced, kill switch fully wired. **Requires your explicit approval + gates
passing. US equities land here (v2).**

> Phases 0–3 are **safe** (read + research + paper). Phase 4 is the only one that touches real
> capital and is a separate approval.

---

## 7. Access & permissions (needs your decision)

The engine already has DB access (it runs today). For the new writes we need a **scoped** role:

- `SELECT` on the market-data + symbols tables.
- `INSERT/UPDATE` on `backtest_runs`, `optimization_runs` (results only).
- (Phase 3+) `SELECT/UPDATE` on `paper_accounts`, `oms_risk_state`, `signal_intents`.
- **Never** `DELETE`; **never** raw DDL; **never** on `auth_*`.

I'll propose the exact `GRANT` set in the tech spec and create the role **only after your
approval** (password stored the same way as the existing `secrets/` files, git-ignored).

---

## 8. What this does NOT change

- `monitoring`'s existing Prometheus/Loki/Grafana/Alertmanager/Alloy configs (we only **add** a
  scrape job, log file, and alert rules).
- `CryptoWebServer`'s existing pages/routes (we **extend** `BacktestForm/Results`, add panels).
- `CryptoTAEngine`'s existing strategies (rsi/macd/bollinger keep working; we add alongside).
- Any live order flow (v2, separate approval).
- Your `.env`/`secrets/` (the engine reuses the existing pattern for scoped DB credentials).
