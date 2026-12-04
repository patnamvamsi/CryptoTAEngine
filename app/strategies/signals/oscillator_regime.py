"""MR-02: oversold oscillators above the long trend. A null-result candidate (DEC-09)."""
from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, ParamSpec, SignalModel, defaults_of

PARAMS = (
    ParamSpec("oversold", 30, (20, 25, 30, 35, 40), "index", float),
    ParamSpec("rsi_days", 14, (14,), "days"),
    ParamSpec("overbought", 70, (70,), "index", float),
    ParamSpec("stoch_days", 14, (14,), "days"),
    ParamSpec("stoch_k", 3, (3,), "days"),
    ParamSpec("stoch_d", 3, (3,), "days"),
    ParamSpec("stoch_level", 20, (20,), "index", float),
    ParamSpec("bb_days", 20, (20,), "days"),
    ParamSpec("bb_k", 2.0, (2.0,), "sigma", float),
    ParamSpec("trend_days", 200, (200,), "days"),
    ParamSpec("max_hold_days", 10, (10,), "days"),
)
WARMUP_DAYS = 200


class OscillatorRegime(SignalModel):
    id = "oscillator_regime"
    defaults = defaults_of(PARAMS)

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        rsi = apply_daily(lambda d: core.rsi(d["close"].to_numpy(), p["rsi_days"]), bars, self.bpd)
        slow_k = apply_daily(
            lambda d: core.stoch(d["high"].to_numpy(), d["low"].to_numpy(), d["close"].to_numpy(),
                                 p["stoch_days"], p["stoch_k"], p["stoch_d"])[0],
            bars, self.bpd)
        lower = apply_daily(
            lambda d: core.bollinger(d["close"].to_numpy(), p["bb_days"], p["bb_k"])[0], bars, self.bpd)
        return {"close": close, "rsi": rsi, "slow_k": slow_k, "lower": lower,
                "trend": core.sma(close, self.n(p["trend_days"]))}

    def decide(self, i, ind, pos, state):
        p = self.params
        if pos.side == 0:
            close = ind["close"][i]
            oversold = (ind["rsi"][i] < p["oversold"] or ind["slow_k"][i] < p["stoch_level"]
                        or close < ind["lower"][i])
            if oversold and close > ind["trend"][i]:   # False while trend is NaN
                return Decision(1, "entry:oversold")
            return Decision(0)
        if ind["rsi"][i] > p["overbought"]:
            return Decision(0, "exit:overbought")
        if i - pos.entry_index + 1 >= self.n(p["max_hold_days"]):
            return Decision(0, "exit:time")
        return Decision(pos.side)
