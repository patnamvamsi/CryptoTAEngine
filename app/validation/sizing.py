"""Position fraction. Every quantity is position notional / equity."""
from __future__ import annotations

import math

import numpy as np

from validation.profiles import Profile
from validation.stats import InsufficientSample
from market.timebase import SESSION_VENUES

RELIABLE_TRADES = 30


def size_from_stats(*, p: float, W: float, L: float, L_max: float, mdd_p95: float, equity: float,
                    price: float, profile: Profile, exchange: str = "binance", n_trades: int = 0,
                    multiplier: float = 1.0, unit: str = None) -> dict:
    """``multiplier``: index units per contract (futures); qty is then whole contracts."""
    cap = profile.get("sizing.leverage_cap")
    flags = []
    no_losses = not L_max > 0 or not L > 0
    no_wins = not p > 0
    if no_losses:
        flags.append("no_losing_trades")
    f_risk = cap if no_losses else profile.get("sizing.risk_per_trade") / L_max
    if no_wins:
        half_kelly = 0.0
        flags.append("no_winning_trades")
    elif no_losses:
        half_kelly = cap
    else:
        half_kelly = max(0.0, profile.get("sizing.kelly_fraction") * (p * W - (1 - p) * L) / (W * L))
    f_dd = cap if not mdd_p95 > 0 else profile.get("sizing.dd_budget") / mdd_p95
    terms = [("risk", f_risk), ("kelly", half_kelly), ("drawdown", f_dd)]
    binding, f = min(terms, key=lambda t: t[1])   # ties: first in this order
    if f >= cap:
        binding, f = "leverage_cap", cap
    notional = f * equity
    qty = notional / (price * multiplier)
    if exchange in SESSION_VENUES:
        qty = float(math.floor(qty))
    return {
        "p": p, "W": W, "L": L, "L_max": L_max, "mdd_p95": mdd_p95,
        "f_risk": f_risk, "half_kelly": half_kelly, "f_dd": f_dd, "leverage_cap": cap,
        "f": f, "binding": binding, "equity": equity, "price": price, "notional": notional, "qty": qty,
        "risk_per_trade_worst": f * L_max, "kill_line": f * mdd_p95,
        "n_trades": n_trades, "kelly_reliable": n_trades >= RELIABLE_TRADES, "flags": flags,
        "qty_unit": unit or ("contracts" if multiplier != 1.0 else "units"),
        "basis": "position notional / equity; loss limit on the worst observed losing trade; "
                 "drawdown from the p95 of shuffled trade order",
    }


def size_position(trade_rets, mdd_p95: float, equity: float, price: float, profile: Profile,
                  exchange: str = "binance", multiplier: float = 1.0, unit: str = None) -> dict:
    r = np.asarray(trade_rets, dtype="float64")
    if not len(r):
        raise InsufficientSample("no trades")
    wins, flat_or_lost, lost = r[r > 0], np.abs(r[r <= 0]), np.abs(r[r < 0])
    out = size_from_stats(
        p=len(wins) / len(r),
        W=float(wins.mean()) if len(wins) else 0.0,
        L=float(flat_or_lost.mean()) if len(flat_or_lost) else 0.0,
        L_max=float(lost.max()) if len(lost) else 0.0,
        mdd_p95=mdd_p95, equity=equity, price=price, profile=profile, exchange=exchange, n_trades=len(r),
        multiplier=multiplier, unit=unit)
    out["L_p95"] = float(np.percentile(lost, 95)) if len(lost) else 0.0
    out["L_median"] = float(np.median(lost)) if len(lost) else 0.0
    return out
