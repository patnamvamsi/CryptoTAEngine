"""TR-22: Bollinger trend cross (Pruitt Ch.2/3).

All bars on 1d; rolling daily on intraday. (lo, mid, up) = bollinger(close,
ma_days, k). Flat: entry if close > up and close[-1] <= up[-1] (fresh cross).
Long: exit if close < mid. ADAPT: the dollar-stop variants and the walk-forward
case (TR-22b) are not built.
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("ma_days", 60, (20, 60), "days"),
    ParamSpec("k", 2.0, (2.0,), "sigma", float),
)
WARMUP_DAYS = 60


class BollingerTrend(SignalModel):
    id = "bollinger_trend"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        lo_arr, mid_arr, up_arr = apply_daily(
            lambda d: core.bollinger(d["close"].to_numpy(dtype="float64"),
                                     int(p["ma_days"]), p["k"]),
            bars, self.bpd)
        return {"close": close, "lo": lo_arr, "mid": mid_arr, "up": up_arr,
                "prev_close": core.lag(close, 1)}

    def decide(self, i, ind, pos, state):
        close = ind["close"][i]
        if pos.side == 0:
            up = ind["up"][i]
            # fresh cross: today's close above the upper band, yesterday's not
            if not np.isnan(up) and close > up:
                if i >= 1 and ind["prev_close"][i] <= ind["up"][i - 1]:
                    return Decision(1, "entry:fresh_cross")
            return Decision(0)
        if not np.isnan(ind["mid"][i]) and close < ind["mid"][i]:
            return Decision(0, "exit:below_mid")
        return Decision(1)
