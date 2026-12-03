# Trading Engine — Integration Proposal (for the Vritti platform)

> **Status: PROPOSAL — for your review. No code has been written yet.**
> You review this; on approval I produce **detailed tech specs**, and *then* implementation
> begins — on a new git branch, with the current state committed + pushed first.

## What this is

A plan to build the **strategies + disciplined backtesting + risk/sizing** distilled from the
9-book corpus (see `~/Desktop/AlgoTrading/knowledge/`) **into the Vritti platform you already run**
— not a new system. Specifically:

- **Extend `CryptoTAEngine`** (the existing FastAPI + Celery + Backtrader backtest engine) with
  the book's strategy classes, the **FIRM_RULES validation gates** (walk-forward + WFE, Monte-Carlo,
  ≥3 timescales, degrees-of-freedom, bull+bear regimes), proper **costs**, and **sizing**
  (half-Kelly ceiling, 1% cap, leverage-halving).
- **Extend `CryptoWebServer`** (the existing Django + **React** UI microservice) so results, the
  gate checklist, portfolio, and the kill switch are presented and controlled **in the app you
  already use** (the `/backtesting`, `/portfolio`, `/signals`, `/marketdata` pages) — **not** in
  Grafana.
- **Keep `monitoring`** (Prometheus / Grafana / Loki / Alertmanager) in its proper role:
  **operational monitoring + alerting** (kill-switch, gate-failure, VaR-breach, service health).

## Why this fits your existing stack (verified, not assumed)

`~/Dev/Projects/` is a full trading platform, and the pieces already exist:

- **`CryptoTAEngine`** — FastAPI + Celery + **Backtrader** + TimescaleDB. Has a strategy registry
  (`rsi/macd/bollinger`), a complete `PerformanceMetrics` set (Sharpe/Sortino/Calmar/VaR/CVaR/
  profit-factor/…), and a `/backtest/run` API. **→ We add strategies + gates + sizing here.**
- **`CryptoWebServer`** — Django API + **React** UI. Already has `/backtesting` (form → results →
  comparison → history), `/portfolio`, `/orders`, `/signals`, `/marketdata`, and even
  `oms/kill` + `oms/risk` endpoints. **→ We extend this UI, not build a new one.**
- **`CryptoMarketData`** — ingests Binance / NSE / Zerodha bars into TimescaleDB. **→ Where
  procured data lands.**
- **TimescaleDB `market_data_dev1`** — the shared data backbone: Binance BTCUSDT **1-min through
  2026-12-01 (4.65M bars)**, NSE index daily (Nifty 50/100/200/500, India VIX, G-Secs), Zerodha
  1-min klines, plus `backtest_runs` / `home_backtestjob` / `optimization_runs`, an **OMS** with a
  **kill switch** (`oms_risk_state.kill_engaged/reason/venues`), and `paper_accounts`.
- **`monitoring`** — Prometheus + Grafana + Loki + Alertmanager + Alloy. **→ Ops + alerting.**

**So this is extension of services you already run, on a database you already have, in a UI you
already use. Not a new stack.**

## Confirmed direction (from your review)

| Decision | Your call | Effect |
|---|---|---|
| **Primary venues** | **Crypto (Binance)** + **NSE (equities, futures, options)** | v1 backtests on these; US deferred |
| **Instruments** | equities **and** derivatives (futures **and** options) | S6 options in scope (data can be procured) |
| **Data** | any instrument data needed **can be procured** | no longer a blocker; procured via `CryptoMarketData` |
| **v1 scope** | **backtesting + paper only** | no live order flow in v1 |
| **v2 scope** | **OMS drivers** (live execution) | v1 → v2 boundary is explicit |
| **US equities** | **V2** | v1 = Binance + NSE only |
| **UI** | **the existing UI microservice** (extend it), **not Grafana** | results/controls live in `CryptoWebServer` React; Grafana = ops/alerts |

## The documents

| # | File | What it answers |
|---|---|---|
| 1 | [`01-APPROACH.md`](01-APPROACH.md) | How the engine integrates into the **real Vritti services** (extend TAEngine + WebServer, monitoring = ops); architecture; reuse vs. new; rollout phases; DB access. |
| 2 | [`02-STRATEGIES.md`](02-STRATEGIES.md) | **Which strategies to build** (from the 9 books), ranked by evidence, mapped to **Binance + NSE (equities + futures + options)**, with book citations + what's excluded. |
| 3 | [`03-BACKTESTING.md`](03-BACKTESTING.md) | The **backtesting discipline** (FIRM_RULES gates: WFA+WFE, Monte-Carlo, ≥3 timescales, DoF, bull+bear, costs, PF>1) **and the exact data** — Binance + NSE (equities + derivatives), procured via CryptoMarketData. |
| 4 | [`04-RESULTS-AND-UI.md`](04-RESULTS-AND-UI.md) | **How results + controls are presented in the existing `CryptoWebServer` React UI** (extend `/backtesting`, `/portfolio`, `/signals`, add Gates/Portfolio/Risk panels) + the API contract; Grafana demoted to ops/alerts. |

## What I will **not** do yet

- No implementation, no schema changes, no UI changes, no dashboards. **Proposal only.**
- No capital, no live orders. **v1 = backtest + paper.** (The engine is a **taker**, not a maker —
  market-making is out of scope per FIRM_RULES F-18.)
- US equities — **V2**, per your call.
- The books are 1994–2016 vintages. Per **F-28**, every market-specific number is a *prior to
  re-test* on your current Binance/NSE data, not an expectation.

## Ground rules I'm carrying from the corpus (the "law")

From `knowledge/principles/FIRM_RULES.md` (F-01…F-28) and `knowledge/strategies/INVENTORY.md`:

- **F-28 — re-validate dated books.** Treat every book figure as a prior. Re-test on current
  Binance/NSE data before any capital.
- **The gate is the product.** A strategy is not "done" until it passes the firm's own validation
  gates (F-04…F-17): DoF <10%, walk-forward + WFE, ≥3 timescales, Monte-Carlo 95th-pct drawdown,
  bull **and** bear regimes, explicit costs, profit-factor > 1.
- **Sizing ceilings:** half-Kelly (F-12), 1%-of-equity cap (F-13), leverage-halved.

## Process (per your instruction)

1. **Preserve current state:** in each repo I touch, commit the current state and push to remote
   as a baseline.
2. **Work on a new branch** for all changes / doc additions.
3. **On your approval** → detailed tech specs (per service: TAEngine, WebServer, data) → then
   implementation, phase by phase.
