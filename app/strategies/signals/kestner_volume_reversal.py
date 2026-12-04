"""MR-01: a large fall on shrinking volume reverts (Kestner Ch.8), long side only."""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("k", 1.0, (1.0, 1.5, 2.0), "sigma", float),
    ParamSpec("relvol_max", 0.75, (0.65, 0.75, 0.85), "ratio", float),
    ParamSpec("move_days", 5, (5,), "days"),
    ParamSpec("sigma_days", 100, (100,), "days"),
    ParamSpec("hold_days", 5, (5,), "days"),
)
WARMUP_DAYS = 105


class KestnerVolumeReversal(SignalModel):
    id = "kestner_volume_reversal"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        volume = bars["volume"].to_numpy(dtype="float64")
        move_bars = self.n(self.params["move_days"])
        sigma_days = self.params["sigma_days"]
        sigma = apply_daily(
            lambda d: core.std(core.simple_return(d["close"].to_numpy(), 1), sigma_days, ddof=1),
            bars, self.bpd)
        recent = core.sma(volume, move_bars)
        before = core.lag(recent, move_bars)
        with np.errstate(invalid="ignore", divide="ignore"):
            vol_ratio = np.where(before > 0, recent / before, np.nan)
        return {"move": core.simple_return(close, move_bars), "sigma": sigma, "vol_ratio": vol_ratio}

    def decide(self, i, ind, pos, state):
        if pos.side == 0:
            big_fall = ind["move"][i] < -self.params["k"] * ind["sigma"][i]
            if big_fall and ind["vol_ratio"][i] < self.params["relvol_max"]:
                return Decision(1, "entry:quiet_fall")
            return Decision(0)
        # Signals are ignored while long; the position lasts exactly hold bars.
        if i - pos.entry_index + 1 >= self.n(self.params["hold_days"]):
            return Decision(0, "exit:time")
        return Decision(pos.side)
