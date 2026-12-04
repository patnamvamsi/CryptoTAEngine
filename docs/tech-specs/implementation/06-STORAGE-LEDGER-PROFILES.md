# 06 — Storage, trial ledger, profiles

**Goal:** persistence for validation, the deduplicated count of everything ever tried,
and configurable-but-safe settings.

## 1. DDL

SQL file `app/validation/migrations/001_validation.sql`, idempotent; also mirrored as
SQLAlchemy models in `app/validation/store.py` on the existing
`data.storage.database.Base`. `main.py` and the Celery worker import `validation.store`
before `create_tables()`.

```sql
CREATE TABLE IF NOT EXISTS validation_profiles (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, parent_id TEXT,
  settings JSONB NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('baseline','exploratory','official')),
  created_at TIMESTAMP NOT NULL DEFAULT now(), created_by TEXT NOT NULL,
  promoted_at TIMESTAMP, promoted_by TEXT, reason TEXT);

CREATE TABLE IF NOT EXISTS validation_runs (
  id TEXT PRIMARY KEY, created_at TIMESTAMP NOT NULL DEFAULT now(), finished_at TIMESTAMP,
  strategy TEXT NOT NULL, symbol TEXT NOT NULL, exchange TEXT NOT NULL, timeframe TEXT NOT NULL,
  backtest_run_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('full','gates','wfa','montecarlo','timescale')),
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed')),
  stage TEXT, stage_note TEXT,
  profile_id TEXT NOT NULL, run_class TEXT NOT NULL CHECK (run_class IN ('baseline','exploratory','official')),
  request JSONB NOT NULL DEFAULT '{}', gate_report JSONB, wfa_result JSONB,
  benchmark_result JSONB, montecarlo_result JSONB, timescale_result JSONB,
  multiple_testing JSONB, sizing JSONB, base_reference JSONB,
  bias_disclosures JSONB NOT NULL DEFAULT '[]', sample_disclosure JSONB,
  variants_tested INTEGER, profiles_seen INTEGER, code_sha TEXT,
  verdict TEXT CHECK (verdict IN ('approved','rejected','needs_review')),
  verdict_by TEXT, verdict_reason TEXT, error_message TEXT);
CREATE INDEX IF NOT EXISTS idx_vr_strategy_symbol ON validation_runs (strategy, symbol);
CREATE INDEX IF NOT EXISTS idx_vr_status ON validation_runs (status);
CREATE INDEX IF NOT EXISTS idx_vr_created ON validation_runs (created_at);

CREATE TABLE IF NOT EXISTS validation_audit (
  id BIGSERIAL PRIMARY KEY, at TIMESTAMP NOT NULL DEFAULT now(),
  validation_id TEXT, profile_id TEXT, action TEXT NOT NULL, actor TEXT NOT NULL,
  reason TEXT NOT NULL, before JSONB, after JSONB);

CREATE TABLE IF NOT EXISTS trial_ledger (
  id BIGSERIAL PRIMARY KEY, created_at TIMESTAMP NOT NULL DEFAULT now(),
  strategy TEXT NOT NULL, symbol TEXT NOT NULL, exchange TEXT NOT NULL, timeframe TEXT NOT NULL,
  params JSONB NOT NULL, params_hash TEXT NOT NULL, sharpe_net DOUBLE PRECISION,
  context TEXT NOT NULL CHECK (context IN ('base_run','wfa_is','manual')),
  validation_id TEXT, first_run_id TEXT,
  CONSTRAINT uq_trial UNIQUE (strategy, symbol, timeframe, params_hash));
CREATE INDEX IF NOT EXISTS idx_tl_symbol ON trial_ledger (symbol, created_at);

CREATE TABLE IF NOT EXISTS trial_series_cache (
  trial_id BIGINT NOT NULL, span_start DATE NOT NULL, span_end DATE NOT NULL,
  cost_hash TEXT NOT NULL, code_version TEXT NOT NULL,
  daily_sharpe DOUBLE PRECISION NOT NULL, n_days INTEGER NOT NULL,
  PRIMARY KEY (trial_id, span_start, span_end, cost_hash, code_version));
```

Models must also work on SQLite for unit tests (use SQLAlchemy `JSON`, no
Postgres-only types in models).

## 2. Ledger — `app/validation/ledger.py`

```python
def canonical_params(strategy: str, params: dict) -> dict
def params_hash(params: dict) -> str
def record_trial(session, *, strategy, symbol, exchange, timeframe, params, context,
                 sharpe_net=None, validation_id=None, first_run_id=None) -> bool   # True if new
def count_trials(session, symbol) -> int
def list_trials(session, symbol) -> list[TrialRow]
```

- Canonical form: **all** parameters of the strategy with defaults filled; numbers
  normalised (`int` if integral, else `round(x,10)`); legacy strategies use their
  `STRATEGY_META` defaults and drop `position_size`, `printlog`.
- Hash: sha256 of `json.dumps(p, sort_keys=True, separators=(",",":"))`.
- Insert is `ON CONFLICT DO NOTHING` (dialect-specific insert for sqlite/postgres).
- `symbol` upper-cased. No update or delete function exists.
- **Writers:** (a) `run_backtest_task` after a successful run, `context='manual'`;
  (b) `run_optimization_task` and the `/optimize` background path, one row per
  evaluated combination, `manual`; (c) the validation pipeline (08).
- A ledger write failure fails the task (an unrecorded trial is not allowed).

## 3. Profiles — `app/validation/profiles.py`

`Profile` is a frozen pydantic model. `BASELINE_ID = "baseline"`, seeded at startup if
absent. Settings with baseline values and class:

| key | baseline | class | "tighter" means |
|---|---|---|---|
| `dof.max_ratio` | 0.10 | rule | lower |
| `dof.sample_basis` (`closes`/`ohlc`) | closes | judgement | closes |
| `dsr.min` | 0.95 | judgement | higher |
| `wfa.wfe_min` | 0.50 | judgement | higher |
| `wfa.oos_pf_min` | 1.0 | judgement | higher |
| `wfa.trade_floor` | `{"1m":100,"1h":40,"4h":20,"1d":10}` | judgement | higher |
| `wfa.expected_trade_fraction` | 0.5 | judgement | higher |
| `wfa.is_years_min` / `wfa.oos_months` | 2 / 6 | research | — |
| `wfa.grid_cap` | 25 | research | — |
| `wfa.runtime_ceiling_s` | 14400 | research | — |
| `benchmark.alpha_min` | 0.0 | judgement | higher |
| `benchmark.t_min` | 2.0 | judgement | higher |
| `benchmark.ir_report_floor` | 0.2 | judgement | higher |
| `mc.n_iter` | 10000 | rule (≥) | higher |
| `mc.seed` | 42 | research | — |
| `mc.pnl_p05_min` | 0.0 | judgement | higher |
| `timescale.frames` | `["1h","4h","1d"]` | rule (≥ 3) | superset |
| `timescale.min_positive` | 2 | rule | higher |
| `timescale.mdd_ratio_max` | 2.0 | judgement | lower |
| `regime.min_trades` / `regime.min_trades_1d` | 5 / 3 | judgement | higher |
| `regime.pf_best_min` / `regime.pf_worst_min` | 1.0 / 0.3 | judgement | higher |
| `regime.require_both` | true | rule | true |
| `single_trade.max_share` | 0.50 | judgement | lower |
| `costs.pf_min` / `costs.max_cost_share` | 1.0 / 0.50 | judgement | higher / lower |
| `trade_sample.min` | 30 | judgement | higher |
| `sizing.risk_per_trade` | 0.01 | rule (≤) | lower |
| `sizing.kelly_fraction` | 0.5 | rule (≤) | lower |
| `sizing.dd_budget` | 0.25 | judgement | lower |
| `sizing.leverage_cap` | 1.0 | judgement | lower |
| `costs.profile_overrides` | `{}` | research | — |
| `gates.hard` | list in 07 §1 | judgement | superset |

```python
def validate_settings(settings, status) -> list[str]
# unknown key, wrong type, mc.n_iter < 1000 -> error for any status
# status official: every "rule" key must be equal to or tighter than baseline
def clone(parent, changes, name, actor) -> Profile          # status exploratory
def promote(session, profile_id, actor, reason)             # reason >= 10 chars; validates as official
```

`mc.n_iter` below 10,000 is allowed only for exploratory profiles. Profiles are never
edited; promotion is the only update and writes `validation_audit`.
`run_class` is copied from the profile status **when the run is queued**.

**Not configurable:** no-look-ahead, next-open fills, costs applied, append-only
ledger, statistic formulas, no verdict override beyond `needs_review → approved`.

## 4. Acceptance tests (`tests/unit/test_ledger_profiles.py`, SQLite)

| ID | Test | Expected |
|---|---|---|
| AT-06.1 | record `tsmom` `{}` then `{"lookback_days":126}` | second returns False; count 1 |
| AT-06.2 | `126` vs `126.0` | same hash |
| AT-06.3 | same params, other timeframe | new row |
| AT-06.4 | trials of two strategies on one symbol | `count_trials` = both |
| AT-06.5 | module has no update/delete path (inspect public names; attempt ORM delete in service code is absent) | pass |
| AT-06.6 | run manual backtest task with fake provider | one `manual` row, canonical params |
| AT-06.7 | baseline settings | equal the table above |
| AT-06.8 | exploratory clone `dsr.min=0.5`, `sizing.risk_per_trade=0.05` | accepted |
| AT-06.9 | promote the AT-06.8 profile | rejected: rule `sizing.risk_per_trade` loosened |
| AT-06.10 | promote with `dsr.min=0.90` only, reason given | official; audit row |
| AT-06.11 | promote with 3-character reason | rejected |
| AT-06.12 (integration) | run migration twice on Postgres | no error; tables present |
