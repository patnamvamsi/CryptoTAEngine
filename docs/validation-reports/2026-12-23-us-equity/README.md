# First us_equity validations (2026-12-23)

| Run | Result |
|---|---|
| SPY keltner_trend 1d, 2005-01-03 to 2025-12-31 | rejected: DSR ~0 (N=28, S0 0.0797), benchmark t = -0.01, Monte Carlo. Timescale (1h/4h/1d), regime (SPY), costs and WFA pass |
| AAPL keltner_trend 1d from 2012 | refused at preflight: probable splits 2014-06-09 (7:1) and 2020-08-31 (4:1); prices are not adjusted |
| `SPY_keltner_trend_stale_pool.json` | the first SPY run, made before the trial cache was rebuilt (the US edits to execution_sim changed every trial's code version), so its pool was empty: N=1, S0=0, DSR 0.82. Superseded |
| `*_cache_rebuild.json` | keltner_trend on BTC/ETH/XRP re-run to refill the trial cache; all rejected as before |
