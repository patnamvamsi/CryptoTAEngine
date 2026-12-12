"""TR-27 momentum_surge (Pardo Ch.3), 1d, parameters in bars.

r3 = sma(high - low, 3)
flat: buy stop at close + 0.55*r3
long: sell stop at close - 0.75*r3   (long only: an exit; the book reverses)
"""
import numpy as np

from indicators import core
from strategies.signals.base import ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, buy_stop, orders, sell_stop

PARAMS = (
    ParamSpec("range_len", 3, (3,), "bars"),
    ParamSpec("entry_mult", 0.55, (0.55,), "range", float),
    ParamSpec("exit_mult", 0.75, (0.75,), "range", float),
)
WARMUP_DAYS = 3


class MomentumSurge(SignalModel):
    id = "momentum_surge"
    defaults = defaults_of(PARAMS)
    uses_orders = True

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        return {"close": bars["close"].to_numpy(dtype="float64"),
                "range": core.sma(high - low, self.params["range_len"])}

    def decide(self, i, ind, pos, state):
        r = ind["range"][i]
        if np.isnan(r):
            return NO_ORDERS
        close = ind["close"][i]
        if not pos.side:
            return orders(buy_stop(close + self.params["entry_mult"] * r, "entry:surge"))
        return orders(sell_stop(pos, close - self.params["exit_mult"] * r, "exit:surge"))
