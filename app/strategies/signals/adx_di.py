"""TR-18: ADX/DI trend entry with a weak-ADX fallback exit (Pruitt Ch.2).

Rolling daily bars. strong = adx > adx_level. Flat: entry if strong and
+DI > -DI. Long: if strong, exit when -DI > +DI; when not strong, exit when
close < prior_min(close, exit_lookback). All exits are evaluated on the close
and filled next open.
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("adx_days", 14, (14,), "days"),
    ParamSpec("adx_level", 35, (35,), "index", float),
    ParamSpec("exit_lookback", 3, (3,), "days"),
)
WARMUP_DAYS = 100


class AdxDi(SignalModel):
    id = "adx_di"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        adx_arr, pdi_arr, mdi_arr, lo_arr, close_arr = apply_daily(
            self._daily, bars, self.bpd)
        return {"adx": adx_arr, "pdi": pdi_arr, "mdi": mdi_arr,
                "lo": lo_arr, "close": close_arr}

    def _daily(self, d):
        p = self.params
        close = d["close"].to_numpy(dtype="float64")
        adx, pdi, mdi = core.adx(d["high"].to_numpy(), d["low"].to_numpy(),
                                  close, int(p["adx_days"]))
        lo = core.prior_min(close, int(p["exit_lookback"]))
        return adx, pdi, mdi, lo, close

    def decide(self, i, ind, pos, state):
        adx = ind["adx"][i]
        strong = not np.isnan(adx) and adx > self.params["adx_level"]
        if pos.side == 0:
            if strong and ind["pdi"][i] > ind["mdi"][i]:
                return Decision(1, "entry:strong_up")
            return Decision(0)
        if strong:
            if ind["mdi"][i] > ind["pdi"][i]:
                return Decision(0, "exit:di_flip")
            return Decision(1)
        # not strong: exit on a close below the prior N daily closes
        lo = ind["lo"][i]
        if not np.isnan(lo) and ind["close"][i] < lo:
            return Decision(0, "exit:weak_adx")
        return Decision(1)
