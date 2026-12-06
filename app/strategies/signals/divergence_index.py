"""MR-06: divergence index (Kestner Ch.8). Rolling daily bars.

d = close - close[-1]; di = momentum(close, fast) * momentum(close, slow) /
std(d, slow, ddof=1)^2 (sd 0 -> NaN). Flat: entry if di < level and
momentum_slow > 0. Long: exit if di < level and momentum_slow < 0, or the
max-hold expires. ADAPT: the book gives entries only ("sell signals" at the
mirror condition), read here as stop-and-reverse; the max hold is ours, to bound
a position the mirror signal may never close.
"""
import math

import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("fast_days", 10, (10,), "days"),
    ParamSpec("slow_days", 40, (40,), "days"),
    ParamSpec("level", -10, (-10,), "index", float),
    ParamSpec("max_hold_days", 40, (40,), "days"),
)
WARMUP_DAYS = 41


class DivergenceIndex(SignalModel):
    id = "divergence_index"
    defaults = defaults_of(PARAMS)

    def _coerce(self, name, value, kind):
        # `level` is a signed threshold (default -10); the base guard rejects
        # non-positive values, so validate this one parameter separately.
        if name == "level":
            if isinstance(value, bool) or not isinstance(value, (int, float, np.number)):
                raise ValueError(f"{self.id}: parameter {name} must be a number")
            if not math.isfinite(value):
                raise ValueError(f"{self.id}: parameter {name} must be finite")
            return float(value)
        return super()._coerce(name, value, kind)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        di_arr, mom_slow_arr = apply_daily(self._daily, bars, self.bpd)
        return {"di": di_arr, "mom_slow": mom_slow_arr}

    def _daily(self, d):
        p = self.params
        close = d["close"].to_numpy(dtype="float64")
        diffs = np.concatenate(([np.nan], close[1:] - close[:-1]))
        sd = core.std(diffs, int(p["slow_days"]), ddof=1)
        mom_fast = core.momentum(close, int(p["fast_days"]))
        mom_slow = core.momentum(close, int(p["slow_days"]))
        with np.errstate(invalid="ignore", divide="ignore"):
            di = np.where(sd == 0, np.nan, mom_fast * mom_slow / (sd * sd))
        return di, mom_slow

    def decide(self, i, ind, pos, state):
        di = ind["di"][i]
        mom_slow = ind["mom_slow"][i]
        if pos.side == 0:
            if not np.isnan(di) and di < self.params["level"] and mom_slow > 0:
                return Decision(1, "entry:divergence")
            return Decision(0)
        # long: exit on the mirror condition, or when the max hold expires
        if not np.isnan(di) and di < self.params["level"] and mom_slow < 0:
            return Decision(0, "exit:mirror")
        if i - pos.entry_index + 1 >= self.n(self.params["max_hold_days"]):
            return Decision(0, "exit:max_hold")
        return Decision(1)
