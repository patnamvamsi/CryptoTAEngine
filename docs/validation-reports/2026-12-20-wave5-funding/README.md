# Wave 5 re-validation on stored funding (D-05) — 2026-12-20

ETHUSDT|BTCUSDT (a = ETH, b = BTC), 1d, 2018-01-01 → 2025-12-31, baseline profile, engine
`f8327d3`. Same runs as `2026-12-13-wave5/`, but short legs now pay the stored Binance 8-hourly
funding rates instead of a flat 3 bps/day. No bar fell back to the flat rate.

| Strategy | Verdict | OOS Sharpe (ann.) | OOS return | Max DD | OOS trades | Funding paid | Was (flat 3 bps/day) |
|---|---|---|---|---|---|---|---|
| rv_stretch_100 | rejected | 0.21 | +10.8% | −50.6% | 34 | −1,437 | −0.33 |
| rv_rsi | rejected | 0.36 | +42.7% | −50.3% | 37 | −4,976 | −0.17 |
| rv_stoch | rejected | 0.08 | −7.7% | −43.8% | 101 | −4,175 | −0.60 |

A negative funding figure means the short legs **received** money. On ETH and BTC, longs paid
shorts on average: 3.1–3.9 bps/day over 2019–2026 (`funding_data_checks.json`). So the flat
default had the sign wrong for a perp short, and that swing is most of the change in Sharpe.

None passes. All three fail `multiple_testing` (DSR about 0 with N = 141 trials), `wfa`
(WFE 0.27–0.43), `montecarlo` and `benchmark_significance` (t(alpha) 0.19–0.84). Most of each
strategy's edge is carry, not the spread signal: a short perp held during bullish funding
regimes earns it whatever the signal says.
