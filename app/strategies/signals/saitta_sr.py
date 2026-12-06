"""TR-15: Saitta SR phase machine (Kestner Ch.8). Rolling daily bars.

phase: +1 once close > sma(high, band); -1 once close < sma(low, band); else
unchanged (starts 0). Closes of the current phase are kept; when the phase
changes from -1, bottom = min(closes of the ended phase); from +1, top = max.
Flat: entry if top defined and close > top. Long: exit if bottom defined and
close < bottom. ADAPT: "price rises above" is read as the close.
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (ParamSpec("band_days", 20, (20,), "days"),)
WARMUP_DAYS = 200


class SaittaSr(SignalModel):
    id = "saitta_sr"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        phase_arr, top_arr, bottom_arr = apply_daily(self._machine, bars, self.bpd)
        return {"close": close, "phase": phase_arr, "top": top_arr, "bottom": bottom_arr}

    def _machine(self, d):
        band = int(self.params["band_days"])
        close = d["close"].to_numpy(dtype="float64")
        high = d["high"].to_numpy(dtype="float64")
        low = d["low"].to_numpy(dtype="float64")
        sh = core.sma(high, band)
        sl = core.sma(low, band)
        n = len(close)
        phase = np.zeros(n, dtype=np.int64)
        top = np.full(n, np.nan)
        bottom = np.full(n, np.nan)
        cur = 0
        cur_closes = []
        last_top = np.nan
        last_bottom = np.nan
        for i in range(n):
            p = cur
            if not np.isnan(sh[i]) and close[i] > sh[i]:
                p = 1
            elif not np.isnan(sl[i]) and close[i] < sl[i]:
                p = -1
            if p != cur:
                if cur == -1 and cur_closes:
                    last_bottom = min(cur_closes)
                elif cur == 1 and cur_closes:
                    last_top = max(cur_closes)
                cur_closes = []
                cur = p
            cur_closes.append(close[i])
            phase[i] = cur
            top[i] = last_top
            bottom[i] = last_bottom
        return phase, top, bottom

    def decide(self, i, ind, pos, state):
        close = ind["close"][i]
        if pos.side == 0:
            top = ind["top"][i]
            if not np.isnan(top) and close > top:
                return Decision(1, "entry:above_top")
            return Decision(0)
        bottom = ind["bottom"][i]
        if not np.isnan(bottom) and close < bottom:
            return Decision(0, "exit:below_bottom")
        return Decision(1)
