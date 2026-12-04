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
    entry_price: Optional[float] = None  # fill price including slippage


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
class Decision:
    target: int      # desired side after next bar's open
    note: str = ""


class SignalModel(ABC):
    id: str = ""
    defaults: Mapping[str, float] = {}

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

    @abstractmethod
    def decide(self, i: int, ind: Mapping, pos: Position, state: dict) -> Decision: ...
