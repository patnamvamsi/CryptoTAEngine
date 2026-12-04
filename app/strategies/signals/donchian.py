"""TR-01: channel breakout on closes (Kestner 40/20), long side."""
from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("entry_days", 40, (20, 30, 40, 50, 60), "days"),
    ParamSpec("exit_days", 20, (10, 15, 20, 25, 30), "days"),
)
WARMUP_DAYS = 60


class DonchianBreakout(SignalModel):
    id = "donchian_breakout"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {
            "close": close,
            "hi": core.prior_max(close, self.n(self.params["entry_days"])),
            "lo": core.prior_min(close, self.n(self.params["exit_days"])),
        }

    def decide(self, i, ind, pos, state):
        close = ind["close"][i]
        if pos.side == 0:
            if close > ind["hi"][i]:   # False while hi is NaN
                return Decision(1, "entry:breakout")
            return Decision(0)
        if close < ind["lo"][i]:
            return Decision(0, "exit:channel")
        return Decision(pos.side)
