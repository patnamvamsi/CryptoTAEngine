# 04 — Results Presentation & UI Controls

**Where results are shown and what controls the UI has — inside the existing `CryptoWebServer`
React microservice** (not Grafana). This rewrites the earlier "Grafana dashboards" proposal to
match the real stack you run.

> Verified from the code, not assumed:
> - `CryptoWebServer` = Django API (`home` app) + **React 17** UI (Material-UI, chart.js,
>   lightweight-charts, recharts, react-router v6). Routes already exist: `/backtesting`
>   (BacktestForm → Results → Comparison → History), `/portfolio`, `/orders`, `/signals`,
>   `/marketdata`, `/binance`, `/zerodha`, `/health`.
> - It already submits backtests to **`CryptoTAEngine`** and caches summaries in `BacktestJob`;
>   it already exposes `oms/kill`, `oms/risk`, `signals/intents`.
> - **Grafana is demoted to operational monitoring + alerting only** (the "under the hood" layer),
>   because the research UI belongs in the app you already use.

**Principle:** the UI is a control surface over a disciplined engine. Every "tweak" is either a
pre-registered parameter (with a documented sweep) or a risk control. There is no
"make the curve prettier" button, and no override of a gate verdict.

---

## 1. Architecture (verified)

```
┌─────────────────────────────────────────────────────────────────────────┐
│  CryptoWebServer  (EXISTING UI microservice — we EXTEND this)          │
│  ┌───────────────────────────────────────────────────────────────────┐ │
│  │  React UI (frontend/src)                                          │ │
│  │   /backtesting  BacktestForm · Results · Comparison · History     │ │
│  │   /portfolio · /orders · /signals · /marketdata · /health         │ │
│  │   + NEW: Gates panel · WFA/Timescale/Regime · Portfolio · Risk    │ │
│  └───────────────▲───────────────────────────────────────────────────┘ │
│                  │ apiFetch('/api/...')  (existing api.js)             │
│  ┌───────────────┴───────────────────────────────────────────────────┐ │
│  │  Django API  (home/views.py — we EXTEND these endpoints)          │ │
│  │   /api/backtest/{strategies,submit,<id>/results,history}          │ │
│  │   /api/oms/{kill,risk,orders,positions,fills}  /api/signals/intents│ │
│  └───────────────▲───────────────────────────────────────────────────┘ │
└──────────────────┼──────────────────────────────────────────────────────┘
                   │ HTTP  (TAEngine already runs /backtest/run)
┌──────────────────▼──────────────────────────────────────────────────────┐
│  CryptoTAEngine  (EXISTING engine — we EXTEND this)                    │
│   app/strategies/  (rsi, macd, bollinger  +  NEW: trend, vol-rev, …)   │
│   app/backtesting/ (engine, metrics  +  NEW: WFA, Monte-Carlo, gates,  │
│                     sizing)  → writes backtest_runs                    │
└───────────────┬────────────────────────────────────────────────────────┘
                │ SQL
┌───────────────▼────────────────────────────────────────────────────────┐
│  TimescaleDB market_data_dev1  (bars, backtest_runs, oms_*, paper_*)   │
│   ← fed by CryptoMarketData (Binance / NSE / Zerodha ingestion)        │
└────────────────────────────────────────────────────────────────────────┘
   +  monitoring/  = Prometheus · Grafana · Loki · Alertmanager  (OPS + ALERTS only)
```

**Division of labor:**
- **CryptoWebServer (React + Django)** = the user-facing UI for research, portfolio, risk. *We extend it.*
- **CryptoTAEngine** = strategies + disciplined backtest + gates + sizing. *We extend it.*
- **CryptoMarketData** = ingests/procures bars (Binance, NSE equities + derivatives). *Data lives here.*
- **monitoring** = ops metrics, logs, **alerts** (kill-switch, gate-fail, VaR breach). Not the research UI.

---

## 2. Extend the existing `/backtesting` page

The home base is `BacktestDashboard` (route `/backtesting`), which already renders
`BacktestForm` → `BacktestResults` → `BacktestComparison` → `BacktestHistory`. We **extend** these,
not replace them.

### 2.1 `BacktestForm.js` — add the discipline fields (keep existing ones)

Existing fields (keep as-is): `strategy`, `symbol`, `exchange`, `start_date`, `end_date`,
`timeframe`, `commission`, per-strategy `parameters`. Submit → `/api/backtest/submit`.

**Add (grouped as a "Discipline" section, collapsible):**

| Field | Options | Rule |
|---|---|---|
| **Strategy** | Existing `rsi/macd/bollinger` **+** `trend`, `vol_reversal`, `stat_arb`, `seasonality` | from extended `/api/backtest/strategies` (S1–S6) |
| **Cost model** | commission % (existing) + **slippage** (measured-from-data / bps) + spread + borrow | F-10 |
| **Sizing** | half-Kelly / fixed-1% / custom fraction | F-12/F-13; half-Kelly is a *ceiling* |
| **Gates** | on/off per gate (all on by default) | F-04…F-17 |
| **WFA scheme** | anchored / rolling, IS/OOS lengths, shift | F-05 |
| **Timescale set** | pick ≥3 bar lengths (e.g. 5m/15m/1h) | F-06 |
| **Monte-Carlo N** | ≥10,000 (floor enforced) | F-07 |
| **Regime split** | MA length for bull/bear label | F-08 |

The request body already sends `{...formData, commission: commission/100, parameters}`; we extend it
with `{cost, sizing, gates, wfa, timescales, mc_n, regime}`.

### 2.2 `BacktestResults.js` — add the validation panels (keep existing charts)

Existing (keep): MetricCards (Total Return, Sharpe, Max Drawdown, Win Rate, trades, profit factor)
+ charts (equity_curve Line, drawdown_curve Line, trades-P&L Bar, win/loss Pie) + trades table.
Data shape: `{metrics:{…}, equity_curve:[…], drawdown_curve:[…], trades:[{profit,profit_net,…}]}`.

**Add (new panels, same chart.js / MetricCard styling):**

| Panel | Content | Rule |
|---|---|---|
| **Gates checklist** | F-04…F-17 rows: value, threshold, PASS/FAIL, source book + big **VERDICT** (APPROVED / REJECTED + which gate) | F-04…F-17 |
| **WFA / WFE** | IS vs. OOS bars per walk-forward fold; mean WFE gauge | F-05 |
| **Timescale** | same params across ≥3 bar lengths, side-by-side P&L | F-06 |
| **Regime** | bull vs. bear performance split | F-08 |
| **Monte-Carlo** | 95th-pct max-drawdown marker + **median ending wealth** histogram (median line, not mean) | F-07/F-14 |
| **DoF meter** | `n_params / n_obs` vs the 10% line | F-04 |
| **Costs** | gross vs. net-of-cost equity overlay | F-10 |

> The result payload from TAEngine (`/api/backtest/<id>/results`) is extended to include
> `gates`, `wfa`, `timescales`, `regime`, `montecarlo`, `dof` alongside the existing
> `metrics/equity_curve/drawdown_curve/trades`.

### 2.3 `BacktestComparison.js` / `BacktestHistory.js`
- **Comparison:** add a **gate column** (APPROVED/REJECTED) + WFE so you compare *validated*
  strategies, not just the best Sharpe cell.
- **History:** add verdict + gate-failure reason so a rejected run is explainable from the list.

---

## 3. New UI: Portfolio (extend `/portfolio`)

`BrokerPortfolio` already exists at `/portfolio`. Add a **Research Portfolio** view (the strategy
book, distinct from live broker positions):

| Panel | Content | Rule |
|---|---|---|
| **Strategy book** | approved strategies + allocation | S1–S6 |
| **Sizing** | per-position risk %, Kelly fraction used, leverage-halving headroom | F-12/F-13 |
| **Diversification** | trend (S1) vs. counter-trend (S2/S3) vs. market-neutral (S4) mix | F-25 |
| **VaR / CVaR (95/99)** | portfolio tail risk | F-15/F-16 |
| **Correlation-drift** | realized correlation of the book over time | F-24 |
| **Median wealth** | Monte-Carlo wealth distribution, median marked | F-14 |

Reads from `paper_accounts`, `oms_positions`, `backtest_runs` (approved only) + the engine's
portfolio metrics.

---

## 4. New UI: Risk & Kill Switch (extend `/signals` + a dedicated `/risk`)

The kill switch **already exists** in the DB (`oms_risk_state.kill_engaged/reason/venues`) and in
the API (`/api/oms/kill`, `/api/oms/risk`). We surface it properly:

| Control | Endpoint | Notes |
|---|---|---|
| **View risk state** | `GET /api/oms/risk` | live `kill_engaged`, `kill_reason`, `kill_venues`, `engaged_at/by` |
| **ENGAGE KILL SWITCH** | `POST /api/oms/kill` | set `kill_engaged=true` + reason; **blocks all new signals/orders**; audited |
| **Release kill switch** | `POST /api/oms/kill` (release) | auth-gated + reason; audited |
| **Kill scope** | `kill_venues` | all vs. specific venues |
| **Gate-failure → auto-kill** | engine rule | a live gate failure auto-engages the kill switch (optional) |
| **Signals** | `/api/signals/intents` | existing `Signals` page — show strategy book signals (taker) |

> The kill switch is the single most important control and it **already exists**. We expose and
> wire it, not invent it.

---

## 5. API changes (concrete)

### CryptoTAEngine (the engine) — extend
| Endpoint | Change |
|---|---|
| `GET /strategies` (existing `list_strategies()`) | return **S1–S6** with params + **book citations** |
| `POST /backtest/run` (existing) | accept `cost`, `sizing`, `gates`, `wfa`, `timescales`, `mc_n`, `regime` |
| `GET /backtest/<id>/results` | add `gates`, `wfa`, `timescales`, `regime`, `montecarlo`, `dof` |
| `GET /backtest/<id>/gates` (new) | just the FIRM_RULES gate results |
| `GET /portfolio/metrics` (new) | book sizing, VaR/CVaR, correlation, median wealth |
| `GET /metrics` (new) | Prometheus text (strategy/gate/sizing/backtest gauges) |

### CryptoWebServer (Django `home` app) — extend
| Endpoint | Change |
|---|---|
| `api/backtest/strategies` | return extended S1–S6 catalog (proxy TAEngine) |
| `api/backtest/submit` | forward `cost/sizing/gates/wfa/timescales/mc_n/regime` to TAEngine |
| `api/backtest/<id>/results` | include gates/wfa/timescale/regime/mc (from TAEngine) |
| `api/backtest/<id>/gates` (new) | gate checklist + verdict |
| `api/portfolio` (new) | book + sizing + VaR + correlation |
| `api/oms/kill`, `api/oms/risk` | **already exist** — wire the UI controls to them |
| `api/signals/intents` | **already exists** — extend the Signals page |

> All mutating endpoints stay **auth-gated** (the existing `api.js` already handles
> `auth/refresh` + 401 retry) and **audited**.

---

## 6. Grafana's (demoted) role — ops + alerts, not research

Grafana/Prometheus/Loki/Alertmanager stay, but for **operational** visibility, not the research UI:

- **Prometheus metrics** (engine `GET /metrics`): `tradingengine_backtest_runs_total{strategy,venue,status}`,
  `tradingengine_gate_pass_ratio{gate,strategy}`, `tradingengine_wfe{strategy,venue}`,
  `tradingengine_mc_p95_maxdd{strategy,venue}`.
- **Loki logs** (engine structured logs): every gate decision, sizing, kill-switch action —
  searchable for "why was this rejected?".
- **Alertmanager rules**: kill-switch engaged, gate failure on a live run, VaR/CVaR breach,
  correlation-drift, TAEngine/Celery down. (Currently `receiver: none` — wiring a receiver is a
  separate, small step.)
- **One ops dashboard** (not four research dashboards): service health, queue depth, data
  freshness, error rates.

The *research* experience lives in the React app; Grafana is where you watch the *platform*.

---

## 7. Reports (for record / review)

Each run also emits a self-contained report (linked from `backtest_runs.full_results`):
strategy + params + data range + **code SHA** (reproducible), the metric table (the exact
`backtest_runs` columns), the **gate checklist** with values/thresholds/book citations, equity +
drawdown PNGs, the sizing proposal, and a one-paragraph verdict ("Edge is a bull-market artifact
— F-08 fail"). Reviewable artifact, independent of the live UI.

---

## 8. Deliberate UI *anti*-features (what we do NOT build)

- **No "optimize until Sharpe > 2" one-click.** Optimization is a DoF-budgeted, guarded procedure
  (optimize WFE, not raw Sharpe); the UI refuses grids that blow the F-04 budget.
- **No manual override of a gate verdict.** A FAIL is a FAIL; the only path is a new, logged run.
- **No anonymous order placement.** Mutations require auth + audit.
- **No full-Kelly / unlimited-leverage toggle.** The ceiling is a hard cap in the engine (F-12/F-13).
- **No maker-mode / latency panel.** We are a taker (F-18).

---

## 9. What the UI makes obvious at a glance

1. **Is this strategy APPROVED or REJECTED, and by which gate?** (Gates panel + VERDICT)
2. **How much drawdown can it really produce?** (MC 95th-pct, not historical)
3. **Is it a bull-market artifact?** (regime split)
4. **How diversified is the book, and is it decaying?** (correlation drift)
5. **Can I stop everything right now?** (kill switch — one click, audited)

Five questions, one screen each. Everything else is detail.
