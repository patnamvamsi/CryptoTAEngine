"""Freeze the forward-test candidates (README.md). Run once on 2026-12-25; output in candidates.json."""
import json, os, subprocess
SQL = r"""
with latest as (
  select distinct on (strategy, symbol, exchange, timeframe) *
  from validation_runs
  where status = 'completed' and kind = 'full' and run_class <> 'exploratory' and gate_report is not null
  order by strategy, symbol, exchange, timeframe, created_at desc)
select json_agg(x order by dsr desc) from (
  select id, strategy, symbol, exchange, timeframe, profile_id, code_sha, verdict,
    (select count(*) from jsonb_array_elements(gate_report) e where e->>'status'='FAIL' and (e->>'hard')::bool) hard_fails,
    (select string_agg(e->>'gate', ',') from jsonb_array_elements(gate_report) e where e->>'status'='FAIL' and (e->>'hard')::bool) failed,
    (select (e->>'actual')::float from jsonb_array_elements(gate_report) e where e->>'gate'='multiple_testing' and e->>'status'<>'NA') dsr,
    wfa_result->'windows'->-1->'params' params,
    request->'initial_capital' capital
  from latest) x
where hard_fails <= 1 and dsr >= 0.90
"""
out = subprocess.run(["docker", "exec", "timescaledb", "psql", "-U", "postgres", "-d", "market_data", "-Atc", SQL],
                     capture_output=True, text=True, check=True).stdout
rows = json.loads(out)
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "candidates.json")
json.dump(rows, open(path, "w"), indent=1, default=str)
for r in rows:
    print(r["id"][:8], r["strategy"], r["symbol"], r["exchange"], r["timeframe"], r["verdict"], r["failed"], round(r["dsr"], 3), r["params"], r["capital"])
