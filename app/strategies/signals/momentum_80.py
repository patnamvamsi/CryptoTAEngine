"""TR-04: 80-day time-series momentum (Kestner Ch.7). Fixed lookback, no grid."""
import numpy as np

from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (ParamSpec("lookback_days", 80, (80,), "days"),)
WARMUP_DAYS = 80


class Momentum80(SignalModel):
    id = "momentum_80"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {"close": close, "past": core.lag(close, self.n(self.params["lookback_days"]))}

    def decide(self, i, ind, pos, state):
        past = ind["past"][i]
        if np.isnan(past):
            return Decision(pos.side)          # warm-up: no change
        close = ind["close"][i]
        if close > past:
            state["target"] = 1
        elif close < past:
            state["target"] = 0
        # equal: unchanged (the book's sign rule holds the previous target)
        return Decision(state.get("target", 0))
