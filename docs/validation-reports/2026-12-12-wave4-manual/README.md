# Wave 4 manual backtests (file 14, test (g)) — 2026-12-12

BTCUSDT, 2019-01-01 to 2025-12-31, initial capital 10,000, binance spot baseline costs,
long only, run through `POST /backtest/run` on the deployed engine (commit `cbf15dd`).
All six run on the order-level simulator (DEC-15). These are single in-sample runs at
default parameters, not validations: no walk-forward, no gates.

| Strategy | TF | Trades | Total return | Sharpe | Max DD | Profit factor |
|---|---|---|---|---|---|---|
| donchian_slope | 1d | 45 | +425.3% | 0.57 | −78.6% | 1.22 |
| turtle_s1 | 1d | 75 | +911.8% | 0.93 | −35.8% | 2.71 |
| turtle_s2 | 1d | 56 | +1479.7% | 0.99 | −39.1% | 3.43 |
| momentum_surge | 1d | 334 | +1622.3% | 0.86 | −61.5% | 1.26 |
| luxor | 30m | 1364 | −99.3% | −5.74 | −99.3% | 0.21 |
| narrow_range_day | 5m | 484 | −32.0% | −0.31 | −46.7% | 0.91 |

Full responses: `<strategy>.json`. Replay and MAE figures: `replay_1m_and_mae.json`.

## Notes

- **donchian_slope:** the −78.6% drawdown is real, not a stop failure. Losing trades exit at
  3×ATR10 below entry, and in 2021 that was about 20% of price (daily ATR 3,000–4,000).
- **turtle_s1 / turtle_s2, money stop:** the spec says capital = *initial* capital, so the stop
  distance is 2% × initial / current equity. On the first trade that is a 2% move, as the spec
  says. By the last trades equity was 10.1× (S1) and 15.8× (S2) the initial, so the money stop sat
  about 0.2% (S1) and 0.13% (S2) below entry, and most late trades were stopped out almost at
  once. Using current equity instead would keep it at 2%. **Owner decision; not changed.**
- **luxor:** fails on costs, as the spec predicted: a 0.3% stop against ~0.3% round-trip cost.
  1,364 trades lose 99.3%.
- **narrow_range_day:** built as boxed, with no stop before the scale-out. Maximum adverse
  excursion per trade (2019–2025, 484 trades): median 0.95%, 90th percentile 3.58%,
  99th 7.08%, worst 15.3%.

## AT-14.9: 1-minute replay against bar-only, 2024-01-01 to 2025-12-31

| Strategy | Bar-only trades / final / ambiguous bars | 1m replay trades / final / ambiguous bars |
|---|---|---|
| donchian_slope | 14 / 9,364.46 / 0 | 14 / 9,364.46 / 0 |
| turtle_s1 | 25 / 15,039.32 / 0 | 25 / 15,039.32 / 0 |
| turtle_s2 | 18 / 11,942.99 / 0 | 18 / 11,942.99 / 0 |
| momentum_surge | 102 / 12,719.96 / 0 | 102 / 12,719.96 / 0 |
| luxor | 325 / 3,346.94 / 84 | 308 / 4,014.59 / 2 |
| narrow_range_day | 135 / 8,693.90 / 2 | 135 / 8,693.90 / 0 |

Bar-only resolution is exact for the daily strategies on this data. Only `luxor` depends on it
materially: its tight attached stop and target are often touched in the same 30-minute bar.
Bar-only assumes the worst case for those bars, which costs about 20% of final equity
compared with the replay. Its validation should use the 1-minute replay.
