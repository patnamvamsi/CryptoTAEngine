"""TR-08: Pruitt Ch.3 moving average systems (file 16 §1), long-only.

ma_single: long while close > sma(n).
ma_dual:   long while sma(fast) > sma(slow); the book's three pairs only.
ma_triple: enter when sma(S) > sma(L), sma(M) > sma(L) and S crosses above M on this
           bar; exit when S < M or close < entry - stop_atr * ATR(atr_days) at entry.
ADAPT (file 16): the book's $3,000 stop becomes 3 x ATR20 from entry.
SMAs use days converted to bars; the ATR is on rolling daily bars (as TR-22).
"""
import numpy as np

from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

SINGLE_PARAMS = (ParamSpec("n_days", 200, (19, 39, 100, 200), "days"),)
DUAL_PAIRS = ((9, 19), (19, 49), (49, 99))
DUAL_PARAMS = (
    ParamSpec("fast_days", 19, (9, 19, 49), "days"),
    ParamSpec("slow_days", 49, (19, 49, 99), "days"),
)
TRIPLE_SETS = ((9, 19, 49), (49, 199, 399))
TRIPLE_PARAMS = (
    ParamSpec("short_days", 9, (9, 49), "days"),
    ParamSpec("mid_days", 19, (19, 199), "days"),
    ParamSpec("long_days", 49, (49, 399), "days"),
    ParamSpec("stop_atr", 3.0, (3.0,), "atr", float),
    ParamSpec("atr_days", 20, (20,), "days"),
)


def book_pair(params) -> bool:
    return (int(params["fast_days"]), int(params["slow_days"])) in DUAL_PAIRS


def book_set(params) -> bool:
    return (int(params["short_days"]), int(params["mid_days"]), int(params["long_days"])) in TRIPLE_SETS


class MaSingle(SignalModel):
    id = "ma_single"
    defaults = defaults_of(SINGLE_PARAMS)

    def warmup_days(self):
        return 200

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {"close": close, "ma": core.sma(close, self.n(self.params["n_days"]))}

    def decide(self, i, ind, pos, state):
        ma = ind["ma"][i]
        if np.isnan(ma):
            return Decision(pos.side)
        return Decision(1, "state:above") if ind["close"][i] > ma else Decision(0, "state:not_above")


class MaDual(SignalModel):
    id = "ma_dual"
    defaults = defaults_of(DUAL_PARAMS)

    def validate(self):
        if not book_pair(self.params):
            raise ValueError(f"ma_dual: (fast_days, slow_days) must be one of {DUAL_PAIRS}")

    def warmup_days(self):
        return 99

    def prepare(self, bars):
        close = bars["close"].to_numpy(dtype="float64")
        return {"fast": core.sma(close, self.n(self.params["fast_days"])),
                "slow": core.sma(close, self.n(self.params["slow_days"]))}

    def decide(self, i, ind, pos, state):
        fast, slow = ind["fast"][i], ind["slow"][i]
        if np.isnan(slow):
            return Decision(pos.side)
        return Decision(1, "state:fast_above") if fast > slow else Decision(0, "state:fast_not_above")


class MaTriple(SignalModel):
    id = "ma_triple"
    defaults = defaults_of(TRIPLE_PARAMS)

    def validate(self):
        if not book_set(self.params):
            raise ValueError(f"ma_triple: (short_days, mid_days, long_days) must be one of {TRIPLE_SETS}")

    def warmup_days(self):
        return 399

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        s = core.sma(close, self.n(p["short_days"]))
        m = core.sma(close, self.n(p["mid_days"]))
        atr = apply_daily(lambda d: core.atr(d["high"].to_numpy(), d["low"].to_numpy(),
                                             d["close"].to_numpy(), int(p["atr_days"])), bars, self.bpd)
        return {"close": close, "s": s, "m": m, "l": core.sma(close, self.n(p["long_days"])),
                "prev_s": core.lag(s, 1), "prev_m": core.lag(m, 1), "atr": atr}

    def decide(self, i, ind, pos, state):
        s, m, l = ind["s"][i], ind["m"][i], ind["l"][i]
        if pos.side == 0:
            # NaN compares False: no entry during warm-up
            crossed = s > m and ind["prev_s"][i] <= ind["prev_m"][i]
            if crossed and s > l and m > l:
                state["atr_at_entry"] = ind["atr"][i]
                return Decision(1, "entry:cross")
            return Decision(0)
        if s < m:
            return Decision(0, "exit:short_below_mid")
        atr_entry = state.get("atr_at_entry")
        if atr_entry is not None and not np.isnan(atr_entry):
            if ind["close"][i] < pos.entry_price - self.params["stop_atr"] * atr_entry:
                return Decision(0, "exit:stop")
        return Decision(1)
