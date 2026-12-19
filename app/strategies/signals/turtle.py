"""TR-20 turtle_s1 (Pruitt Box 3.1) and TR-21 turtle_s2 (Box 3.2), 1d, parameters in bars.

entry: buy stop one tick above the highest high of `entry_len` bars (including the
       current one).
exit : sell stop at max(lowest low of `exit_len` bars - tick, entry - f*capital/qty),
       capital = account equity when the trade was entered (owner 2026-12-20; the box
       prints a fixed capital, which made the stop shrink as equity grew). With all-in
       sizing the money stop is about a 2% price move on every trade.
S1 only, "last trade lost filter" (LTLF): if the previous System-1 trade, real or shadow,
was a winner, the next entry is not taken but shadowed; trading resumes after a shadow
loser. The shadow book runs the same rules without the filter, on its own account
from the first bar. While the shadow is in a trade the real side waits.
Pyramiding and N-based units are not in the source boxes and are not built. Long only:
the short side (and S2's `short_exit_len`) needs a funded short profile (file 13 C2).
"""
import numpy as np

from execution_sim.shadow import ShadowBook
from indicators import core
from market.ticks import bars_tick
from strategies.signals.base import ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, buy_stop, orders, sell_stop


def _params(entry_len, exit_len):
    return (
        ParamSpec("entry_len", entry_len, (entry_len,), "bars"),
        ParamSpec("exit_len", exit_len, (exit_len,), "bars"),
        ParamSpec("money_stop", 0.02, (0.02,), "fraction", float),
    )


PARAMS_S1 = _params(20, 10)
PARAMS_S2 = _params(55, 20)
WARMUP_S1 = 20
WARMUP_S2 = 55


class _Turtle(SignalModel):
    uses_orders = True
    filtered = False
    WARMUP = 0

    def validate(self):
        if self.params["money_stop"] >= 1:
            raise ValueError(f"{self.id}: money_stop must be below 1")

    def warmup_days(self):
        return self.WARMUP

    def prepare(self, bars):
        p = self.params
        tick = bars_tick(bars, self.exchange)
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        return {"entry": core.rolling_max(high, p["entry_len"]) + tick,
                "exit": core.rolling_min(low, p["exit_len"]) - tick,
                "_bars": bars}

    def _exit(self, i, ind, pos):
        if pos.entry_equity is None or pos.qty is None:
            raise RuntimeError(f"{self.id} runs on the order engine only (needs the entry equity)")
        money = pos.entry_price - self.params["money_stop"] * pos.entry_equity / pos.qty
        channel = ind["exit"][i]
        if np.isnan(channel) or money >= channel:
            return sell_stop(pos, money, "exit:money")
        return sell_stop(pos, channel, "exit:channel")

    def decide(self, i, ind, pos, state):
        shadow = None
        if self.filtered:
            if "shadow" not in state:
                rules = TurtleS1Rules(dict(self.params), self.exchange, self.timeframe)
                state["shadow"] = ShadowBook(rules, ind["_bars"], self.run_cost, initial=self.run_initial)
            shadow = state["shadow"]
            shadow.advance(i)
        if pos.side:
            return orders(self._exit(i, ind, pos))
        if np.isnan(ind["entry"][i]):
            return NO_ORDERS
        if shadow is not None:
            last = shadow.last_closed_pnl()
            if shadow.side or (last is not None and last > 0):
                return NO_ORDERS          # waiting on, or shadowing, the trade after a winner
        return orders(buy_stop(ind["entry"][i], "entry:breakout"))


class TurtleS1(_Turtle):
    id = "turtle_s1"
    defaults = defaults_of(PARAMS_S1)
    filtered = True
    WARMUP = WARMUP_S1


class TurtleS1Rules(TurtleS1):
    """System 1 without the filter: the shadow book's rules."""

    id = "turtle_s1_rules"
    filtered = False


class TurtleS2(_Turtle):
    id = "turtle_s2"
    defaults = defaults_of(PARAMS_S2)
    WARMUP = WARMUP_S2
