-- Validation storage (IMP-06 §1). Idempotent.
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
