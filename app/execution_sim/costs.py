"""Per-side commission and per-fill slippage, in basis points."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

_TABLE = {
    "binance:spot": (10, 5),
    "zerodha:delivery": (0, 5),
    "zerodha:intraday": (20, 10),
    "zerodha:fno": (30, 10),
}
_DEFAULT_CLASS = {"zerodha": "delivery"}


@dataclass(frozen=True)
class CostProfile:
    key: str
    commission_bps: float
    slippage_bps: float

    def __post_init__(self):
        for value in (self.commission_bps, self.slippage_bps):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"cost profile {self.key}: costs must be >= 0")

    @property
    def commission(self) -> float:
        return self.commission_bps / 1e4

    @property
    def slippage(self) -> float:
        return self.slippage_bps / 1e4


def resolve_cost_profile(exchange: str, instrument_class: str = "spot",
                         overrides: Optional[dict] = None) -> CostProfile:
    if instrument_class == "spot":
        instrument_class = _DEFAULT_CLASS.get(exchange, instrument_class)
    key = f"{exchange}:{instrument_class}"
    if key not in _TABLE:
        raise ValueError(f"no cost profile for {key}")
    values = dict(zip(("commission_bps", "slippage_bps"), _TABLE[key]))
    unknown = set(overrides or {}) - set(values)
    if unknown:
        raise ValueError(f"unknown cost overrides: {sorted(unknown)}")
    values.update(overrides or {})
    return CostProfile(key, float(values["commission_bps"]), float(values["slippage_bps"]))
