# 00 — Shared Contracts (all services)

**v0.2** — revised 2026-12-03 after review. v0.1 → v0.2 changes are listed in §9
(change log) and driven by the review of the statistical core (MC tautology, vacuous
DoF gate, missing benchmark, sizing disconnect, doc inconsistencies).

Canonical, cross-service facts that every other spec references. Where this document and
a service's own code disagrees, this document wins *for new code* — and the discrepancy
is recorded in the F-26 change log.

**Rule citations are canonical against `FIRM_RULES.md` (knowledge base), not against the
proposal docs.** Where the proposal cited a rule number differently (e.g. proposal 03:
F-10 costs / F-11 PF / F-17 taker), FIRM_RULES wins (F-10 three biases / F-11 costs /
F-17 positive expectancy / F-18 taker) and the correction is logged in §9.

---

## 1. Service topology

| Service | Repo | Port | Role | Changes in this program |
|---|---|---|---|---|
| TA Engine | `CryptoTAEngine` | 8001 | Backtests, validation gates, WFA, Monte-Carlo, sizing | **Core of the work** (doc 01) |
| Web Server | `CryptoWebServer` | 8000 | Django + React; human-facing API + UI | New proxy views + panels (doc 02) |
| Market Data | `CryptoMarketData` | — | Ingest + storage of all market data | Coverage extension + optional backfills (doc 03) |
| Decision Engine | `CryptoDecisionEngine` | 8003 | OMS, kill switch, paper/live runner | **None in v1** (doc 04 = contracts only) |
| TimescaleDB | `market_data_dev1` | 5432 | Shared system of record for data + runs | **2 new tables** (below) |
| Redis | shared | 6379 | Celery broker + cache | None |
| Kafka | shared | 9092 | Event bus (existing) | None in v1 |

Auth model (unchanged): **WebServer is the only human-facing entry point.** Browsers
authenticate to WebServer (session); WebServer calls services with `X-API-Key:
SERVICE_API_KEY`. TA Engine never sees browser sessions. Services calling each other use
the shared `shared.auth.verify_api_key` / `APIKeyMiddleware` (X-API-Key, fail-closed 403;
`/health`, `/ping`, `/docs`, `/openapi.json`, `/redoc` public).

## 2. Shared database — ownership matrix

| Table | Owner (writer) | Readers | Notes |
|---|---|---|---|
| `binance_btcusdt_kline_1m` (+ other kline 1m) | MarketData ingest | TA Engine | Source of truth; TA Engine **never writes** |
| `zerodha_*_kline_1m` | MarketData ingest | TA Engine | same |
| `nse_index_daily` | MarketData (`nse_index_daily_ingest`) | TA Engine | **regime labels + index reference only — the index is not tradable** (doc 03 §3) |
| `nse_equity_daily` | MarketData (`nse_bhavcopy_ingest`) | TA Engine | **empty today**; S4-gated (doc 03) |
| `backtest_runs`, `optimization_runs`, `data_cache` | TA Engine | WebServer (via TA API) | existing; unchanged schema |
| **`validation_runs`** | **TA Engine** | WebServer (via TA API) | **NEW — DDL §3** |
| **`trial_ledger`** | **TA Engine** | TA Engine (DSR/PBO input) | **NEW — DDL §4** |
| `oms_risk_state`, `signal_intents`, `runner_cursors`, `paper_accounts`, `live_trades` | Decision Engine | TA Engine (kill read), WebServer | existing |

Rules: one writer per table; TA Engine never DELETEs; WebServer never touches Postgres
directly for this feature (always via TA Engine).

## 3. New table — `validation_runs` (DDL)

```sql
CREATE TABLE IF NOT EXISTS validation_runs (
    id                TEXT PRIMARY KEY,                -- uuid4 hex, matches backtest_runs.id style
    created_at        TIMESTAMP NOT NULL DEFAULT now(),
    finished_at       TIMESTAMP,
    strategy          TEXT NOT NULL,
    symbol            TEXT NOT NULL,
    exchange          TEXT NOT NULL,                   -- 'binance' | 'zerodha'
    timeframe         TEXT NOT NULL,                   -- base timeframe of the run
    backtest_run_id   TEXT,                            -- soft ref to backtest_runs.id (String PK)
    kind              TEXT NOT NULL CHECK (kind IN ('full','gates','wfa','montecarlo','timescale')),
    status            TEXT NOT NULL DEFAULT 'queued'
                      CHECK (status IN ('queued','running','completed','failed')),
    request           JSONB NOT NULL DEFAULT '{}',
    gate_report       JSONB,                           -- array of gate records, schema in §5
    wfa_result        JSONB,
    benchmark_result  JSONB,                           -- beta, alpha_ann, IR, B&H stats, sample_disclosure
    montecarlo_result JSONB,                           -- shuffle MDD dist + block-bootstrap PnL/wealth dist
    timescale_result  JSONB,
    multiple_testing  JSONB,                           -- DSR, N, S0, PBO, dof_ratio (informational)
    sizing            JSONB,                           -- risk chain, f, qty, kill_mdd_limit (F-27)
    bias_disclosures  JSONB NOT NULL DEFAULT '[]',     -- F-10: survivorship, sample cycles, etc.
    variants_tested   INTEGER,
    code_sha          TEXT,
    verdict           TEXT CHECK (verdict IN ('approved','rejected','needs_review')),
    verdict_by        TEXT,
    verdict_reason    TEXT,
    error_message     TEXT
);
CREATE INDEX IF NOT EXISTS idx_vr_strategy_symbol ON validation_runs (strategy, symbol);
CREATE INDEX IF NOT EXISTS idx_vr_status ON validation_runs (status);
CREATE INDEX IF NOT EXISTS idx_vr_created ON validation_runs (created_at);
```

SQLAlchemy model `ValidationRun(Base)` in `app/validation/store.py` (same `Base` as
`BacktestRun` → `create_all` picks it up).

## 4. New table — `trial_ledger` (DDL)

Append-only log of **every evaluated parameter combination** for a symbol — across
strategies and timeframes. This is the multiple-testing domain that DSR and PBO count
(F-04/F-09/F-10). It is what makes "approved" mean "survives the count of things we
tried", not "best of N in one run".

```sql
CREATE TABLE IF NOT EXISTS trial_ledger (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMP NOT NULL DEFAULT now(),
    strategy      TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    exchange      TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    params        JSONB NOT NULL DEFAULT '{}',
    params_hash   TEXT NOT NULL,                        -- sha256 of canonical (sorted-keys) params JSON
    sharpe_net    FLOAT,                                -- net Sharpe of that trial (IS-window sharpe for WFA rows)
    context       TEXT NOT NULL CHECK (context IN ('base_run','wfa_is','manual')),
    validation_id TEXT                                  -- the validation run that produced it, if any
);
CREATE INDEX IF NOT EXISTS idx_tl_symbol ON trial_ledger (symbol, created_at);
CREATE INDEX IF NOT EXISTS idx_tl_symbol_strategy_tf ON trial_ledger (symbol, strategy, timeframe);
```

Write rules:
- Every WFA window optimization writes one row **per evaluated combination**
  (`context='wfa_is'`), plus one row per base run (`context='base_run'`).
- Append-only; no UPDATE/DELETE path exists in code (audit, F-26).
- `DSR N` = `COUNT(*) WHERE symbol = candidate.symbol` **after** inserting the
  candidate's own rows (domain = everything ever tried on that asset, all strategies,
  all timeframes). The cross-symbol total is also reported (transparency), but not the
  gate domain (different assets are different bets).

## 5. Gate battery (canonical) + report schema

**Verdict derivation (deterministic, `app/validation/gates.py`):**

```
hard_fail  = any gate.status == FAIL and gate.hard
verdict    = 'rejected'      if hard_fail
             'needs_review'  if any soft FAIL (no hard FAIL)
             'approved'      if no FAIL and no unjustified NA
```

Hard gates: `multiple_testing`, `wfa`, `benchmark`, `montecarlo`, `regime`,
`single_trade`, `costs`, `biases`.
Soft gates: `timescale`, `pbo`, `tail`, `sizing`.

**Gate record shape (unchanged from v0.1):**

```json
{
  "gate": "multiple_testing",
  "rule": "F-04/F-09/F-10",
  "hard": true,
  "name": "Deflated Sharpe (multiple-testing corrected)",
  "status": "PASS | FAIL | NA",
  "metric": "dsr",
  "actual": 0.97,
  "threshold": 0.95,
  "detail": "N=213 trials on BTCUSDT; S0=1.41; S_hat=1.62 (T=9120); DoF ratio 0.00022 (informational)",
  "book_ref": "López de Prado AFML Ch.12 (DSR); Ch.13 (five overfitting causes)",
  "na_reason": null
}
```

**Report wrapper** gains `benchmark`, `multiple_testing`, `bias_disclosures`,
`sample_disclosure` fields (v0.1 fields unchanged):

```json
{
  "validation_id": "…", "strategy": "donchian_breakout", "symbol": "BTCUSDT",
  "exchange": "binance", "timeframe": "1h", "backtest_run_id": "…", "kind": "full",
  "verdict": "approved | needs_review | rejected", "verdict_by": null,
  "generated_at": "…", "code_sha": "…",
  "gates": [ … ], "wfa": { … }, "benchmark": { … }, "montecarlo": { … },
  "timescale": { … }, "multiple_testing": { … }, "sizing": { … },
  "bias_disclosures": [
    "survivorship: universe = long-history listed instruments only (F-10)",
    "sample: ~3 bull/bear cycles, 7.2y — cycle count, not bar count, is the effective sample"
  ],
  "sample_disclosure": {"bars": 9120, "years": 7.2, "regime_cycles": 3, "oos_trades": 87}
}
```

## 6. Pre-registered thresholds (canonical — §9 dated entry)

**All thresholds below are pre-registered 2026-12-03, before the first validation run,
and are frozen for v1.** Changing one mid-program requires a §9 change-log row + the
user's sign-off; there is no code path that changes them silently.

| Gate | Metric | Threshold | Basis |
|---|---|---|---|
| `multiple_testing` | DSR | **≥ 0.95** | AFML Ch.12 (95% confidence the Sharpe is positive after N trials) |
| `wfa` | WFE | **≥ 0.50** | pre-registered (F-05 requires WFE be reported; floor chosen now) |
| `wfa` | OOS profit factor | **> 1.0** | F-17 (positive expectancy precondition) |
| `wfa` | OOS trades | 1m ≥ 100, 1h ≥ 40, 4h ≥ 20, **1d ≥ 10** (OOS total), and ≥ 0.5× the expected count (OOS bars ÷ avg holding) | F-09 #2 (adequate trade sample) |
| `benchmark` | alpha_ann (vs beta-matched B&H) | **> 0** | F-01/F-09 (must add value beyond beta) |
| `benchmark` | Information ratio (annualized) | **> 0.2** | pre-registered |
| `montecarlo` | bootstrap p5 total PnL | **> 0** (10k block bootstrap) | edge must survive resampling (F-09 #3) |
| `montecarlo` | p95 MDD at proposed size | **≤ 25% of equity** | F-07 planning number × F-13 consistency |
| `regime` | bull/bear trades | **≥ 5 each** (1d: ≥ 3) | F-08 |
| `regime` | PF | max(bull,bear) **> 1.0**, min(bull,bear) **≥ 0.3** | pre-registered |
| `single_trade` | max trade PnL / total PnL | **< 50%** | F-09 #4 (no single-big-win dependence) |
| `costs` | net PF | **> 1.0** | F-17 |
| `costs` | (commission+slippage) / gross profit | **< 50%** | pre-registered (F-11) |
| `timescale` (soft) | Sharpe sign | same across 3 TFs | F-06 |
| `timescale` (soft) | max(MDD)/min(MDD) | **≤ 2.0** | pre-registered |
| `pbo` (soft) | PBO (CSCV, K=4) | **≤ 0.25**; NA if < 2 ledger variants | AFML Ch.10 |
| `tail` (soft) | VaR95/99, CVaR95/99 | present + cvar99 ≤ cvar95 | F-16 |
| sizing | risk budget per trade | **1% of equity** (F-13); f = min(1%/L, half-Kelly, 1.0) | F-12/F-13 |

## 7. Cost model (canonical)

All backtests are taker (F-18) with costs in (F-11). Profiles in `app/validation/cost.py`.

| Venue / class | Commission (taker) | Slippage charge | Notes |
|---|---|---|---|
| `binance` spot | 10 bps/side | 5 bps floor, next-bar-open fill | VIP-0 taker |
| `zerodha` delivery | 0 bps | 5 bps floor, next-bar-open fill | STT sub-bps, ignored |
| `zerodha` intraday / F&O | 20 bps (+10 bps F&O) | 10 bps floor | v1.5 only |

**Fill model.** Signal on bar *t* close → market order → fill at **open of bar t+1**
(backtrader `slip_open=True`) + profile slippage floor against the trader.

**Slippage: assumption vs measurement (v0.2 correction).**
- In backtest, the slippage floor is an **assumption, charged, and disclosed** as such.
  The v0.1 "measured slippage = bar gap" claim is **withdrawn**: on liquid BTC the
  1m close→next-open gap is mostly noise, and the floor wins regardless — it is not a
  measurement. The gap is computed and stored as a **diagnostic only**
  (`slippage_diagnostic: {"gap_bps_median": …, "charged_bps": <floor>, "diagnostic_only": true}`).
- The **real F-19 measurement loop** starts when fills exist: v1.5 paper mode logs every
  fill with its intended price; realized slippage is reported per instrument weekly and
  feeds back into the cost profile (doc 04 §2.5). That is "slippage measured, not
  assumed" (F-19), and it is the only measurement this program claims.

## 8. Kill-switch contract (canonical, F-27 wired)

Source of truth: `oms_risk_state` (Decision Engine).

- `GET /oms/kill`, `POST /oms/kill {engaged, reason, actor}` (DE, existing).
- Fail-closed: unreadable → 503 `kill_unreadable`; dispatch code treats 503 as
  **abort, never retry-through**.
- **F-27 halt line (v0.2 addition):** each approved strategy carries
  `sizing.kill_mdd_limit = f × p95_mdd_shuffle (at f=1)` — its Monte-Carlo 95th-
  percentile drawdown at live size (F-07 planning number). In v1.5, live MDD exceeding
  `kill_mdd_limit` is the defined trigger for engaging the kill switch pending review
  (doc 04). Backtests/validation are **never** blocked by the kill (research ≠
  execution).
- WebServer Risk tab is the only human engage/release path; release requires
  reason + actor (02 §3.4).

## 9. Change log (F-26)

| Date | Change | Reason |
|---|---|---|
| 2026-12-03 | v0.1 created | proposal approved; detailed design requested |
| 2026-12-03 | **v0.2 — review fixes:** MC gate split (shuffle→MDD, block bootstrap→wealth/edge; prob-profit tautology removed); DoF gate replaced by DSR + PBO with `trial_ledger`; benchmark gate (beta-matched B&H, IR) added; single-big-win gate added (F-09 #4); sizing reworked to risk-per-trade (F-13 = 1% risk, F-12 = min(half-Kelly, cap)); strategy params re-expressed in **days** + Kestner ATR/z-normalized; WFA windows per F-05 presets (intraday 1y/3m, daily 2y/6m); per-timeframe trade floors; slippage "measurement" claim withdrawn (floor = disclosed assumption; real measurement = v1.5 fill loop); rule numbers reconciled to FIRM_RULES (proposal's F-10/F-11/F-17 citations corrected); S1/S5/S6 scope reconciled (long-only v1; S5 excluded with criteria; S6 data-gated); NSE benchmark = tradable asset, NIFTY 50 = regime label only; **all thresholds pre-registered in §6, frozen for v1** | review of v0.1: statistical core flaws (MC tautology, vacuous DoF, no benchmark, sizing disconnect, doc inconsistencies) |
