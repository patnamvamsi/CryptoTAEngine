"""Shadow trades (file 13 C5).

A ShadowBook runs a rule set bar by bar on its own account, with the same fill rules and
costs as a live run, whether or not the live position took those trades. It reads bars
up to the one it was last advanced to, so it is as causal as the model that owns it.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from execution_sim.costs import CostProfile
from execution_sim.order_sim import OrderEngine
from strategies.signals.base import SignalModel


class ShadowBook:
    def __init__(self, rules: SignalModel, bars: pd.DataFrame, cost: CostProfile,
                 initial: float = 10_000.0, lot_integer: bool = False):
        self._engine = OrderEngine(rules, bars, initial=initial, cost=cost, lot_integer=lot_integer)
        self._next = 0

    def advance(self, i: int) -> None:
        """Process bar ``i``. Bars must be given in order, once each."""
        if i != self._next:
            raise ValueError(f"shadow book expects bar {self._next}, got {i}")
        self._engine.step(i)
        self._next += 1

    @property
    def trades(self):
        return list(self._engine.trades)

    @property
    def side(self) -> int:
        """Shadow position side after the last processed bar."""
        return self._engine.side

    def last_closed_pnl(self) -> Optional[float]:
        """Net pnl of the most recent closed shadow trade, or None before the first."""
        return self._engine.last_closed_pnl

    def equity(self) -> float:
        if not self._next:
            raise ValueError("shadow book has not processed a bar")
        return float(self._engine.equity[self._next - 1])

    def equity_at(self, i: int) -> float:
        """Shadow equity at the close of an already processed bar."""
        if not 0 <= i < self._next:
            raise ValueError(f"shadow book has not processed bar {i}")
        return float(self._engine.equity[i])

    def equity_history(self) -> np.ndarray:
        return self._engine.equity[: self._next].copy()
