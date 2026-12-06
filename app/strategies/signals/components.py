"""Components (file 13 C8): filters, exits and overlays wrapped around a base signal model.

A variant is ``base_id + components`` with its own id, e.g. ``donchian_breakout+EX-01(m=2)``,
its own degrees of freedom (one per component rule and parameter) and its own ledger trials.
Order of application: filters (veto entries) -> base signals -> exits (first to trigger
wins) -> overlays (veto, force flat or size). A variant always speaks in orders, so it runs
on the reference simulator (DEC-15).

Built here: EX-01..EX-05, EX-07, FL-01..FL-06, OV-12 (rise variant). Not built, because the
spec does not define them: EX-06 (needs a refit rule, ADAPT), EX-08 library, the FL-04 VHF
threshold, OV-09 (how the correlation changes trading), OV-10 and OV-11, OV-12's moving
average variant (no length given). OV-13 is not a component.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Sequence

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from execution_sim.orders import is_entry
from execution_sim.session import SessionWindow
from execution_sim.shadow import ShadowBook
from indicators import core
from indicators.rolling_daily import apply_daily
from strategies.signals.base import Decision, Order, Position, SignalModel, orders_from_decision

KIND_ORDER = {"filter": 0, "exit": 1, "overlay": 2}
BLOCK_DAYS = 5   # EX-02: re-entry block after the profit exit


def _daily_atr(bars, bpd: int, days: int) -> np.ndarray:
    return apply_daily(lambda d: core.atr(d["high"].to_numpy(), d["low"].to_numpy(),
                                          d["close"].to_numpy(), int(days)), bars, bpd)


def _bars_since_extreme(x: np.ndarray, n: int, highest: bool) -> np.ndarray:
    """Bars since the latest occurrence of the n-bar high/low ending at each bar."""
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        w = sliding_window_view(x, n)
        pick = np.argmax(w[:, ::-1], axis=1) if highest else np.argmin(w[:, ::-1], axis=1)
        out[n - 1:] = pick
    return out


def _exit_order(pos: Position, kind: str, price: Optional[float], tag: str) -> Order:
    return Order(kind, "exit_long" if pos.side == 1 else "exit_short", price, units=pos.units, tag=tag)


class Component:
    id = ""
    kind = ""
    defaults: Dict[str, object] = {}
    needs_shadow = False
    scale_in = False

    def __init__(self, **params):
        unknown = sorted(set(params) - set(self.defaults))
        if unknown:
            raise ValueError(f"{self.id}: unknown parameters {unknown}")
        self.params = {k: params.get(k, v) for k, v in self.defaults.items()}
        for name, value in self.params.items():
            if isinstance(value, str):
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float, np.number)) \
                    or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{self.id}: parameter {name} must be a positive number")
            if isinstance(self.defaults[name], int) and value != int(value):
                raise ValueError(f"{self.id}: parameter {name} must be an integer")
            self.params[name] = type(self.defaults[name])(value)
        self.validate()

    def validate(self) -> None:
        """Override for constraints between parameters."""

    @property
    def dof(self) -> int:
        return len(self.defaults) + 1      # one per parameter, one for the rule

    @property
    def label(self) -> str:
        inner = ",".join(f"{k}={_fmt(v)}" for k, v in self.params.items())
        return f"{self.id}({inner})"

    def warmup_days(self) -> int:
        return 0

    def prepare(self, model: SignalModel, bars) -> dict:
        return {}

    def veto_entry(self, model, ind, i, pos, side, shadow) -> bool:
        return False

    def extra_orders(self, model, ind, i, pos, state, shadow) -> List[Order]:
        return []

    def force_flat(self, model, ind, i, pos, shadow) -> bool:
        return False

    def wrap(self, model: SignalModel) -> SignalModel:
        return make_variant(model, [self])


def _fmt(value) -> str:
    if isinstance(value, str):
        return value
    return str(int(value)) if float(value) == int(value) else repr(float(value))


# --- exits ------------------------------------------------------------------------
class EX01(Component):
    """Exit if the close is beyond entry -/+ m * ATR(20) measured at the entry bar."""
    id, kind, defaults = "EX-01", "exit", {"m": 2.0}

    def warmup_days(self):
        return 40

    def prepare(self, model, bars):
        return {"atr": _daily_atr(bars, model.bpd, 20), "close": bars["close"].to_numpy(dtype="float64")}

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if not pos.side:
            return []
        atr = ind["atr"][pos.entry_index]
        if np.isnan(atr):
            return []
        level = pos.entry_price - pos.side * self.params["m"] * atr
        if pos.side * (ind["close"][i] - level) < 0:
            return [_exit_order(pos, "market", None, "EX-01")]
        return []


class EX02(Component):
    """Exit at a profit of m * ATR(20) (a limit order); no same-side re-entry for 5 days."""
    id, kind, defaults = "EX-02", "exit", {"m": 3.0}

    def warmup_days(self):
        return 40

    def prepare(self, model, bars):
        return {"atr": _daily_atr(bars, model.bpd, 20), "block": model.n(BLOCK_DAYS)}

    def veto_entry(self, model, ind, i, pos, side, shadow):
        return (pos.last_exit_tag == "EX-02:target" and pos.last_exit_side == side
                and pos.last_exit_index is not None and (i + 1) - pos.last_exit_index < ind["block"])

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if not pos.side:
            return []
        atr = ind["atr"][pos.entry_index]
        if np.isnan(atr):
            return []
        return [_exit_order(pos, "limit", pos.entry_price + pos.side * self.params["m"] * atr, "EX-02:target")]


class EX03(Component):
    """Add one unit on each further n-day extreme (up to max_units). ADAPT: max_units 3."""
    id, kind, defaults = "EX-03", "exit", {"days": 40, "max_units": 3}
    scale_in = True

    def validate(self):
        if self.params["max_units"] < 2:
            raise ValueError("EX-03: max_units must be at least 2")

    def warmup_days(self):
        return self.params["days"] + 5

    def prepare(self, model, bars):
        close = bars["close"].to_numpy(dtype="float64")
        n = model.n(self.params["days"])
        return {"close": close, "hi": core.prior_max(close, n), "lo": core.prior_min(close, n)}

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if not pos.side or pos.units >= self.params["max_units"]:
            return []
        edge = ind["hi"][i] if pos.side == 1 else ind["lo"][i]
        if np.isnan(edge) or pos.side * (ind["close"][i] - edge) <= 0:
            return []
        return [Order("market", "enter_long" if pos.side == 1 else "enter_short", units=1, tag="EX-03:add")]


class _AtrExit(Component):
    kind = "exit"

    def warmup_days(self):
        return 2 * int(self.params["atr_days"]) + 5

    def prepare(self, model, bars):
        return {"atr": _daily_atr(bars, model.bpd, self.params["atr_days"])}

    def _atr_at_entry(self, ind, pos):
        return ind["atr"][pos.entry_index]


class EX04(_AtrExit):
    """Bracket: stop at 1 ATR(10), target at 3 ATR(10), both measured from the entry fill."""
    id, defaults = "EX-04", {"stop_atr": 1.0, "target_atr": 3.0, "atr_days": 10}

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if not pos.side:
            return []
        atr = self._atr_at_entry(ind, pos)
        if np.isnan(atr):
            return []
        p = self.params
        return [_exit_order(pos, "stop", pos.entry_price - pos.side * p["stop_atr"] * atr, "EX-04:stop"),
                _exit_order(pos, "limit", pos.entry_price + pos.side * p["target_atr"] * atr, "EX-04:target")]


class EX05(_AtrExit):
    """Stop at 3 ATR(10); once the best price is 5 ATR(10) in profit, trail 2 ATR(10) from the best."""
    id, defaults = "EX-05", {"stop_atr": 3.0, "trail_start_atr": 5.0, "trail_atr": 2.0, "atr_days": 10}

    def prepare(self, model, bars):
        out = super().prepare(model, bars)
        out["high"], out["low"] = bars["high"].to_numpy(dtype="float64"), bars["low"].to_numpy(dtype="float64")
        return out

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if not pos.side:
            state.clear()
            return []
        atr = self._atr_at_entry(ind, pos)
        if np.isnan(atr):
            return []
        if state.get("entry") != pos.entry_index:
            state.clear()
            state["entry"], state["best"] = pos.entry_index, None
        bar_best = ind["high"][i] if pos.side == 1 else ind["low"][i]
        best = bar_best if state["best"] is None else (max if pos.side == 1 else min)(state["best"], bar_best)
        state["best"] = best
        p = self.params
        stop = pos.entry_price - pos.side * p["stop_atr"] * atr
        if pos.side * (best - pos.entry_price) >= p["trail_start_atr"] * atr:
            trail = best - pos.side * p["trail_atr"] * atr
            stop = max(stop, trail) if pos.side == 1 else min(stop, trail)
        return [_exit_order(pos, "stop", stop, "EX-05:stop")]


class EX07(Component):
    """After N days in the trade, protect it with a stop at the entry price (breakeven)."""
    id, kind, defaults = "EX-07", "exit", {"N": 5}

    def prepare(self, model, bars):
        return {"after": model.n(self.params["N"])}

    def extra_orders(self, model, ind, i, pos, state, shadow):
        if pos.side and i - pos.entry_index >= ind["after"]:
            return [_exit_order(pos, "stop", pos.entry_price, "EX-07:breakeven")]
        return []


# --- filters ----------------------------------------------------------------------
class FL01(Component):
    """Long only if the n-day high is more recent than the n-day low (short: the reverse)."""
    id, kind, defaults = "FL-01", "filter", {"days": 40}

    def warmup_days(self):
        return self.params["days"] + 5

    def prepare(self, model, bars):
        n = model.n(self.params["days"])
        return {"since_high": _bars_since_extreme(bars["high"].to_numpy(dtype="float64"), n, True),
                "since_low": _bars_since_extreme(bars["low"].to_numpy(dtype="float64"), n, False)}

    def veto_entry(self, model, ind, i, pos, side, shadow):
        high, low = ind["since_high"][i], ind["since_low"][i]
        if np.isnan(high) or np.isnan(low):
            return True
        return not (high < low if side == 1 else low < high)


class FL02(Component):
    """Entry only if the last 10 days' range exceeds that of the 10 days ending 20 days ago."""
    id, kind, defaults = "FL-02", "filter", {"recent_days": 10, "lag_days": 20}

    def warmup_days(self):
        return self.params["recent_days"] + self.params["lag_days"] + 5

    def prepare(self, model, bars):
        n = model.n(self.params["recent_days"])
        rng = core.rolling_max(bars["high"].to_numpy(dtype="float64"), n) - \
            core.rolling_min(bars["low"].to_numpy(dtype="float64"), n)
        return {"range": rng, "older": core.lag(rng, model.n(self.params["lag_days"]))}

    def veto_entry(self, model, ind, i, pos, side, shadow):
        recent, older = ind["range"][i], ind["older"][i]
        return bool(np.isnan(recent) or np.isnan(older) or not recent > older)


class FL03(Component):
    """Breakouts only if less than `level` of the past n bars' [low, high] contain today's close."""
    id, kind, defaults = "FL-03", "filter", {"days": 100, "level": 0.15}

    def warmup_days(self):
        return self.params["days"] + 5

    def prepare(self, model, bars):
        n = model.n(self.params["days"])
        high, low = bars["high"].to_numpy(dtype="float64"), bars["low"].to_numpy(dtype="float64")
        close = bars["close"].to_numpy(dtype="float64")
        share = np.full(len(close), np.nan)
        if len(close) > n:
            hw, lw = sliding_window_view(high, n)[:-1], sliding_window_view(low, n)[:-1]   # bars i-n..i-1
            inside = (lw <= close[n:, None]) & (close[n:, None] <= hw)
            share[n:] = inside.mean(axis=1)
        return {"share": share}

    def veto_entry(self, model, ind, i, pos, side, shadow):
        share = ind["share"][i]
        return bool(np.isnan(share) or not share < self.params["level"])


class FL04(Component):
    """Trend entries only if ADX(14) is above `a`. (VHF variant: no threshold in the spec.)"""
    id, kind, defaults = "FL-04", "filter", {"adx_days": 14, "a": 25.0}

    def warmup_days(self):
        return 3 * self.params["adx_days"] + 5

    def prepare(self, model, bars):
        adx = apply_daily(lambda d: core.adx(d["high"].to_numpy(), d["low"].to_numpy(),
                                             d["close"].to_numpy(), int(self.params["adx_days"]))[0],
                          bars, model.bpd)
        return {"adx": adx}

    def veto_entry(self, model, ind, i, pos, side, shadow):
        adx = ind["adx"][i]
        return bool(np.isnan(adx) or not adx > self.params["a"])


class FL05(Component):
    """Entries only inside a time-of-day window (C4)."""
    id, kind, defaults = "FL-05", "filter", {"start": "09:30", "end": "13:30", "tz": "UTC"}

    @property
    def session(self) -> SessionWindow:
        return SessionWindow(self.params["start"], self.params["end"], self.params["tz"])

    def validate(self):
        self.session


class FL06(Component):
    """Take a signal only if the previous shadow trade of the base rules lost.
    With no previous shadow trade there is nothing that lost, so the signal is not taken."""
    id, kind, defaults = "FL-06", "filter", {}
    needs_shadow = True

    @property
    def dof(self) -> int:
        return 1

    def veto_entry(self, model, ind, i, pos, side, shadow):
        pnl = shadow.last_closed_pnl()
        return pnl is None or not pnl < 0


# --- overlays ---------------------------------------------------------------------
class OV12(Component):
    """Trade only while the shadow equity of the base rules rose over the last n bars."""
    id, kind, defaults = "OV-12", "overlay", {"lookback_days": 130}
    needs_shadow = True

    def warmup_days(self):
        return self.params["lookback_days"] + 5

    def prepare(self, model, bars):
        return {"n": model.n(self.params["lookback_days"])}

    def _rising(self, ind, i, shadow) -> bool:
        n = ind["n"]
        return i - n >= 0 and shadow.equity_at(i) > shadow.equity_at(i - n)

    def veto_entry(self, model, ind, i, pos, side, shadow):
        return not self._rising(ind, i, shadow)

    def force_flat(self, model, ind, i, pos, shadow):
        return not self._rising(ind, i, shadow)


COMPONENTS = {c.id: c for c in (EX01, EX02, EX03, EX04, EX05, EX07, FL01, FL02, FL03, FL04, FL05, FL06, OV12)}


# --- the variant ------------------------------------------------------------------
class VariantModel(SignalModel):
    def __init__(self, base: SignalModel, components: Sequence[Component]):
        self.base = base
        self.components = sorted(components, key=lambda c: (KIND_ORDER[c.kind], c.id))
        if len({c.id for c in self.components}) != len(self.components):
            raise ValueError("a component can be used once")
        self.exchange, self.timeframe, self.bpd = base.exchange, base.timeframe, base.bpd
        self.long_only, self.uses_orders = base.long_only, True
        self.id = variant_id(base.id, self.components)
        self.params = dict(base.params)
        for c in self.components:
            self.params.update({f"{c.id}.{k}": v for k, v in c.params.items()})
        scale = [c for c in self.components if c.scale_in]
        self.max_units = max([base.max_units] + [c.params["max_units"] for c in scale])
        self.entry_units = 1 if scale else base.max_units
        sessions = [c.session for c in self.components if isinstance(c, FL05)]
        self.session = sessions[0] if sessions else base.session

    @property
    def dof(self) -> int:
        """Degrees of freedom: the base strategy's plus one per component rule and parameter."""
        from strategies.signals.registry import SIGNAL_REGISTRY
        meta = SIGNAL_REGISTRY.get(self.base.id)
        return (meta.dof_used if meta else 0) + sum(c.dof for c in self.components)

    def warmup_days(self) -> int:
        shadow = any(c.needs_shadow for c in self.components)
        return max([self.base.warmup_days()] + [c.warmup_days() for c in self.components]) \
            + (self.base.warmup_days() if shadow else 0)

    def clone(self):
        return VariantModel(self.base.clone(), self.components)

    def prepare(self, bars):
        ind = {"base": self.base.prepare(bars), "_bars": bars}
        for c in self.components:
            ind[c.label] = c.prepare(self, bars)
        return ind

    def new_state(self):
        return {"base": self.base.new_state(), "comp": {c.label: {} for c in self.components}}

    def decide(self, i, ind, pos, state):
        shadow = None
        if any(c.needs_shadow for c in self.components):
            if "shadow" not in state:
                state["shadow"] = ShadowBook(self.base.clone(), ind["_bars"], self.run_cost)
            shadow = state["shadow"]
            shadow.advance(i)
        decision = self.base.decide(i, ind["base"], pos, state["base"])
        orders = orders_from_decision(decision, pos, self.entry_units, self.long_only, self.id)
        entries = [o for o in orders if is_entry(o)]
        for order in entries:
            side = 1 if order.action == "enter_long" else -1
            if any(c.veto_entry(self, ind[c.label], i, pos, side, shadow) for c in self.components):
                orders.remove(order)
        for c in self.components:
            orders += c.extra_orders(self, ind[c.label], i, pos, state["comp"][c.label], shadow)
        if pos.side and any(c.force_flat(self, ind[c.label], i, pos, shadow) for c in self.components):
            orders.append(_exit_order(pos, "market", None, "overlay"))
        return Decision(orders=tuple(orders))


def variant_id(base_id: str, components: Sequence[Component]) -> str:
    ordered = sorted(components, key=lambda c: (KIND_ORDER[c.kind], c.id))
    return base_id + "".join("+" + c.label for c in ordered)


def make_variant(model: SignalModel, components: Sequence[Component]) -> VariantModel:
    if isinstance(model, VariantModel):
        return VariantModel(model.base, [*model.components, *components])
    return VariantModel(model, components)


_PART = re.compile(r"^(?P<id>[A-Z]{2}-\d{2})(?:\((?P<args>[^)]*)\))?$")


def parse_variant(text: str):
    """'donchian_breakout+EX-01(m=2)+FL-04' -> ('donchian_breakout', [('EX-01', {'m': 2.0}), ...])."""
    base, *parts = text.split("+")
    if not parts:
        raise ValueError(f"{text!r} is not a variant")
    out = []
    for part in parts:
        match = _PART.match(part)
        if not match or match["id"] not in COMPONENTS:
            raise ValueError(f"unknown component {part!r}")
        cls, args = COMPONENTS[match["id"]], {}
        for item in filter(None, (match["args"] or "").split(",")):
            name, _, raw = item.partition("=")
            if name not in cls.defaults:
                raise ValueError(f"{match['id']}: unknown parameter {name!r}")
            default = cls.defaults[name]
            try:
                args[name] = raw if isinstance(default, str) else (int(raw) if isinstance(default, int) else float(raw))
            except ValueError:
                raise ValueError(f"{match['id']}: parameter {name} must be a number") from None
        out.append((match["id"], args))
    return base, out


def create_variant(text: str, params, exchange: str, timeframe: str, unchecked: bool = False) -> VariantModel:
    from strategies.signals.registry import create
    base_id, parts = parse_variant(text)
    return VariantModel(create(base_id, params, exchange, timeframe, unchecked),
                        [COMPONENTS[cid](**args) for cid, args in parts])
