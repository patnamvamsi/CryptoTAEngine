"""MR-10: moving-average-envelope pullback (Pruitt Ch.3). Fixed parameters, no grid.

Rolling daily bars for %B, its smoothed average and ATR; the 200-day trend SMA is
computed on all bars (01 §3 day convention).
flat: entry if close > sma(trend) and smoothed %B < entry_level
long: exit if %B > exit_level  or  close < entry_price - stop_atr * atr_at_entry
ADAPT: the book's stop is $2,000 per point value; replaced by stop_atr × ATR.
The book evaluates the exit on the close; ours fills next open (framework rule).
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("entry_level", 0.25, (0.25,), "fraction", float),
    ParamSpec("trend_days", 200, (200,), "days"),
    ParamSpec("pb_days", 5, (5,), "days"),
    ParamSpec("pb_k", 2.0, (2.0,), "sigma", float),
    ParamSpec("smooth_days", 3, (3,), "days"),
    ParamSpec("exit_level", 0.75, (0.75,), "fraction", float),
    ParamSpec("stop_atr", 3.0, (3.0,), "atr", float),
    ParamSpec("atr_days", 20, (20,), "days"),
)
WARMUP_DAYS = 200


class MasPullback(SignalModel):
    id = "mas_pullback"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")

        def pb_and_m(d):
            c = d["close"].to_numpy(dtype="float64")
            pb = core.percent_b(c, int(p["pb_days"]), p["pb_k"])
            return pb, core.sma(pb, int(p["smooth_days"]))

        pb_arr, m_arr = apply_daily(pb_and_m, bars, self.bpd)
        atr_arr = apply_daily(
            lambda d: core.atr(d["high"].to_numpy(), d["low"].to_numpy(),
                               d["close"].to_numpy(), int(p["atr_days"])),
            bars, self.bpd)
        return {"close": close, "pb": pb_arr, "m": m_arr, "atr": atr_arr,
                "trend": core.sma(close, self.n(p["trend_days"]))}

    def decide(self, i, ind, pos, state):
        p = self.params
        close = ind["close"][i]
        if pos.side == 0:
            # NaN trend or NaN m compares False → no entry during warm-up
            if close > ind["trend"][i] and ind["m"][i] < p["entry_level"]:
                state["atr_at_entry"] = ind["atr"][i]
                return Decision(1, "entry:pullback")
            return Decision(0)
        # long: exit if %B > exit_level, or the ATR stop is breached
        if ind["pb"][i] > p["exit_level"]:
            return Decision(0, "exit:overbought")
        atr_entry = state.get("atr_at_entry")
        if atr_entry is not None and not np.isnan(atr_entry):
            if close < pos.entry_price - p["stop_atr"] * atr_entry:
                return Decision(0, "exit:stop")
        return Decision(1)
