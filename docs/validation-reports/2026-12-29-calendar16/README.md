# File 16 calendar rules — 2026-12-29

Owner named SE-01, SE-02, SE-04 and SE-05 on 2026-12-29. Engine `eb0ab33`
(`app/strategies/signals/calendar_rules.py`). Long only, defaults only (one grid point each).

| id | strategy | bars | how it trades |
|---|---|---|---|
| SE-01 | `seasonal_index` | 1d | (month, day) index from earlier years only: mean 5-day return × fraction positive, scaled by max \|v\| (ADAPT). Buy below −0.20 under sma(10), hold 5 bars. Needs 4 earlier years of samples. |
| SE-02 | `day_of_week` | 1d | Long over Monday and Wednesday sessions, close to close (market-on-close orders). |
| SE-04 | `day_of_month` | 1d | Long over sessions dated the 1st–5th and 27th–31st, close to close. |
| SE-05 | `last_bar_of_month` | 1h | First trading day of a month, prior day down > 0.2% and price below the day's open one bar before the close: buy the close; out at the open of day 5 or on a 3 × ATR20 stop (ADAPT). |

Not built: SE-01's bond variant, SE-04's 12–18 variant, SE-05's mirrored short, and any other
SE-02 day-set (each would be a further trial).

Choices a reviewer should know:
- "Buy on the close before Monday" is a close order placed one session earlier; the dates of the
  next two sessions come from the venue calendar (NYSE for US venues, NSE for zerodha, every day
  for crypto), not from later bars.
- SE-05's "close < open" is read at the bar before the session's last bar, so the order can be
  placed before the close. That is why it runs on 1h, not 1d.
- dof: SE-01 1464 (its lookback is four years of earlier seasons), so a walk-forward will be
  `insufficient_span` under the baseline profile; SE-02 and SE-04 2; SE-05 24.

## Manual backtests (test (g)) — `manual/`
BTCUSDT, 2019-01-01 → 2025-12-31, 10,000 initial, default parameters, `POST /backtest/run`,
Binance spot baseline costs. Single in-sample runs, not validations.

| Strategy | Bars | Trades | Total return | Sharpe | Max DD | Profit factor | Win rate |
|---|---|---|---|---|---|---|---|
| seasonal_index | 1d | 13 | +26.5% | 0.08 | −10.6% | 2.48 | 53.8% |
| day_of_week | 1d | 729 | +134.8% | 0.36 | −71.4% | 1.07 | 47.6% |
| day_of_month | 1d | 85 | +398.1% | 0.65 | −46.7% | 1.43 | 62.4% |
| last_bar_of_month | 1h | 20 | +25.0% | 0.06 | −11.0% | 2.67 | 60.0% |

seasonal_index trades only from 2021-09 (BTCUSDT data starts 2017-08; it needs four earlier
years). `last_bar_of_month.json` keeps one equity point per day (the API returns hourly).
No validation has been run: the rules were built, not tested for approval.
