"""TR-16: MACD cross (file 16 §1). Rolling daily macd(12, 26, 9); long while macd > signal.
Distinct from the legacy Backtrader `macd` strategy."""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("fast_days", 12, (12,), "days"),
    ParamSpec("slow_days", 26, (26,), "days"),
    ParamSpec("signal_days", 9, (9,), "days"),
)
WARMUP_DAYS = 35          # slow EMA, then the signal EMA of the line


class MacdCross(SignalModel):
    id = "macd_cross"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        line, signal, hist = apply_daily(
            lambda d: core.macd(d["close"].to_numpy(dtype="float64"), int(p["fast_days"]),
                                int(p["slow_days"]), int(p["signal_days"])), bars, self.bpd)
        return {"macd": line, "signal": signal, "hist": hist}

    def decide(self, i, ind, pos, state):
        hist = ind["hist"][i]
        if np.isnan(hist):
            return Decision(pos.side)
        return Decision(1, "state:macd_above") if hist > 0 else Decision(0, "state:macd_not_above")
