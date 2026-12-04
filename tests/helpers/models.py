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
