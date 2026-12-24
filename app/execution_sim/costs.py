"""Per-side commission and per-fill slippage, in basis points."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

class PreflightError(ValueError):
    """A run cannot start because something it needs is not configured."""


_TABLE = {
    "binance:spot": (10, 5),
    "zerodha:delivery": (0, 5),
    "zerodha:intraday": (20, 10),
    "zerodha:fno": (30, 10),
}
# Owner decision 2026-12-12 (file 15): perpetual short legs cost the spot commission and
# slippage plus a flat 3 bps/day funding (Binance base rate 0.01% per 8 h). A profile
# override can still replace any value.
_TABLE["binance:perp"] = (10, 5)
_FUNDING_DEFAULT = {"binance:perp": 3.0}
# US cash equities (2026-12-23 interpretation, reversible): zero-commission brokers still pay
# SEC/FINRA fees and spread, so 1 bp per side plus 5 bps slippage per fill; long only.
_TABLE["us_equity:cash"] = (1, 5)
# US index futures (owner decisions 2026-12-23): costs are per contract and in ticks, from the
# contract spec (data/us_futures.SPECS): commission all-in per side, 1 tick of slippage in
# regular hours and 2 overnight, one extra round trip per roll. The bps fields stay 0;
# contract_cost_scale multiplies every per-contract cost (profile override, e.g. 2 for a stress).
_TABLE["us_futures:futures"] = (0, 0)
_FUNDING_DEFAULT["us_futures:futures"] = 0.0      # shorts borrow nothing on futures
# US ETF options (owner decisions 2026-12-23, research O2/O6): $0.65 commission + $0.03 fees per
# contract per side and a modelled half-spread per leg (data/us_options.py); scaled by
# contract_cost_scale like futures.
_TABLE["us_options:options"] = (0, 0)
_CONTRACT_COSTS = ("us_futures:futures", "us_options:options")
_DEFAULT_CLASS = {"zerodha": "delivery", "us_equity": "cash", "us_futures": "futures", "us_options": "options"}
_NO_DEFAULTS = ()


@dataclass(frozen=True)
class CostProfile:
    key: str
    commission_bps: float
    slippage_bps: float
    # Cost per day to the position held (any side), in bps of notional; None = not configured.
    funding_bps_per_day: Optional[float] = None
    # Futures only: multiplier on the contract spec's per-contract commission and tick slippage.
    contract_cost_scale: Optional[float] = None

    def __post_init__(self):
        for value in (self.commission_bps, self.slippage_bps):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"cost profile {self.key}: costs must be >= 0")
        if self.funding_bps_per_day is not None and not math.isfinite(self.funding_bps_per_day):
            raise ValueError(f"cost profile {self.key}: funding must be finite")
        if self.contract_cost_scale is not None and not (math.isfinite(self.contract_cost_scale)
                                                         and self.contract_cost_scale >= 0):
            raise ValueError(f"cost profile {self.key}: contract_cost_scale must be >= 0")

    @property
    def per_contract(self) -> bool:
        return self.contract_cost_scale is not None

    @property
    def charged(self) -> bool:
        """Whether the profile charges anything for trading."""
        if self.per_contract:
            return self.contract_cost_scale > 0
        return self.commission_bps + self.slippage_bps > 0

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
    if key in _NO_DEFAULTS:
        # perpetuals have no default values: every cost must be given (file 13 C2)
        values = {}
        required = ("commission_bps", "slippage_bps", "funding_bps_per_day")
        missing = [name for name in required if name not in (overrides or {})]
        if missing:
            raise PreflightError(f"cost profile {key} has no defaults; missing {missing}")
    elif key in _TABLE:
        values = dict(zip(("commission_bps", "slippage_bps"), _TABLE[key]))
        if key in _FUNDING_DEFAULT:
            values["funding_bps_per_day"] = _FUNDING_DEFAULT[key]
        required = ("commission_bps", "slippage_bps", "funding_bps_per_day")
        if key in _CONTRACT_COSTS:
            values["contract_cost_scale"] = 1.0
            required += ("contract_cost_scale",)
    else:
        raise ValueError(f"no cost profile for {key}")
    unknown = set(overrides or {}) - set(required)
    if unknown:
        raise ValueError(f"unknown cost overrides: {sorted(unknown)}")
    values.update(overrides or {})
    funding = values.get("funding_bps_per_day")
    scale = values.get("contract_cost_scale")
    return CostProfile(key, float(values["commission_bps"]), float(values["slippage_bps"]),
                       None if funding is None else float(funding),
                       None if scale is None else float(scale))


def instrument_class_for(exchange: str, long_only: bool) -> str:
    """Strategies that can go short trade perpetuals on binance (file 13 C2, file 15)."""
    return "perp" if (exchange == "binance" and not long_only) else "spot"
