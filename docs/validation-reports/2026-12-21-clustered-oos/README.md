# Clustered trial count, BTC re-runs and ETH/XRP out of sample (2026-12-20/21)

Engine at `e1578c5` (clustered multiple-testing count, rho >= 0.7). Database `market_data`.
1d, binance, end 2025-12-31; start 2017-08-17 (BTC, ETH) and 2018-05-04 (XRP). Gate span
2020-01-01 → 2026-01-01. Sharpes annualised with sqrt(365) from the daily gate series.

| Run | Sharpe | Buy-and-hold Sharpe | alpha (t) | Max DD (B&H) | N eff / raw | DSR | Failed gates |
|---|---|---|---|---|---|---|---|
| BTC keltner_trend | 1.21 | 0.99 | 0.229 (1.90) | 30% (77%) | 25 / 165 | ~0 | multiple_testing, benchmark_significance, timescale_consistency, trade_sample |
| BTC momentum_20 | 1.02 | 0.99 | 0.144 (1.15) | 59% (77%) | 25 / 165 | ~0 | multiple_testing, benchmark_significance |
| ETH keltner_trend | 0.82 | 1.05 | 0.096 (0.59) | 58% (79%) | 6 / 14 | 0.70 | multiple_testing, wfa, montecarlo, benchmark_significance, timescale_consistency, trade_sample |
| ETH momentum_20 | 0.91 | 1.05 | 0.091 (0.54) | 81% (79%) | 6 / 16 | 0.79 | multiple_testing, wfa, montecarlo, benchmark_significance |
| XRP keltner_trend | 0.42 | 0.89 | −0.105 (−0.46) | 85% (83%) | 1 / 4 | 0.83 | multiple_testing, benchmark, montecarlo, regime, single_trade, benchmark_significance, timescale_consistency, trade_sample |
| XRP momentum_20 | 0.71 | 0.90 | 0.067 (0.29) | 78% (83%) | 1 / 7 | 0.96 (pass) | montecarlo, single_trade, benchmark_significance |

All six are rejected. Neither strategy carries its BTC edge to ETH or XRP: Sharpe is below
buy-and-hold on both, alpha t-stats are under 0.6, and Monte Carlo fails on all four.

## Findings about the clustered count
- **BTC:** clustering lowers N from 165 to 25 but raises the trial variance (0.0084 →
  0.031), so S0 rises from 0.247 to 0.353 daily. The spread is set by eight luxor/30m
  trials (daily Sharpe −0.35 to −0.42, cost-dominated). They correlate below 0.7 with each
  other and form 6 of the 25 clusters. For reference: S0 with an outlier-robust (MAD)
  variance is 0.078; without luxor, about 0.05. keltner (0.063) would fail DSR 0.95 in
  every variant.
- **Small ledgers:** when every trial falls into one cluster (XRP), the trial variance is 0,
  so S0 = 0 and the DSR reduces to the probability that Sharpe > 0. XRP momentum_20 passes
  the gate this way with 7 raw trials. Owner decision pending on a floor.

## Database repairs on `market_data` (owner-approved 2026-12-21)
`market_data` was copied from `market_data_dev1` without most constraints, indexes and the
trial ledger's id counter. Restored for engine tables only: `restore_engine_constraints.sql`
(definitions copied from dev1; `live_trades.order_id` unique left for the owner) and
`setval('trial_ledger_id_seq', max(id))` (it was at 61; max id 760). Failed runs from
before the repairs are not included here.
