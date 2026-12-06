"""TR-11: new volatility breakout (Kestner Ch.12). Rolling daily bars.

d = close - close[-1]; sigma = std(d, sigma_days, ddof=1). For each x in
x_min..x_max (ascending, so the longest x wins): mv = close - close[-x];
th = num * sqrt(x) * sigma; sig = +1 if mv > th, -1 if mv < -th, else unchanged.
Flat: entry if sig == +1; state.best = close. Long: best tracks bar closes;
exit if sig == -1 or close < best - trail_sigma * sigma (current sigma).
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("num", 1.0, (1.0, 1.5, 2.0), "sigma", float),
    ParamSpec("x_min", 5, (5,), "count"),
    ParamSpec("x_max", 20, (20,), "count"),
    ParamSpec("sigma_days", 100, (100,), "days"),
    ParamSpec("trail_sigma", 2.0, (2.0,), "sigma", float),
)
WARMUP_DAYS = 101


class NewVolatilityBreakout(SignalModel):
    id = "new_volatility_breakout"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        sig_arr, sigma_arr = apply_daily(self._daily, bars, self.bpd)
        return {"close": close, "sig": sig_arr, "sigma": sigma_arr}

    def _daily(self, d):
        p = self.params
        close = d["close"].to_numpy(dtype="float64")
        diffs = np.concatenate(([np.nan], close[1:] - close[:-1]))
        sigma = core.std(diffs, int(p["sigma_days"]), ddof=1)
        sig = np.zeros(len(close))
        for x in range(int(p["x_min"]), int(p["x_max"]) + 1):
            mv = close - core.lag(close, x)
            th = p["num"] * np.sqrt(x) * sigma
            sig = np.where(mv > th, 1.0, np.where(mv < -th, -1.0, sig))
        return sig, sigma

    def decide(self, i, ind, pos, state):
        sig = ind["sig"][i]
        close = ind["close"][i]
        if pos.side == 0:
            if sig == 1:
                state["best"] = close
                return Decision(1, "entry:sig_up")
            return Decision(0)
        # long: best tracks bar closes; exit on sig == -1 or the trail breach
        best = state.get("best")
        state["best"] = close if best is None else max(best, close)
        if sig == -1:
            return Decision(0, "exit:sig_down")
        sigma = ind["sigma"][i]
        if not np.isnan(sigma) and close < state["best"] - self.params["trail_sigma"] * sigma:
            return Decision(0, "exit:trail")
        return Decision(1)
