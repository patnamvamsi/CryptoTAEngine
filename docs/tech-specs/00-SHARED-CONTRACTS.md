# 00 — Shared Contracts (all services)

Canonical, cross-service facts that every other spec references. Where this document and
a service's own code disagrees, this document wins *for new code* — and the discrepancy is
recorded in the F-26 change log.

---

## 1. Service topology

| Service | Repo | Port | Role | Changes in this program |
|---|---|---|---|---|
| TA Engine | `CryptoTAEngine` | 8001 | Backtests, validation gates, WFA, Monte-Carlo, sizing | **Core of the work** (doc 01) |
| Web Server | `CryptoWebServer` | 8000 | Django + React; human-facing API + UI | New proxy views + panels (doc 02) |
| Market Data | `CryptoMarketData` | — | Ingest + storage of all market data | Coverage extension + 2 backfills (doc 03) |
| Decision Engine | `CryptoDecisionEngine` | 8003 | OMS, kill switch, paper/live runner | **None in v1** (doc 04 = contracts only) |
| TimescaleDB | `market_data_dev1` | 5432 | Shared system of record for data + runs | 1 new table (below) |
| Redis | shared | 6379 | Celery broker + cache | None |
| Kafka | shared | 9092 | Event bus (existing) | None in v1 |

Auth model (unchanged): **WebServer is the only human-facing entry point.** Browsers
authenticate to WebServer (session); WebServer calls services with `X-API-Key:
SERVICE_API_KEY`. TA Engine never sees browser sessions. Services calling each other use
the shared `shared.auth.verify_api_key` / `APIKeyMiddleware` (X-API-Key, fail-closed 403;
`/health`, `/ping`, `/docs`, `/openapi.json`, `/redoc` public).

## 2. Shared database — ownership matrix

Database: `market_data_dev1` (TimescaleDB), same instance for all services.

| Table | Owner (writer) | Readers | Notes |
|---|---|---|---|
| `binance_btcusdt_kline_1m` (+ other kline 1m) | MarketData ingest | TA Engine | Source of truth; TA Engine **never writes** |
| `zerodha_*_kline_1m` | MarketData ingest | TA Engine | same |
| `nse_index_daily` | MarketData (`nse_index_daily_ingest`) | TA Engine | regime filter + benchmark (doc 03) |
| `nse_equity_daily` | MarketData (`nse_bhavcopy_ingest`) | TA Engine | **empty today**; S4-gated (doc 03) |
| `ohlcv`, `nse_equity_daily` (schema) | MarketData | — | schema-ready, unpopulated |
| `backtest_runs` | TA Engine | WebServer (via TA API) | existing; unchanged schema |
| `optimization_runs` | TA Engine | WebServer (via TA API) | existing; used by WFA per-window opt + snooping log |
| `data_cache` | TA Engine | — | existing |
| **`validation_runs`** | **TA Engine** | WebServer (via TA API) | **NEW — DDL below** |
| `oms_risk_state` | Decision Engine | TA Engine (read), WebServer | kill switch source of truth |
| `signal_intents`, `runner_cursors` | Decision Engine | TA Engine (read-only for replay) | existing |
| `paper_accounts`, `live_trades` | Decision Engine | WebServer | existing |

Rules:
- TA Engine credentials: existing `settings.DATABASE_URL` role. It **never** DDLs
  another service's table and **never** DELETEs. New tables are created by the
  SQLAlchemy `Base.metadata.create_all` path (existing pattern in
  `app/data/storage/database.py`).
- WebServer never talks to Postgres directly for this feature — always via TA Engine
  (keeps one writer per table).

## 3. New table — `validation_runs` (DDL)

One table for all validation work (gates / WFA / Monte-Carlo / timescale / sizing);
`kind` discriminates. Rationale: a strategy's lifecycle is "one backtest run → one
validation verdict"; keeping it in a single row per attempt makes the audit trail (F-26)
trivial to query.

```sql
CREATE TABLE IF NOT EXISTS validation_runs (
    id                TEXT PRIMARY KEY,                -- uuid4 hex, matches backtest_runs.id style
    created_at        TIMESTAMP NOT NULL DEFAULT now(),
    finished_at       TIMESTAMP,
    strategy          TEXT NOT NULL,                   -- registry id, e.g. 'donchian_breakout'
    symbol            TEXT NOT NULL,
    exchange          TEXT NOT NULL,                   -- 'binance' | 'zerodha'
    timeframe         TEXT NOT NULL,                   -- base timeframe of the run
    backtest_run_id   TEXT,                            -- soft ref to backtest_runs.id (String PK)
    kind              TEXT NOT NULL CHECK (kind IN ('full','gates','wfa','montecarlo','timescale')),
    status            TEXT NOT NULL DEFAULT 'queued'
                      CHECK (status IN ('queued','running','completed','failed')),
    request           JSONB NOT NULL DEFAULT '{}',     -- full request body (params, wfa_mode, n_iter, seed, timeframes)
    gate_report       JSONB,                           -- array of gate records, schema in §4
    wfa_result        JSONB,                           -- per-window IS/OOS + WFE, schema in 01 §6
    montecarlo_result JSONB,                           -- p50/p90/p95/p99 MDD, median/mean wealth, prob_profit
    timescale_result  JSONB,                           -- per-timeframe net metrics + consistency verdict
    sizing            JSONB,                           -- kelly, half_kelly, cap, vol_scale, proposed_qty, notional
    variants_tested   INTEGER,                         -- total parameter combos evaluated (F-10 snooping log)
    code_sha          TEXT,                            -- git SHA of the engine code that produced the run
    verdict           TEXT CHECK (verdict IN ('approved','rejected','needs_review')),
    verdict_by        TEXT,                            -- set only on human needs_review→approved transition
    verdict_reason    TEXT,                            -- mandatory when verdict_by is set (F-26)
    error_message     TEXT
);
CREATE INDEX IF NOT EXISTS idx_vr_strategy_symbol ON validation_runs (strategy, symbol);
CREATE INDEX IF NOT EXISTS idx_vr_status ON validation_runs (status);
CREATE INDEX IF NOT EXISTS idx_vr_created ON validation_runs (created_at);
```

SQLAlchemy model: `ValidationRun(Base)` in `app/validation/store.py`, registered on the
same `Base` as `BacktestRun` so `create_all` picks it up.

**Verdict derivation (deterministic, in `app/validation/gates.py`):**

```
hard_fail  = any gate.status == FAIL and gate.hard == True
soft_fail  = any gate.status == FAIL and gate.hard == False
verdict    = 'rejected'      if hard_fail
             'needs_review'  if soft_fail (no hard_fail)
             'approved'      if no FAIL and no unjustified NA
```

Hard gates: `dof` (F-04), `wfa` (F-05), `montecarlo` (F-07), `regime` (F-08), `costs` (F-11).
Soft gates: `timescale` (F-06), `tail` (F-16), `sizing` (F-12/F-13 — informational FAIL
means "proposed size hit the cap", not "strategy is bad").

## 4. Gate record + report JSON (canonical schema)

Every gate produces one record; the report is the wrapper. This exact shape is what the
DB stores, the API returns, and the WebServer renders (doc 02).

```json
{
  "gate": "dof",
  "rule": "F-04",
  "hard": true,
  "name": "Degrees-of-freedom budget",
  "status": "PASS | FAIL | NA",
  "metric": "dof_ratio",
  "actual": 0.000219,
  "threshold": 0.10,
  "detail": "2 free params over 9120 bars (ratio 0.00022 < 0.10)",
  "book_ref": "López de Prado Ch.13 p.293",
  "na_reason": null
}
```

Report wrapper:

```json
{
  "validation_id": "8f1…hex",
  "strategy": "donchian_breakout",
  "symbol": "BTCUSDT",
  "exchange": "binance",
  "timeframe": "1h",
  "backtest_run_id": "…",
  "kind": "full",
  "verdict": "approved | needs_review | rejected",
  "verdict_by": null,
  "generated_at": "2026-12-03T12:00:00Z",
  "code_sha": "c6a8f32…",
  "gates": [ "…gate records…", "…" ],
  "wfa": { },
  "montecarlo": { },
  "timescale": { },
  "sizing": { }
}
```

## 5. Cost model (canonical)

All backtests are taker (F-18) with costs in (F-11). Profiles live in
`app/validation/cost.py` (single source of truth; WebServer displays, never computes).

| Venue / instrument class | Commission (taker) | Slippage model | Notes |
|---|---|---|---|
| `binance` spot (BTCUSDT, ETHUSDT) | 10 bps/side | next-bar-open fill + 5 bps floor | standard VIP-0 taker |
| `zerodha` equity delivery | 0 bps | next-bar-open fill + 5 bps floor | Zerodha charges zero for delivery; STT ignored (sub-bps) |
| `zerodha` intraday / F&O | 20 bps + 10 bps (F&O) | next-bar-open fill + 10 bps floor | v1.5 only (S4 short leg) |

**Fill model (the part that matters).** Signal is computed on bar *t* close. Order is a
market order. Fill price = open of bar *t+1* (backtrader `slip_open=True`), then a
slippage floor of the profile's bps applied against the trader. This is the honest
taker model: you cross the spread at the next opportunity.

**Measured slippage (F-19).** For a candidate strategy, the engine also computes the
empirical next-bar gap at signal points:

```
gap_i = |open_{t_i+1} − close_{t_i}| / close_{t_i}          # t_i = signal bars
slippage_est = median(gap_i)                                 # robust, not mean
```

`slippage_est` is stored in the run's `full_results.slippage_profile` and **maxed with
the profile floor** (we never charge less than the floor). Weekly realized-slippage
feedback from live/paper fills is a v1.5 item (DE `fills` table).

**backtrader wiring** (in `app/backtesting/engine.py::run_backtest`):

```python
cerebro.broker.setcommission(commission=profile.commission_bps / 10_000)
cerebro.broker.set_slippage_perc(
    perc=profile.slippage_bps / 10_000,
    slip_open=True, slip_limit=True, slip_match=False,
)
```

Existing `settings.SLIPPAGE` stays as the binance floor default; profiles can be
overridden per-run via `BacktestRequest.parameters["_cost_profile"]` (internal key,
stripped from the strategy's visible parameters and from the DoF count).

## 6. Kill-switch contract (canonical)

Source of truth: `oms_risk_state` (Decision Engine).

| Column | Type | Meaning |
|---|---|---|
| `kill_engaged` | bool | master flag |
| `kill_reason` | text | free text, mandatory on engage |
| `kill_venues` | json | `["binance","zerodha"]` subset affected |
| `engaged_at`, `engaged_by` | ts, text | audit |

API (Decision Engine, existing — **no changes**):
- `GET  /oms/kill` → current state.
- `POST /oms/kill` body `{engaged: bool, reason: str, actor: str}`.
- Fail-closed: state unreadable → `KillUnreadable` → HTTP 503 `{"error":"kill_unreadable"}`.

Consumption rules:
- **Backtests are never blocked by the kill switch** (kill = execution, not research).
- Any **paper/live intent dispatch** must check the kill state first; on 503 or engaged
  state the dispatch aborts with a logged refusal (doc 04).
- WebServer `OmsKillAPIView` (existing) is the **only human path** to engage/release;
  release requires `reason` + `actor` (doc 02 adds the UI guard).

## 7. Signal contract (paper/live bridge, v1.5)

- Strategy implementations: `shared.strategies.*` classes satisfying the
  `SignalStrategy` protocol (`name`, `params`, `warmup`, `setup()`, `on_bar(bar, state)`,
  `on_stop()`). `on_bar` must not mutate `state.bars` (enforced by existing adapters).
- Intents: `shared.schemas.SignalIntent` (`source = "vritti.<strategy_id>"`, e.g.
  `vritti.donchian`, `side`, `as_of`, `stop`, `target`, `features`).
- Orders: `shared.schemas.OrderIntent` with `mode: paper|live`; Zerodha qty is
  `qty_shares` integer (validated).
- Allow-list: Decision Engine `RiskLimits.live_sources` must contain the source id
  before a strategy may dispatch. **Approval of a strategy (verdict `approved`) is a
  precondition for adding it to the allow-list** — the two are linked by process, not
  code (no shared table), and the allow-list change is logged (F-26).

## 8. Config / env matrix (new variables)

| Service | Variable | Default | Purpose |
|---|---|---|---|
| TA Engine | `VALIDATION_MC_ITERATIONS` | `10000` | F-07 minimum shuffles (floor enforced in code) |
| TA Engine | `VALIDATION_MC_SEED` | `42` | reproducibility |
| TA Engine | `VALIDATION_DOF_RATIO_MAX` | `0.10` | F-04 threshold |
| TA Engine | `VALIDATION_WFE_MIN` | `0.50` | F-05 gate (OOS/IS ratio) |
| TA Engine | `VALIDATION_P95_MDD_MAX` | `0.25` | F-07 planning MDD ceiling (fraction of equity) |
| TA Engine | `VALIDATION_REGIME_MA` | `200` | F-08 regime split MA |
| TA Engine | `VALIDATION_WFA_WINDOWS` | `4` | rolling windows default |
| TA Engine | `VALIDATION_WFA_IS_FRAC` | `0.75` | IS share per window (rolling mode) |
| TA Engine | `VALIDATION_COMBO_CAP` | `40` | max parameter combos per WFA window (snooping budget) |
| TA Engine | `COST_PROFILE_OVERRIDE` | *(unset)* | JSON override of §5 profiles (ops escape hatch for fees) |
| TA Engine | `DE_URL` | `http://127.0.0.1:8003` | kill-state reads |

Code floors (not env-overridable, by design): `MC_ITERATIONS >= 10000`,
`DOF_RATIO_MAX <= 0.10` cannot be raised, WFE floor cannot be set to 0. These encode
FIRM_RULES; changing them requires a rule change, not a config change.

## 9. Change log (F-26)

Every spec deviation, parameter change, strategy addition/removal, or
`needs_review → approved` transition is appended here with date + reason.

| Date | Change | Reason |
|---|---|---|
| 2026-12-03 | Spec set v0.1 created | proposal approved; detailed design requested |
