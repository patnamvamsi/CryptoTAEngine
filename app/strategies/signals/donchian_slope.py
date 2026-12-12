"""TR-19 donchian_slope (Pruitt Ch.7), 1d, parameters in bars.

flat : if the least-squares slope of the last 14 closes is positive, buy stop at the
       highest high of the last 20 bars (including the current one).
long : stop = entry - 3*ATR10[entry]; once best - entry >= 5*ATR10[entry],
       stop = max(stop, best - 2*ATR10[entry]); sell stop at stop.
`best` = highest high since entry (the spec's "best_close" in the arming test is read as
this `best`). ATR10[entry] = ATR at the bar whose price filled the entry. Long only.
"""
import numpy as np

from indicators import core
from strategies.signals.base import ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, buy_stop, linreg_slope, orders, running_high_since, sell_stop

PARAMS = (
    ParamSpec("channel", 20, (20,), "bars"),
    ParamSpec("slope_len", 14, (14,), "bars"),
    ParamSpec("atr_len", 10, (10,), "bars"),
    ParamSpec("stop_atr", 3.0, (3.0,), "atr", float),
    ParamSpec("arm_atr", 5.0, (5.0,), "atr", float),
    ParamSpec("trail_atr", 2.0, (2.0,), "atr", float),
)
WARMUP_DAYS = 20


class DonchianSlope(SignalModel):
    id = "donchian_slope"
    defaults = defaults_of(PARAMS)
    uses_orders = True

    def validate(self):
        if self.params["slope_len"] < 2:
            raise ValueError("donchian_slope: slope_len must be at least 2")

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        close = bars["close"].to_numpy(dtype="float64")
        return {"high": high,
                "channel": core.rolling_max(high, p["channel"]),
                "slope": linreg_slope(close, p["slope_len"]),
                "atr": core.atr(high, low, close, p["atr_len"])}

    def decide(self, i, ind, pos, state):
        p = self.params
        if not pos.side:
            if ind["slope"][i] > 0 and not np.isnan(ind["channel"][i]):
                return orders(buy_stop(ind["channel"][i], "entry:channel"))
            return NO_ORDERS
        atr = ind["atr"][pos.entry_index]
        if np.isnan(atr):
            return NO_ORDERS
        best = running_high_since(ind["high"], state, pos, i)
        stop = pos.entry_price - p["stop_atr"] * atr
        tag = "exit:stop"
        if best - pos.entry_price >= p["arm_atr"] * atr:
            trail = best - p["trail_atr"] * atr
            if trail > stop:
                stop, tag = trail, "exit:trail"
        return orders(sell_stop(pos, stop, tag))
