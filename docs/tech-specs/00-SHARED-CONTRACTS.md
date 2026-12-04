# 00 — Shared Contracts (all services)

> **v0.4 (2026-12-04):** revised against the book corpus; changes in `00` §9, deviations
> and open decisions in `00` §10. Older version notes below are history.

**v0.3** — revised 2026-12-03 after the second review (statistical-core
corrections; the v0.2 → v0.3 changes are listed in §9)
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
    sizing            JSONB,                           -- one-unit chain: f_risk, half_kelly, f_dd, f, qty, kill_line (F-27)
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

Deduplicated log of **every distinct parameter combination ever evaluated** for a
symbol — across strategies and timeframes, including manual backtests. This is the
multiple-testing domain that DSR counts (F-04/F-09/F-10). It is what makes "approved"
mean "survives the count of things we tried", not "best of N in one run".

```sql
CREATE TABLE IF NOT EXISTS trial_ledger (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMP NOT NULL DEFAULT now(),     -- first time this trial was tried
    strategy      TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    exchange      TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    params        JSONB NOT NULL DEFAULT '{}',
    params_hash   TEXT NOT NULL,                        -- sha256 of canonical (sorted-keys) params JSON
    sharpe_net    FLOAT,                                -- net Sharpe on the series it was evaluated on (audit field)
    context       TEXT NOT NULL CHECK (context IN ('base_run','wfa_is','manual')),
    validation_id TEXT,                                 -- the run that first produced it
    first_run_id  TEXT,                                 -- backtest_runs.id of the first evaluation
    CONSTRAINT uq_trial UNIQUE (strategy, symbol, timeframe, params_hash)
);
CREATE INDEX IF NOT EXISTS idx_tl_symbol ON trial_ledger (symbol, created_at);
CREATE INDEX IF NOT EXISTS idx_tl_symbol_strategy_tf ON trial_ledger (symbol, strategy, timeframe);
```

Write rules (v0.3 — the v0.2 counting rules had three defects, all fixed here):
- **Deduplication:** `INSERT … ON CONFLICT (strategy, symbol, timeframe, params_hash)
  DO NOTHING` → the same (strategy, tf, params) is **one trial, ever**, no matter how
  often it is re-run. "Append-only" now means: no UPDATE/DELETE of stored values and
  no duplicate rows — it does **not** mean unlimited re-rows (v0.2 defect: re-running
  identical params inflated N; a WFA grid over 24 windows produced ~960 rows for
  ≤ 40 distinct combos — the dedup key now makes it exactly the distinct count
  (≤ 25, the v0.3 grid cap) no matter how often they are re-tried).
- **Every backtest run is a trial (v0.2 defect):** the existing `POST /backtest/run`
  (the manual UI path) **must** write `context='manual'` rows for every parameter
  combination it evaluates. The snooping domain is everything ever tried — a ledger
  that only saw validation-pipeline runs would be blind to exactly the poking that
  happens in the UI.
- **WFA rows:** one row per distinct grid combo (`context='wfa_is'`); the per-window
  repetitions of the same combo are *not* rows (dedup key above).
- `DSR N` = `COUNT(*) WHERE symbol = candidate.symbol` **after** this run's inserts
  (which are idempotent — re-tried combos add nothing). Domain = everything ever
  tried on that asset, all strategies, all timeframes. The cross-symbol total is
  reported (transparency) but is not the gate domain (different assets are different
  bets). Note: DSR consumes the *count*; the trial **Sharpe values** it needs are
  measured separately on the gate series (01 §4.1) — the ledger's `sharpe_net` is an
  audit field (mixed-series values must not feed the DSR variance).

## 5. Gate battery (canonical) + report schema

**Verdict derivation (deterministic, `app/validation/gates.py`):**

```
hard_fail  = any gate.status == FAIL and gate.hard
verdict    = 'rejected'      if hard_fail
             'needs_review'  if any soft FAIL, or any hard gate is NA (v0.4)
             'approved'      if no FAIL and every hard gate PASSes
```

Hard gates: `dof`, `multiple_testing`, `wfa`, `timescale`, `benchmark`, `montecarlo`, `regime`,
`single_trade`, `costs`, `biases`.
Soft gates: `benchmark_significance`, `timescale_consistency`, `trade_sample`, `pbo`, `tail`, `sizing`.

**Gate record shape (unchanged from v0.1):**

```json
{
  "gate": "multiple_testing",
  "rule": "F-04/F-09/F-10",
  "hard": true,
  "name": "Deflated Sharpe (multiple-testing corrected)",
  "status": "PASS | FAIL | NA",
  "metric": "dsr",
  "actual": 0.9999,
  "threshold": 0.95,
  "detail": "N=213 distinct trials on BTCUSDT; S0, sr_hat daily; T=2190 days",
  "book_ref": "Bailey & López de Prado 2014 (external); Pardo Ch.13",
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
    "sample: ~3 bull/bear cycles, 7.2y full span — cycle count, not bar count, is the effective sample"
  ],
  "sample_disclosure": {"full_span_years": 7.2, "gate_series_bars": 52560,
                        "gate_series_note": "stitched-OOS series (all gates evaluate this, 01 §4)",
                        "regime_cycles": 3, "oos_trades": 87}
}
```

## 6. Pre-registered thresholds (canonical — §9 dated entry)

**All thresholds below are pre-registered 2026-12-04 (v0.4), before the first validation run,
and are frozen for v1** as the `baseline` profile (other values: §11). Changing one mid-program requires a §9 change-log row + the
user's sign-off; there is no code path that changes them silently.

| Gate | Metric | Threshold | Basis |
|---|---|---|---|
| `dof` | used / IS-window closes | **< 10%** | F-04; Pardo Ch.13 p.292–293 (01 §4.0) |
| `multiple_testing` | DSR | **≥ 0.95** | Bailey & López de Prado 2014 (external to corpus); daily Sharpes (01 §4.1) |
| `wfa` | WFE (annualized OOS / IS profit) | **≥ 0.50** | Pardo Ch.11 (robust > 50–60%) |
| `wfa` | OOS profit factor | **> 1.0** | F-17 (positive expectancy precondition) |
| `wfa` | OOS trades | 1m ≥ 100, 1h ≥ 40, 4h ≥ 20, **1d ≥ 10** (OOS total), and ≥ 0.5× the expected count (OOS bars ÷ avg holding) | F-09 #2 (adequate trade sample) |
| `benchmark` | alpha_ann (vs beta-matched B&H) | **> 0** | F-01/F-09 (must add value beyond beta) |
| `benchmark_significance` (soft) | t-statistic of excess returns (OOS series) | **≥ 2.0** | soft since 2026-12-04 (user decision): a miss → needs_review, not rejected; IR reported alongside |
| `benchmark` | Information ratio (annualized) | **> 0.2** (secondary, reported) | scale-free sanity |
| `montecarlo` | bootstrap p5 total PnL | **> 0** (10k block bootstrap) | edge must survive resampling (F-09 #3) |
| `montecarlo` | p95 MDD (unit exposure) | **not a gate** — feeds sizing as `f_dd = 25% / mdd_p95` | v0.3: the v0.2 gate clause passed by construction (f chosen before the check); F-07 now binds through sizing (01 §4.8) |
| `regime` | bull/bear trades | **≥ 5 each** (1d: ≥ 3); an absent regime → **FAIL** | F-08 |
| `regime` | PF | max(bull,bear) **> 1.0**, min(bull,bear) **≥ 0.3** | pre-registered |
| `single_trade` | max trade PnL / total PnL | **< 50%** | F-09 #4 (no single-big-win dependence) |
| `costs` | net PF | **> 1.0** | F-17 |
| `costs` | (commission+slippage) / gross profit | **< 50%** | pre-registered (F-11) |
| `timescale` (hard) | timeframes with positive net Sharpe | **≥ 2 of 3** | F-06 |
| `timescale_consistency` (soft) | Sharpe sign | all 3 positive | F-06 |
| `timescale_consistency` (soft) | max(MDD)/min(MDD) | **≤ 2.0** | pre-registered |
| `trade_sample` (soft) | stitched OOS trades | **≥ 30** | Pardo Ch.6/10 |
| `pbo` (soft) | PBO (Bailey et al.; external) | **NA in v1** | 01 §4.1 |
| `tail` (soft) | VaR95/99, CVaR95/99 | present + cvar99 ≤ cvar95 | F-16 |
| sizing | position fraction — **notional/equity, all four terms** | `f = min(f_risk, half_kelly, f_dd, 1.0)`; `f_risk = 1%/L_max` with `L_max` = worst OOS losing-trade loss fraction (F-13; p95 and median reported); `half_kelly = ½·(p·W̄ − q·L̄)/(W̄·L̄)` floored at 0 (exact Kelly for payoff (W̄, L̄); v0.2's textbook form assumed loss = 100% of notional); `f_dd = 25%/mdd_p95` (F-07 planning drawdown, moved here from the MC gate in v0.3) | v0.3: one declared unit; v0.2's min() mixed risk and notional units and its own example read three ways (0.2% risk / 3.9× leverage / 8.9% notional) |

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
- **F-27 halt line:** each approved strategy carries
  `sizing.kill_line = f × mdd_p95` — its F-07 planning drawdown (95th-percentile MDD)
  **at its proposed size**; ≤ 25% of equity by construction because
  `f_dd = 25%/mdd_p95` is one of the sizing ceilings (01 §4.8). In v1.5, live MDD
  exceeding `kill_line` is the defined trigger for engaging the kill switch pending
  review (doc 04). Backtests/validation are **never** blocked by the kill
  (research ≠ execution).
- WebServer Risk tab is the only human engage/release path; release requires
  reason + actor (02 §3.4).

## 9. Change log (F-26)

| Date | Change | Reason |
|---|---|---|
| 2026-12-03 | v0.1 created | proposal approved; detailed design requested |
| 2026-12-03 | **v0.2 — review fixes:** MC gate split (shuffle→MDD, block bootstrap→wealth/edge; prob-profit tautology removed); DoF gate replaced by DSR + PBO with `trial_ledger`; benchmark gate (beta-matched B&H, IR) added; single-big-win gate added (F-09 #4); sizing reworked to risk-per-trade (F-13 = 1% risk, F-12 = min(half-Kelly, cap)); strategy params re-expressed in **days** + Kestner ATR/z-normalized; WFA windows per F-05 presets (intraday 1y/3m, daily 2y/6m); per-timeframe trade floors; slippage "measurement" claim withdrawn (floor = disclosed assumption; real measurement = v1.5 fill loop); rule numbers reconciled to FIRM_RULES (proposal's F-10/F-11/F-17 citations corrected); S1/S5/S6 scope reconciled (long-only v1; S5 excluded with criteria; S6 data-gated); NSE benchmark = tradable asset, NIFTY 50 = regime label only; **all thresholds pre-registered in §6, frozen for v1** | review of v0.1: statistical core flaws (MC tautology, vacuous DoF, no benchmark, sizing disconnect, doc inconsistencies) |
| 2026-12-03 | **v0.3 — statistical-core corrections (second review):** (1) **DSR formula fixed** — per-period Sharpe units made explicit; S₀ = √Var(trial SRs) × ((1−γ)Φ⁻¹(1−1/N) + γΦ⁻¹(1−1/(N·e))), γ = 0.5772 (v0.2 used a constant 0.7979 in place of γ = 0.5772 and omitted the √Var scale — with per-bar trial-Sharpe variance ≪ 1, S₀ came out orders of magnitude too *large*, so DSR ≈ 0 for any realistic candidate and the gate would reject *everything* (a constant on the O(1) scale subtracted from an O(0.01) Sharpe, then amplified by √T)); N=1 → S₀ = 0 exactly; (2) **trial Sharpes measured on the gate (stitched-OOS) series** via cached backtrader runs — v0.2's "recompute vectorized" path withdrawn (two implementations of the same strategy drift); (3) **PBO deferred to NA in v1** — correct Bailey et al. 2015 definition recorded (v0.2's "discordant pairs" was a different statistic); needs N×S ≥ 16 splits of extra engine runs; DSR already consumes the snooping count; (4) **ledger deduplicated** — UNIQUE (strategy, symbol, tf, params_hash) + `ON CONFLICT DO NOTHING`: identical params re-run = same trial (v0.2 allowed unlimited re-rows, inflating N); **every `POST /backtest/run` now writes manual rows** (v0.2 logged only pipeline runs — blind to UI poking); (5) **all gates evaluate one stitched-OOS candidate run** — v0.2's gate mix (base on full sample, WFE on stitched OOS, MC on base trades, benchmark on base series) was incoherent; WFA IS windows remain the selection domain and never touch the gate series; (6) **benchmark: t_alpha ≥ 2.0 added** (v0.2's IR-0.2 floor over 7y ≈ t 0.5 was not a significance test); IR/alpha kept as reported context; (7) **MC: MDD clause removed from the gate** — it passed by construction (f chosen before the check); becomes sizing input `f_dd = 25%/mdd_p95`; bootstrap `pnl_p5 > 0` is the sole MC gate; block length now in **bars** (v0.2 said "trades" — unit mismatch); (8) **sizing: all terms in one unit (notional/equity)** — v0.2's `min(1%/L, half-Kelly)` mixed risk units and notional units and was incoherent (its own example = 0.2% risk *or* 3.9× leverage depending on the reading); `L_max` = p95 of OOS losing trades (F-13 is a tail constraint; our fixed-exit strategies have no stop, so the median understates the worst case); worked example recomputed (risk budget binds at 21.7% notional; p95 loss ≈ 1.0% of equity; kill line ≈ 6%); (9) **regime: absent regime → NA with reason** (not FAIL); SMA split now 200-*day* (v0.2 said 200-bar — on 1h that is 8 days); (10) **WFA: grid ≤ 25 combos (was 40) + timing preflight probe** (measure one window × one combo, estimate the total, truncate to 2 windows with `wfa_truncated` flag or fail preflight); candidate = median-of-best with stability reported; (11) biases gate honestly labelled (survivorship clause is a disclosure, not a test) | second review of v0.2: DSR magnitude error; mixed units in sizing; gate-series incoherence; ledger inflation; PBO misdefinition; missing benchmark significance test; MC gate that could not fail; WFA runtime unmeasured |
| 2026-12-04 | **v0.4 — checked against the corpus:** (1) look-ahead leak removed: stitched OOS uses each window's own IS params, not the median across windows; (2) F-04 restored as a hard gate using Pardo's definition (lookbacks consume degrees of freedom); IS length derived from it; TSMOM 252d dropped; (3) Volume Reversal and 40/20 breakout restored to Kestner's rules; (4) WFE = annualized profit ratio (Pardo); (5) "López de Prado, Evaluation and Optimization" corrected to **Robert Pardo**; DSR/PBO marked external; (6) F-06 one-timescale case and F-08 absent regime now reject; hard-gate NA → needs_review; (7) Sharpes daily; bootstrap on daily PnL; sizing uses worst loss; no WFA truncation; `trade_sample` soft gate; correlation to breakout reported; deviations listed in §10 | v0.3 review against FIRM_RULES, digests and book text |
| 2026-12-04 | v0.4 addendum: validation profiles proposed (§11); knowledge-base attribution corrected to Pardo | request to alter settings from the UI for later testing |
| 2026-12-04 | benchmark t-test moved from hard to soft gate `benchmark_significance` (before any validation run) | user decision: three overlapping hard significance tests could approve nothing on the available data |
| 2026-12-05 | owner sign-off: D1–D7 accepted; DoF sample = daily closes; WFE floor 0.50; walk-forward expected-trade floor uses in-sample trade frequency (DEC-03); `regime` gate stays strict for filtered strategies (DEC-09) | decisions needed before building |

## 10. Deviations from FIRM_RULES and decisions (signed off 2026-12-05)

| # | Rule | What v1 does | Why |
|---|---|---|---|
| D1 | F-05 intraday 1y/3m | multi-day strategies on 1h/4h use IS ≥ 2y, OOS 6m | they are slow systems on fine bars; 1y IS fails F-04 |
| D2 | F-10 delisted instruments in universe | disclosed, not included | v1 is single-asset BTCUSDT; no delisted data |
| D3 | F-19 slippage measured | assumed floor in backtest; measured from v1.5 fills | no fills yet |
| D4 | F-20 intraday time filter | none | v1 strategies hold for days; crypto trades 24/7 |
| D5 | F-21 portfolio-first | gates judge strategies alone; correlation reported | portfolio gate is v1.5; the alpha gate may reject a useful diversifier |
| D6 | F-23 correlation drift, F-15 level 2 monthly screen | not in v1 | need a running strategy book (v1.5) |
| D7 | F-12 / F-13 | F-13 enforced on the worst observed loss | no stops; cannot bound future losses |

Decided 2026-12-04: the benchmark t-test is **soft** (`benchmark_significance`); DSR,
bootstrap and `alpha_ann > 0` stay hard.

Decided 2026-12-05: D1–D7 accepted; DoF sample basis is **daily closes**; WFE floor is
**0.50** (Pardo).

## 11. Configurable validation profiles (proposed 2026-12-04)

Settings can be changed from the UI for testing without weakening what "approved"
means. Gates read every value from a **profile**, never from constants.

**Profiles** are immutable and versioned; editing creates a new one.
- `baseline`: the §6 values and §10 choices. Read-only.
- **Exploratory:** any user-made profile. Runs show gate results but can **never**
  yield `approved` or feed the paper bridge.
- **Official:** a profile promoted with a name and reason (F-26). Only runs started
  **after** promotion count; earlier results are not reclassified.

| Class | Settings | Exploratory | Official |
|---|---|---|---|
| Research inputs | symbol, dates, timeframes, strategy param ranges (≤ grid cap), IS/OOS lengths, cost values, seed | free | free to set in the profile |
| Judgement thresholds | DSR, t_alpha, IR, WFE, PF, regime, single-trade, cost share, trade floors; each gate hard/soft; DoF sample basis (closes / OHLC) | free | allowed, with reason |
| FIRM_RULES limits | DoF < 10%, MC ≥ 10,000, ≥ 3 timescales, Kelly ≤ ½, risk ≤ 1%, F-06 and F-08 rejection | may be loosened | may only be tightened; loosening needs a FIRM_RULES change |
| Fixed in code | no look-ahead, next-bar-open fills, costs applied, append-only ledger, statistic formulas, no manual verdict override, live risk caps | not configurable | not configurable |

**Snooping control.** Every parameter combination run under any profile enters
`trial_ledger`. DSR does not count **threshold** shopping, so each report also shows how
many distinct profiles have been run on that symbol. Tuning thresholds until a known
result passes remains overfitting; promotion cannot undo that on already-seen data.

**Storage.**
```sql
CREATE TABLE IF NOT EXISTS validation_profiles (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    parent_id    TEXT,
    settings     JSONB NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('baseline','exploratory','official')),
    created_at   TIMESTAMP NOT NULL DEFAULT now(),
    created_by   TEXT NOT NULL,
    promoted_at  TIMESTAMP,
    reason       TEXT                       -- required on promotion
);
```
`validation_runs` gains `profile_id TEXT NOT NULL` and `run_class TEXT NOT NULL`
(fixed at enqueue). Promotion is the one permitted update to a profile row.

**API (TA Engine, proxied by WebServer):** `GET /validation/profiles`,
`POST /validation/profiles` (clone + changes; invalid values → 422),
`POST /validation/profiles/{id}/promote` (`actor`, `reason`).
`POST /validation/run` takes an optional `profile_id` (default `baseline`).

**Phasing.** Profile object, table and API belong to Phase A (cheap before gates are
written, costly to retrofit). The editor screen belongs to the UI phase. New *kinds* of
rule still need code.
