"""TR-02: Donchian-style breakout with an ATR stop measured from entry (Kestner Ch.8).

Entry as donchian_breakout (close > prior_max of the entry window). At the entry
decision the ATR is stored; the long exit is `close < prior_min(exit)` OR
`close < entry_price - stop_atr * atr_at_entry`. The stop is measured **from
entry** (book text; the digest's "trailing" is wrong). All exits are evaluated on
the close and filled next open.
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("entry_days", 40, (40,), "days"),
    ParamSpec("exit_days", 20, (20,), "days"),
    ParamSpec("atr_days", 20, (20,), "days"),
    ParamSpec("stop_atr", 2.0, (2.0,), "atr", float),
)
WARMUP_DAYS = 60


class BreakoutAtrStop(SignalModel):
    id = "breakout_atr_stop"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        atr = apply_daily(
            lambda d: core.atr(d["high"].to_numpy(), d["low"].to_numpy(),
                               d["close"].to_numpy(), int(p["atr_days"])),
            bars, self.bpd)
        return {"close": close,
                "hi": core.prior_max(close, self.n(p["entry_days"])),
                "lo": core.prior_min(close, self.n(p["exit_days"])),
                "atr": atr}

    def decide(self, i, ind, pos, state):
        close = ind["close"][i]
        if pos.side == 0:
            if close > ind["hi"][i]:   # False while hi is NaN
                state["atr"] = ind["atr"][i]
                return Decision(1, "entry:breakout")
            return Decision(0)
        # stop checked first (fixture note order)
        atr = state.get("atr")
        if atr is not None and not np.isnan(atr):
            if close < pos.entry_price - self.params["stop_atr"] * atr:
                return Decision(0, "exit:stop")
        if close < ind["lo"][i]:
            return Decision(0, "exit:channel")
        return Decision(pos.side)
