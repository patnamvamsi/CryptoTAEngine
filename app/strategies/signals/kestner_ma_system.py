"""TR-09: Kestner Ch.8 dual moving-average system (Kestner Ch.8).

Fixed short_days=20 / long_days=80, no grid. Two persistent sub-system states:
state(n) := +1 if close > sma(high,n) and the high-SMA is rising (slope lag L=n);
           -1 if close < sma(low,n) and the low-SMA is falling; else unchanged.
Entry (flat): state(short)==+1 and state(long)==+1. Exit (long): close < sma(low,long).
"""
import numpy as np

from indicators import core
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("short_days", 20, (20,), "days"),
    ParamSpec("long_days", 80, (80,), "days"),
)
WARMUP_DAYS = 160


class KestnerMaSystem(SignalModel):
    id = "kestner_ma_system"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        n_s = self.n(self.params["short_days"])
        n_l = self.n(self.params["long_days"])
        sh_s, sl_s = core.sma(high, n_s), core.sma(low, n_s)
        sh_l, sl_l = core.sma(high, n_l), core.sma(low, n_l)
        return {"close": close,
                "sh_s": sh_s, "sl_s": sl_s, "sh_s_lag": core.lag(sh_s, n_s),
                "sl_s_lag": core.lag(sl_s, n_s),
                "sh_l": sh_l, "sl_l": sl_l, "sh_l_lag": core.lag(sh_l, n_l),
                "sl_l_lag": core.lag(sl_l, n_l)}

    def _state(self, state, key, close_i, sh_i, sh_lag_i, sl_i, sl_lag_i):
        """Persistent sub-system state: +1 rising-through, -1 falling-through, else unchanged."""
        st = state.get(key, 0)
        if not np.isnan(sh_i) and not np.isnan(sh_lag_i):
            if close_i > sh_i and sh_i > sh_lag_i:
                st = 1
            elif close_i < sl_i and sl_i < sl_lag_i:
                st = -1
        state[key] = st
        return st

    def decide(self, i, ind, pos, state):
        close_i = ind["close"][i]
        st_s = self._state(state, "short", close_i, ind["sh_s"][i], ind["sh_s_lag"][i],
                           ind["sl_s"][i], ind["sl_s_lag"][i])
        st_l = self._state(state, "long", close_i, ind["sh_l"][i], ind["sh_l_lag"][i],
                           ind["sl_l"][i], ind["sl_l_lag"][i])
        if pos.side == 0:
            if st_s == 1 and st_l == 1:
                return Decision(1, "entry:both_up")
            return Decision(0)
        # long: exit if close < sma(low, long)
        if close_i < ind["sl_l"][i]:
            return Decision(0, "exit:below_low_ma")
        return Decision(1)
