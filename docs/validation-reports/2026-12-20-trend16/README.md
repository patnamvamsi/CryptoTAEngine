# File 16 trend batch and turtle re-run — 2026-12-20

Engine `08e6671` (trend batch) on `f8327d3`/`507c6eb`. Binance spot baseline costs, long only.

## Manual backtests (test (g)) — `manual/`
BTCUSDT 1d, 2019-01-01 → 2025-12-31, 10,000 initial, default parameters, `POST /backtest/run`.
Single in-sample runs, not validations.

| Strategy | Trades | Total return | Sharpe | Max DD | Profit factor |
|---|---|---|---|---|---|
| momentum_20 | 133 | +1719.6% | 0.90 | −59.1% | 1.46 |
| ma_single (200) | 30 | +867.7% | 0.72 | −64.4% | 2.80 |
| ma_dual (19,49) | 27 | +1324.9% | 0.83 | −57.7% | 2.20 |
| ma_triple (9,19,49) | 26 | +176.9% | 0.45 | −45.2% | 1.61 |
| keltner_trend | 21 | +1895.6% | 0.98 | −42.4% | 3.18 |
| macd_cross | 93 | +779.3% | 0.73 | −54.3% | 1.41 |
| turtle_s1 (stop on equity at entry) | 54 | +971.0% | 0.98 | −35.8% | 2.76 |
| turtle_s2 (stop on equity at entry) | 35 | +1957.3% | 1.05 | −35.0% | 3.47 |

## Full validations — `validation/`
BTCUSDT 1d, 2017-08-17 → 2025-12-31, baseline profile. OOS figures are from stitched walk-forward
segments; buy-and-hold over the same days has Sharpe 0.99 and max DD −76.6%.

| Strategy | Verdict | Chosen params | OOS Sharpe | OOS return | OOS trades | Failed gates |
|---|---|---|---|---|---|---|
| keltner_trend | rejected | defaults | 1.21 | +861% | 21 | multiple_testing, benchmark_significance (t 1.90), timescale_consistency, trade_sample |
| momentum_20 | rejected | defaults | 1.02 | +687% | 120 | multiple_testing, benchmark_significance (t 1.15) |
| macd_cross | rejected | defaults | 0.95 | +536% | 86 | multiple_testing, benchmark_significance (t 0.98) |
| ma_single | rejected | n = 39 | 0.70 | +28% | 21 | 7 gates |
| ma_dual | rejected | (19,49) | 0.33 | +31% | 30 | 7 gates |
| ma_triple | insufficient_span | — | — | — | — | dof 405 leaves 0 windows (2 needed), as file 16 expected |

`multiple_testing` fails for all of them: the deflated Sharpe is about 0, with 148–165 trials
in the ledger. keltner_trend comes closest. Its OOS max drawdown is −30.4% against buy and
hold's −76.6%, and its WFE is 0.63, but its alpha t-stat is 1.90 and it has only 21 trades.
