"""Trading-window rules shared by both executors (04 §2)."""
from __future__ import annotations

import pandas as pd

from strategies.signals.base import Position, SignalModel

LONG_ONLY_TARGETS = (0, 1)


def start_index(bars: pd.DataFrame, trade_start) -> int:
    if trade_start is None:
        return 0
    s = int(bars.index.searchsorted(pd.Timestamp(trade_start), side="left"))
    if s >= len(bars):
        raise ValueError("no bars at or after trade_start")
    return s


def model_target(model: SignalModel, i: int, ind, pos: Position, state: dict) -> int:
    target = model.decide(i, ind, pos, state).target
    if target not in LONG_ONLY_TARGETS:
        raise ValueError(f"{model.id}: unsupported target {target!r} at bar {i}")
    return int(target)


def windowed_target(target: int, i: int, n_bars: int, start_idx: int) -> int:
    """No fill before start_idx; flat by the open of the last bar (DEC-05)."""
    if i + 1 < start_idx or i >= n_bars - 2:
        return 0
    return target
