"""Fixture signal models."""
import numpy as np

from strategies.signals.base import Decision, SignalModel


class Scripted(SignalModel):
    """Returns targets[i], whatever the position."""

    id = "scripted"

    def __init__(self, targets, exchange="binance", timeframe="1d"):
        self.targets = [int(t) for t in targets]
        super().__init__({}, exchange, timeframe)

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        return {"target": np.array(self.targets[: len(bars)])}

    def decide(self, i, ind, pos, state):
        return Decision(int(ind["target"][i]))


class OrderScript(SignalModel):
    """Issues the orders scripted for each bar: {bar index: tuple of Orders}."""

    id = "order_script"

    def __init__(self, script, exchange="binance", timeframe="1d", long_only=True, max_units=1, session=None):
        self.script = script
        self.long_only, self.max_units, self.session = long_only, max_units, session
        self.uses_orders = True
        super().__init__({}, exchange, timeframe)

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        return {}

    def decide(self, i, ind, pos, state):
        from strategies.signals.base import Decision
        return Decision(orders=tuple(self.script.get(i, ())))
