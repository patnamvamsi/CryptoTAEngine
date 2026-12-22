# Counter-trend 1d strategies under the final multiple-testing rule (2026-12-23)

BTCUSDT 1d, binance, start 2017-08-17, end 2025-12-31. Rule as of fd39d4f (clusters at
rho >= 0.7, robust spread, all-symbol cluster set when larger). All four rejected; 0 worker errors.

| Strategy | Catalogue | N (raw) | DSR | Failed gates |
|---|---|---|---|---|
| kestner_volume_reversal | MR-01 | 27 (165) | 0.001 | multiple_testing, wfa, benchmark, montecarlo, timescale, single_trade (+ soft: benchmark_significance, timescale_consistency) |
| oscillator_regime | MR-02 | 27 (165) | 0.13 | multiple_testing, montecarlo, regime, single_trade (+ soft: benchmark_significance, timescale_consistency, trade_sample) |
| mas_pullback | MR-10 | 28 (167) | 0.32 | multiple_testing, montecarlo, regime (+ soft: benchmark_significance, timescale_consistency, trade_sample) |
| divergence_index | MR-06 | 28 (169) | 0.03 | multiple_testing, montecarlo, regime (+ soft: benchmark_significance, timescale_consistency, trade_sample) |

PBO is NA on all four. mas_pullback formed a new cluster (N 27 -> 28), which now applies to
every symbol. MR-02 was catalogued as expected to be rejected (reproducing a negative book result).
