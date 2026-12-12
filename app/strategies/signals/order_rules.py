"""Small helpers shared by the order-level strategies of wave 4 (file 14)."""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from strategies.signals.base import Decision, Order, Position

NO_ORDERS = Decision(orders=())


def linreg_slope(x, n: int) -> np.ndarray:
    """Least-squares slope of the last n values (per bar), NaN until n values exist."""
    x = np.asarray(x, dtype="float64")
    out = np.full(len(x), np.nan)
    if n < 2:
        raise ValueError("slope needs at least two points")
    if len(x) >= n:
        t = np.arange(n, dtype="float64") - (n - 1) / 2.0
        w = sliding_window_view(x, n)
        out[n - 1:] = (w * t).sum(axis=1) / (t * t).sum()
    return out


def sell_stop(pos: Position, price: float, tag: str, units: int = None) -> Order:
    return Order("stop", "exit_long", float(price), units=pos.units if units is None else units, tag=tag)


def buy_stop(price: float, tag: str, units: int = 1, attach: tuple = ()) -> Order:
    return Order("stop", "enter_long", float(price), units=units, tag=tag, attach=attach)


def orders(*items) -> Decision:
    return Decision(orders=tuple(o for o in items if o is not None))


def running_high_since(high: np.ndarray, state: dict, pos: Position, i: int) -> float:
    """Highest high from the entry bar to bar i, kept in ``state`` per position."""
    if state.get("entry") != pos.entry_index:
        state["entry"], state["best"] = pos.entry_index, float(np.max(high[pos.entry_index:i + 1]))
    else:
        state["best"] = max(state["best"], float(high[i]))
    return state["best"]
