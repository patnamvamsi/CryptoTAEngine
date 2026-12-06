"""Resting-order execution (file 13 C1).

An order lives one bar: the model issues it at bar ``i`` and it is resolved
against bar ``i+1``'s OHLC. Orders are not persistent state — the model must
re-issue anything it wants to keep alive (AT-13.7).

Fill rules (buy side; sell side mirrored):

    kind    condition                     raw price (slippage applied after)
    stop    open >= P                     open
            else high >= P                 P
    limit   open <= P                     open
            else low < P (trade-through)  P, no price improvement
    close   always                         close of bar i+1
    market  always                         open

Ambiguity (AT-13.4/13.5): when a bar's range contains both a protective stop
and a profit target, the worst case is assumed unless a finer (1-minute) series
is available to replay the true sequence. Ambiguous bars are counted.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from strategies.signals.base import Order

_BUY_ACTIONS = ("enter_long", "exit_short")
_SELL_ACTIONS = ("exit_long", "enter_short")
_ENTRY_ACTIONS = ("enter_long", "enter_short")
_KINDS = ("market", "stop", "limit", "close")
SubBar = Tuple[float, float, float, float]


def _direction(action: str) -> str:
    if action in _BUY_ACTIONS:
        return "buy"
    if action in _SELL_ACTIONS:
        return "sell"
    raise ValueError(f"unknown order action {action!r}")


def is_entry(order: Order) -> bool:
    return order.action in _ENTRY_ACTIONS


def validate_order(order: Order) -> None:
    _direction(order.action)
    if order.kind not in _KINDS:
        raise ValueError(f"unknown order kind {order.kind!r}")
    if order.kind in ("stop", "limit") and (order.price is None or not order.price > 0):
        raise ValueError(f"{order}: {order.kind} order requires a positive price")
    if order.units < 1:
        raise ValueError(f"{order}: units must be >= 1")


def resolve_fill(order: Order, o: float, h: float, l: float, c: float) -> Optional[float]:
    """Raw fill price for ``order`` against one bar, or None if it does not fill.

    Slippage/commission are applied by the caller; this returns the raw price so
    the fill table can be unit-tested in isolation (AT-13.1..13.3).
    """
    kind = order.kind
    if kind == "market":
        return o
    if kind == "close":
        return c
    validate_order(order)
    p = order.price
    side = _direction(order.action)
    if kind == "stop":
        if side == "buy":
            if o >= p:
                return o
            return p if h >= p else None
        if o <= p:
            return o
        return p if l <= p else None
    if side == "buy":          # limit
        if o <= p:
            return o
        return p if l < p else None
    if o >= p:
        return o
    return p if h > p else None


def _attached_fill(order: Order, h: float, l: float) -> Optional[float]:
    """An attached protective order starts working at the entry fill, inside the bar.

    The bar's open is before the entry, so there is no gap fill: a touch fills at P.
    """
    p = order.price
    if order.kind not in ("stop", "limit") or p is None:
        raise ValueError(f"attached orders must be stop or limit orders with a price: {order}")
    buy = _direction(order.action) == "buy"
    if order.kind == "stop":
        return p if (h >= p if buy else l <= p) else None
    return p if (l < p if buy else h > p) else None


@dataclass(frozen=True)
class BarFill:
    order: Order
    raw: float            # raw fill price, before slippage
    sub: int              # index of the sub-bar it filled in
    attached: bool = False


def _valid(order: Order, side: int, units: int, max_units: int) -> bool:
    a = order.action
    if a == "enter_long":
        return side == 0 or (side == 1 and units < max_units)
    if a == "enter_short":
        return side == 0 or (side == -1 and units < max_units)
    if a == "exit_long":
        return side == 1
    return side == -1   # exit_short


def _exit_rank(order: Order) -> tuple:
    # worst case for the position first: stop, then at-market, then limit; among stops of
    # one side the one nearer the open is reached first (a falling price meets the higher
    # sell stop first), likewise for limits
    kind = {"stop": 0, "market": 1, "close": 1, "limit": 2}[order.kind]
    sells = _direction(order.action) == "sell"
    nearer = 0.0
    if order.price is not None:
        nearer = -order.price if (sells == (order.kind == "stop")) else order.price
    return (kind, nearer)


def resolve_bar(pending: Sequence[Order], side: int, units: int, max_units: int,
                o: float, h: float, l: float, c: float,
                finer: Optional[List[SubBar]] = None) -> Tuple[List[BarFill], int]:
    """Resolve ``pending`` against one bar. Returns (fills in order, ambiguous 0/1).

    ``finer`` is an optional sequence of (o,h,l,c) sub-bars replayed in order
    (AT-13.5). Without it a bar is one step and ties go against the position.
    """
    for order in pending:
        validate_order(order)
    subs: List[SubBar] = list(finer) if finer else [(o, h, l, c)]
    remaining: List[Tuple[Order, bool]] = [(od, False) for od in pending]
    fills: List[BarFill] = []
    ambiguous = 0
    held = units

    for k, (so, sh, sl, sc) in enumerate(subs):
        entered_here = False
        while True:
            candidates = []
            for od, attached in remaining:
                if not _valid(od, side, held, max_units):
                    continue
                if od.kind == "market" and k != 0:
                    continue
                if od.kind == "close" and k != len(subs) - 1:
                    continue
                raw = _attached_fill(od, sh, sl) if attached else resolve_fill(od, so, sh, sl, sc)
                if raw is not None:
                    candidates.append((od, attached, raw))
            if not candidates:
                break
            exits = [x for x in candidates if not is_entry(x[0])]
            if exits:
                best = min(exits, key=lambda x: _exit_rank(x[0]))
                if len({_exit_rank(x[0])[0] for x in exits}) > 1 or entered_here:
                    ambiguous = 1
                od, attached, raw = best
                fills.append(BarFill(od, raw, k, attached))
                remaining.remove((od, attached))
                held = max(0, held - od.units)
                if held == 0:
                    side = 0
                continue
            entries = [x for x in candidates if x[0].action in _ENTRY_ACTIONS]
            if side == 0 and {x[0].action for x in entries} == {"enter_long", "enter_short"}:
                # one-cancels-other: both triggered with no way to order them
                ambiguous = 1
                dead = {id(x[0]) for x in entries}
                remaining = [(od, a) for od, a in remaining if id(od) not in dead]
                continue
            od, attached, raw = entries[0]
            fills.append(BarFill(od, raw, k, attached))
            remaining.remove((od, attached))
            side = 1 if od.action == "enter_long" else -1
            held += od.units
            entered_here = True
            remaining += [(a, True) for a in od.attach]
    return fills, ambiguous
