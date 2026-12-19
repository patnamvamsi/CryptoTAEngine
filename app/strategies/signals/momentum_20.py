"""TR-03: 20-day momentum sign (file 16 §1). Same rule as TR-04 with a 20-day lookback."""
import numpy as np

from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (ParamSpec("lookback_days", 20, (20,), "days"),)
WARMUP_DAYS = 20


class Momentum20(SignalModel):
    id = "momentum_20"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {"close": close, "past": core.lag(close, self.n(self.params["lookback_days"]))}

    def decide(self, i, ind, pos, state):
        past = ind["past"][i]
        if np.isnan(past):
            return Decision(pos.side)
        close = ind["close"][i]
        if close > past:
            state["target"] = 1
        elif close < past:
            state["target"] = 0
        return Decision(state.get("target", 0))     # equal: unchanged
