-- Trial daily returns for the clustered multiple-testing count (owner decision 2026-12-20).
ALTER TABLE trial_series_cache ADD COLUMN IF NOT EXISTS returns BYTEA;
