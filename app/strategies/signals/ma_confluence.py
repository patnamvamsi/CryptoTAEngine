"""TR-10: moving-average confluence (Kestner Ch.8). Fixed n_pairs, no grid.

count = #{ n in 1..n_pairs : sma(close,n) > sma(close,4n) }  (strict)
macs  = 100 * count / n_pairs, undefined until 4*n_pairs closes exist.
target = 1 if macs >= enter_level ; 0 if macs <= exit_level ; else unchanged.
"""
import numpy as np

from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("n_pairs", 20, (20,), "count"),
    ParamSpec("enter_level", 60, (60,), "percent", float),
    ParamSpec("exit_level", 40, (40,), "percent", float),
)
WARMUP_DAYS = 80          # 4 * n_pairs


class MaConfluence(SignalModel):
    id = "ma_confluence"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        n_pairs = int(self.params["n_pairs"])
        count = np.zeros(len(close))
        for n in range(1, n_pairs + 1):
            fast = core.sma(close, n)
            slow = core.sma(close, 4 * n)
            count += (fast > slow)          # NaN comparisons are False
        macs = 100.0 * count / n_pairs
        # undefined until 4*n_pairs closes exist (the longest window is 4*n_pairs)
        macs[: 4 * n_pairs - 1] = np.nan
        return {"macs": macs}

    def decide(self, i, ind, pos, state):
        macs = ind["macs"][i]
        if np.isnan(macs):
            return Decision(state.get("target", 0))
        if macs >= self.params["enter_level"]:
            state["target"] = 1
        elif macs <= self.params["exit_level"]:
            state["target"] = 0
        # in the hysteresis band: unchanged (flat if the first defined bar is in the band)
        return Decision(state.get("target", 0))
