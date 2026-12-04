"""TR-07: state-based moving average cross (DEC-10)."""
from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("fast_days", 10, (5, 10, 15, 20), "days"),
    ParamSpec("slow_days", 40, (20, 30, 40, 50, 60), "days"),
)
WARMUP_DAYS = 60


def fast_below_slow(params) -> bool:
    return params["fast_days"] < params["slow_days"]


class MovingAverageCross(SignalModel):
    id = "ma_cross"
    defaults = defaults_of(PARAMS)

    def validate(self):
        if not fast_below_slow(self.params):
            raise ValueError("ma_cross: fast_days must be less than slow_days")

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {
            "fast": core.sma(close, self.n(self.params["fast_days"])),
            "slow": core.sma(close, self.n(self.params["slow_days"])),
        }

    def decide(self, i, ind, pos, state):
        fast, slow = ind["fast"][i], ind["slow"][i]
        if fast > slow:
            return Decision(1, "state:fast_above")
        if fast < slow:
            return Decision(0, "state:fast_below")
        return Decision(pos.side)   # equal or NaN
