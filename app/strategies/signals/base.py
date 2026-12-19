"""The contract every signal strategy implements.

Rules (04 §1): decide(i) reads indicators up to i, the position and its own state
only; a NaN indicator means "no change"; decide is called for every bar from 0 in
order; a model never exits and enters on one bar; models never size positions.
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Mapping, Optional

import numpy as np
import pandas as pd

from market.timebase import bars_per_day, days_to_bars


@dataclass(frozen=True)
class Position:
    """As known at decision time."""

    side: int = 0                       # 0 flat, +1 long, -1 short (from file 13)
    entry_index: Optional[int] = None   # bar whose OPEN filled the entry
    entry_price: Optional[float] = None  # fill price including slippage (average over units)
    units: int = 0                      # units held (file 13 C3); 1 for a plain position
    # How the previous position ended, for rules that react to it (file 13 C8)
    last_exit_index: Optional[int] = None
    last_exit_tag: str = ""
    last_exit_side: int = 0
    qty: Optional[float] = None         # absolute quantity held (order engine only; file 14)
    # account equity at the close before the entry fill (order engine only; owner 2026-12-20)
    entry_equity: Optional[float] = None


@dataclass(frozen=True)
class ParamSpec:
    name: str
    default: float
    grid: tuple
    unit: str
    kind: type = int


def defaults_of(specs) -> dict:
    return {spec.name: spec.kind(spec.default) for spec in specs}


@dataclass(frozen=True)
class Order:
    """A resting order a model may issue instead of a target (file 13 C1).

    An order lives one bar (the next one); the model re-issues it each bar.
    `kind`: "market" | "stop" | "limit" | "close" (close = market-on-close).
    `action`: "enter_long" | "exit_long" | "enter_short" | "exit_short".
    `price`: trigger/limit price, or None for market/close.
    `units`: number of units (C3). `attach`: protective orders effective from the
    fill moment of this entry.
    """

    kind: str
    action: str
    price: Optional[float] = None
    units: int = 1
    tag: str = ""
    attach: tuple = ()


@dataclass(frozen=True)
class Decision:
    target: int = None      # desired side after next bar's open (None when orders)
    note: str = ""
    orders: tuple = ()      # resting orders (file 13 C1); never mixed with target

    def __post_init__(self):
        if self.orders and self.target is not None:
            raise ValueError("targets and orders cannot be mixed in one decision")


def orders_from_decision(decision: "Decision", pos: Position, entry_units: int, long_only: bool = True,
                         who: str = "") -> list:
    """A decision as orders. A target becomes market orders to reach it; its entry has
    ``entry_units`` units."""
    if decision.orders:
        return list(decision.orders)
    target = decision.target
    if target is None:
        return []
    if target not in (-1, 0, 1) or (target == -1 and long_only):
        raise ValueError(f"{who}: unsupported target {target!r}")
    if target == pos.side:
        return []
    orders = []
    if pos.side:
        orders.append(Order("market", "exit_long" if pos.side == 1 else "exit_short", units=pos.units))
    if target:
        orders.append(Order("market", "enter_long" if target == 1 else "enter_short", units=entry_units))
    return orders


class SignalModel(ABC):
    id: str = ""
    defaults: Mapping[str, float] = {}
    # Capabilities beyond a long-only, one-unit, market-order model (file 13). A model
    # that sets any of these runs on the reference simulator (DEC-15).
    long_only: bool = True
    max_units: int = 1
    uses_orders: bool = False
    session = None          # execution_sim.session.SessionWindow limiting entries (C4)

    @property
    def needs_order_engine(self) -> bool:
        return (self.uses_orders or not self.long_only or self.max_units > 1
                or self.session is not None)

    def __init__(self, params: Optional[dict], exchange: str, timeframe: str):
        self.exchange = exchange
        self.timeframe = timeframe
        self.bpd = bars_per_day(exchange, timeframe)
        params = dict(params or {})
        unknown = sorted(set(params) - set(self.defaults))
        if unknown:
            raise ValueError(f"{self.id}: unknown parameters {unknown}")
        merged = {}
        for name, default in self.defaults.items():
            merged[name] = self._coerce(name, params.get(name, default), type(default))
        self.params = merged
        self.validate()

    def _coerce(self, name, value, kind):
        if isinstance(value, bool) or not isinstance(value, (int, float, np.number)):
            raise ValueError(f"{self.id}: parameter {name} must be a number")
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{self.id}: parameter {name} must be positive")
        if kind is int:
            if value != int(value):
                raise ValueError(f"{self.id}: parameter {name} must be an integer")
            return int(value)
        return float(value)

    def validate(self) -> None:
        """Override for constraints between parameters."""

    def n(self, days: float) -> int:
        return days_to_bars(days, self.exchange, self.timeframe)

    @abstractmethod
    def warmup_days(self) -> int: ...

    @abstractmethod
    def prepare(self, bars: pd.DataFrame) -> Mapping[str, np.ndarray]:
        """Causal indicator arrays, computed once before a run."""

    def new_state(self) -> dict:
        return {}

    def clone(self) -> "SignalModel":
        """A fresh instance with the same parameters (for shadow books)."""
        return type(self)(dict(self.params), self.exchange, self.timeframe)

    @abstractmethod
    def decide(self, i: int, ind: Mapping, pos: Position, state: dict) -> Decision: ...
