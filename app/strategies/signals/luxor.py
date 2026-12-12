"""TR-17 luxor (Tomasini & Jaekle Ch.3), 30m, parameters in bars.

on the bar where sma(fast) crosses above sma(slow): H = that bar's high; setup active
the setup is cancelled while sma(fast) <= sma(slow)
flat and setup: if close < H + cap_off and the next bar is inside 09:30-13:30 UTC,
                buy stop at H + entry_off
long: stop = max(entry*(1 - stop_pct), best_high*(1 - trail_pct)); target = entry*(1 + target_pct)

ADAPT (signed off 2026-12-12): the book's 1 and 5 FX-point offsets become
entry_off = 1 tick and cap_off = 5 * 0.05 * ATR(48) = 0.25 * ATR(48).
The stop and target are attached to the entry (working inside the entry bar, priced from
the stop level H + entry_off); from the next bar they are priced from the actual fill.
After a trade the setup stays active until it is cancelled. The window limits entries
only. Source market GBPUSD at $30 a round turn: on BTCUSDT this is a new hypothesis, and
a 0.3% stop against ~0.3% round-trip cost should fail the costs gate. Long only.
"""
from datetime import timedelta

import numpy as np

from execution_sim.session import SessionWindow
from indicators import core
from market.ticks import bars_tick
from strategies.signals.base import Order, ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, buy_stop, orders, running_high_since

PARAMS = (
    ParamSpec("fast", 1, (1, 3), "bars"),
    ParamSpec("slow", 44, (21, 30, 39, 44), "bars"),
    ParamSpec("stop_pct", 0.003, (0.003,), "fraction", float),
    ParamSpec("trail_pct", 0.008, (0.008,), "fraction", float),
    ParamSpec("target_pct", 0.019, (0.019,), "fraction", float),
)
WARMUP_DAYS = 3
ATR_LEN = 48
CAP_ATR = 5 * 0.05
WINDOW = SessionWindow("09:30", "13:30", "UTC")


def fast_below_slow(params) -> bool:
    return params["fast"] < params["slow"]


class Luxor(SignalModel):
    id = "luxor"
    defaults = defaults_of(PARAMS)
    uses_orders = True
    session = WINDOW

    def validate(self):
        if not fast_below_slow(self.params):
            raise ValueError("luxor: fast must be shorter than slow")
        for name in ("stop_pct", "trail_pct", "target_pct"):
            if self.params[name] >= 1:
                raise ValueError(f"luxor: {name} must be below 1")

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        high = bars["high"].to_numpy(dtype="float64")
        low = bars["low"].to_numpy(dtype="float64")
        close = bars["close"].to_numpy(dtype="float64")
        span = timedelta(days=1) / self.bpd
        return {"high": high, "close": close,
                "fast": core.sma(close, p["fast"]), "slow": core.sma(close, p["slow"]),
                "cap": CAP_ATR * core.atr(high, low, close, ATR_LEN),
                "tick": bars_tick(bars, self.exchange),
                "next_inside": np.array([WINDOW.inside(ts + span) for ts in bars.index], dtype=bool)}

    def decide(self, i, ind, pos, state):
        p = self.params
        fast, slow = ind["fast"], ind["slow"]
        if i >= 1 and fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]:
            state["H"] = float(ind["high"][i])
        if not fast[i] > slow[i]:          # NaN or fast <= slow
            state["H"] = None
        if pos.side:
            best = running_high_since(ind["high"], state.setdefault("trail", {}), pos, i)
            stop = max(pos.entry_price * (1 - p["stop_pct"]), best * (1 - p["trail_pct"]))
            return orders(Order("stop", "exit_long", stop, units=pos.units, tag="exit:stop"),
                          Order("limit", "exit_long", pos.entry_price * (1 + p["target_pct"]),
                                units=pos.units, tag="exit:target"))
        level = state.get("H")
        if level is None or not ind["next_inside"][i] or np.isnan(ind["cap"][i]):
            return NO_ORDERS
        if not ind["close"][i] < level + ind["cap"][i]:
            return NO_ORDERS
        price = level + ind["tick"]
        attach = (Order("stop", "exit_long", price * (1 - p["stop_pct"]), tag="exit:stop"),
                  Order("limit", "exit_long", price * (1 + p["target_pct"]), tag="exit:target"))
        return orders(buy_stop(price, "entry:setup", attach=attach))
