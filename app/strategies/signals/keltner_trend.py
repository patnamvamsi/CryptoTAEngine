"""TR-23: Keltner trend (file 16 §1). As TR-22 with ATR bands.

Rolling daily bars. mid = sma(TP, 60) with TP = (H+L+C)/3; bands mid ± 2 x ATR(60).
Flat: enter on a fresh close above the upper band. Long: exit on a close below mid.
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("ma_days", 60, (60,), "days"),
    ParamSpec("k", 2.0, (2.0,), "atr", float),
)
WARMUP_DAYS = 61


def keltner(h, l, c, n: int, k: float):
    mid = core.sma((h + l + c) / 3.0, n)
    width = k * core.atr(h, l, c, n)
    return mid - width, mid, mid + width


class KeltnerTrend(SignalModel):
    id = "keltner_trend"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        lo, mid, up = apply_daily(
            lambda d: keltner(d["high"].to_numpy(dtype="float64"), d["low"].to_numpy(dtype="float64"),
                              d["close"].to_numpy(dtype="float64"), int(p["ma_days"]), p["k"]),
            bars, self.bpd)
        return {"close": close, "lo": lo, "mid": mid, "up": up, "prev_close": core.lag(close, 1)}

    def decide(self, i, ind, pos, state):
        close = ind["close"][i]
        if pos.side == 0:
            up = ind["up"][i]
            if not np.isnan(up) and close > up and i >= 1 and ind["prev_close"][i] <= ind["up"][i - 1]:
                return Decision(1, "entry:fresh_cross")
            return Decision(0)
        if not np.isnan(ind["mid"][i]) and close < ind["mid"][i]:
            return Decision(0, "exit:below_mid")
        return Decision(1)
