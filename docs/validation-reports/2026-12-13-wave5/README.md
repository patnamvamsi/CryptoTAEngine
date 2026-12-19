# Wave 5 (file 15): validations on ETHUSDT|BTCUSDT

Run 2026-12-12/13 on the live worker. Code: `e8ff1e4`. Profile: baseline. Symbol `ETHUSDT|BTCUSDT`
(a = ETH, b = BTC), 1d, 2018-01-01 → 2025-12-31.

Costs: `binance:perp`, with 10 bps commission, 5 bps slippage, and 3 bps/day funding on every open
leg (owner 2026-12-12).

| file | strategy | verdict |
|---|---|---|
| `rv_stretch_100.json` | SA-03 | rejected; gate Sharpe −0.33, 34 OOS trades |
| `rv_rsi.json` | SA-04b | rejected; gate Sharpe −0.17, 37 OOS trades (`multiple_testing` NA: the trial-cache race, since fixed) |
| `rv_stoch.json` | SA-04a | rejected; gate Sharpe −0.60, 101 OOS trades |
| `statarb_pairs.json` | SA-01 | preflight `insufficient_span`: 0 windows under the 7.5-year IS rule (kept by the owner) |

`funding_sensitivity.json` holds full-span base runs (2018-06-01 → 2026-01-01) at 0, 1.5 and 3 bps/day.
All three relative-value strategies lose money even at zero funding (−6% to −31%, MDD 52–59%):
the ETH/BTC ratio trended rather than reverted over this span.

**2026-12-20:** the owner moved funding to the short leg only (half the charge shown in these
reports). The verdicts stand: every strategy loses money even at zero funding.
