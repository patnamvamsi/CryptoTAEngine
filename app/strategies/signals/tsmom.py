"""TR-05: time-series momentum."""
import numpy as np

from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (ParamSpec("lookback_days", 126, (63, 126), "days"),)
WARMUP_DAYS = 126


class TimeSeriesMomentum(SignalModel):
    id = "tsmom"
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
        return Decision(1 if ind["close"][i] > past else 0)
