"""Immutable, versioned settings. Gates read every value from a Profile."""
from __future__ import annotations

import copy
import math
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4

import pandas as pd
from pydantic import BaseModel, ConfigDict

from execution_sim.costs import resolve_cost_profile
from validation.store import ValidationAudit, ValidationProfile

BASELINE_ID = "baseline"
STATUSES = ("baseline", "exploratory", "official")
HARD_GATES = ["dof", "multiple_testing", "wfa", "benchmark", "montecarlo", "timescale", "regime",
              "single_trade", "costs", "biases"]
SOFT_GATES = ["benchmark_significance", "timescale_consistency", "trade_sample", "pbo", "tail", "sizing"]
ALL_GATES = HARD_GATES + SOFT_GATES
MIN_MC_ITER = 1000
MIN_REASON = 10
_TRADE_FLOOR = {"1m": 100, "1h": 40, "4h": 20, "1d": 10}
_FRAMES = ("1h", "4h", "1d")

# key: (baseline, class, tighter, kind)
SETTINGS: Dict[str, tuple] = {
    "dof.max_ratio": (0.10, "rule", "lower", "positive"),
    "dof.sample_basis": ("closes", "judgement", "closes", "basis"),
    "dsr.min": (0.95, "judgement", "higher", "unit"),
    "wfa.wfe_min": (0.50, "judgement", "higher", "number"),
    "wfa.oos_pf_min": (1.0, "judgement", "higher", "number"),
    "wfa.trade_floor": (_TRADE_FLOOR, "judgement", "higher", "floor"),
    "wfa.expected_trade_fraction": (0.5, "judgement", "higher", "unit"),
    "wfa.is_years_min": (2, "research", None, "positive"),
    "wfa.oos_months": (6, "research", None, "count"),
    "wfa.grid_cap": (25, "research", None, "grid"),
    "wfa.runtime_ceiling_s": (14400, "research", None, "positive"),
    "benchmark.alpha_min": (0.0, "judgement", "higher", "number"),
    "benchmark.t_min": (2.0, "judgement", "higher", "number"),
    "benchmark.ir_report_floor": (0.2, "judgement", "higher", "number"),
    "mc.n_iter": (10000, "rule", "higher", "iterations"),
    "mc.seed": (42, "research", None, "seed"),
    "mc.pnl_p05_min": (0.0, "judgement", "higher", "number"),
    "timescale.frames": (list(_FRAMES), "rule", "superset", "frames"),
    "timescale.min_positive": (2, "rule", "higher", "count"),
    "timescale.mdd_ratio_max": (2.0, "judgement", "lower", "positive"),
    "regime.min_trades": (5, "judgement", "higher", "seed"),
    "regime.min_trades_1d": (3, "judgement", "higher", "seed"),
    "regime.pf_best_min": (1.0, "judgement", "higher", "number"),
    "regime.pf_worst_min": (0.3, "judgement", "higher", "number"),
    "regime.require_both": (True, "rule", "true", "flag"),
    "single_trade.max_share": (0.50, "judgement", "lower", "positive"),
    "costs.pf_min": (1.0, "judgement", "higher", "number"),
    "costs.max_cost_share": (0.50, "judgement", "lower", "positive"),
    "trade_sample.min": (30, "judgement", "higher", "seed"),
    "sizing.risk_per_trade": (0.01, "rule", "lower", "unit_positive"),
    "sizing.kelly_fraction": (0.5, "rule", "lower", "unit_positive"),
    "sizing.dd_budget": (0.25, "judgement", "lower", "unit_positive"),
    "sizing.leverage_cap": (1.0, "judgement", "lower", "positive"),
    "costs.profile_overrides": ({}, "research", None, "costs"),
    "gates.hard": (HARD_GATES, "judgement", "superset", "gates"),
}


def trade_floor(floors: Dict[str, int], frame: str) -> tuple:
    """(floor, source frame). Frames without their own floor (30m, 5m: file 14) take the floor of
    the nearest finer frame in the table, which is the stricter choice; None if there is none."""
    if frame in floors:
        return floors[frame], frame
    span = pd.Timedelta(frame)
    finer = [k for k in floors if pd.Timedelta(k) <= span]
    if not finer:
        raise KeyError(f"no trade floor for {frame} and no finer frame in the profile")
    source = max(finer, key=pd.Timedelta)
    return floors[source], source


class ProfileError(ValueError):
    def __init__(self, violations: List[str]):
        self.violations = list(violations)
        super().__init__("; ".join(self.violations))


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    parent_id: Optional[str] = None
    settings: Dict[str, Any]
    status: str
    created_by: str
    created_at: Optional[datetime] = None
    promoted_at: Optional[datetime] = None
    promoted_by: Optional[str] = None
    reason: Optional[str] = None

    def get(self, key: str):
        return copy.deepcopy(self.settings[key])


def baseline_settings() -> Dict[str, Any]:
    return {key: copy.deepcopy(spec[0]) for key, spec in SETTINGS.items()}


def baseline_profile() -> Profile:
    return Profile(id=BASELINE_ID, name=BASELINE_ID, settings=baseline_settings(),
                   status="baseline", created_by="system")


def settings_metadata() -> Dict[str, dict]:
    return {k: {"baseline": copy.deepcopy(s[0]), "class": s[1], "tighter": s[2]} for k, s in SETTINGS.items()}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _valid_costs(v) -> bool:
    if not isinstance(v, dict):
        return False
    for key, values in v.items():
        if not isinstance(values, dict) or ":" not in key or not all(_is_number(x) for x in values.values()):
            return False
        try:
            resolve_cost_profile(*key.split(":", 1), overrides=values)
        except (TypeError, ValueError):
            return False
    return True


_CHECKS = {
    "number": _is_number,
    "positive": lambda v: _is_number(v) and v > 0,
    "unit": lambda v: _is_number(v) and 0 <= v <= 1,
    "unit_positive": lambda v: _is_number(v) and 0 < v <= 1,
    "count": lambda v: _is_int(v) and v >= 1,
    "seed": lambda v: _is_int(v) and v >= 0,
    "grid": lambda v: _is_int(v) and 1 <= v <= 25,
    "iterations": lambda v: _is_int(v) and v >= MIN_MC_ITER,
    "flag": lambda v: isinstance(v, bool),
    "basis": lambda v: v in ("closes", "ohlc"),
    "floor": lambda v: isinstance(v, dict) and set(v) == set(_TRADE_FLOOR)
    and all(_is_int(x) and x >= 0 for x in v.values()),
    "frames": lambda v: isinstance(v, list) and bool(v) and len(set(v)) == len(v) and set(v) <= set(_FRAMES),
    "gates": lambda v: isinstance(v, list) and len(set(v)) == len(v) and set(v) <= set(ALL_GATES),
    "costs": _valid_costs,
}


def _at_least_as_tight(value, baseline, tighter) -> bool:
    if tighter == "lower":
        return value <= baseline
    if tighter == "higher":
        if isinstance(baseline, dict):
            return all(value[k] >= baseline[k] for k in baseline)
        return value >= baseline
    if tighter == "superset":
        return set(value) >= set(baseline)
    if tighter == "true":
        return value is True
    return value == tighter


def validate_settings(settings: dict, status: str) -> List[str]:
    if status not in STATUSES:
        return [f"unknown status: {status}"]
    errors = [f"unknown setting: {k}" for k in sorted(set(settings) - set(SETTINGS))]
    errors += [f"missing setting: {k}" for k in sorted(set(SETTINGS) - set(settings))]
    for key, (baseline, klass, tighter, kind) in SETTINGS.items():
        if key not in settings:
            continue
        value = settings[key]
        if not _CHECKS[kind](value):
            errors.append(f"invalid value for {key}: {value!r}")
        elif status == "official" and klass == "rule" and not _at_least_as_tight(value, baseline, tighter):
            errors.append(f"rule {key} loosened: {value!r} against baseline {baseline!r}")
        elif status == "exploratory":
            continue
        elif status == "baseline" and value != baseline:
            errors.append(f"baseline value changed: {key}")
    return errors


def clone(parent: Profile, changes: dict, name: str, actor: str) -> Profile:
    """A new, unsaved exploratory profile."""
    if not name or not actor:
        raise ProfileError(["name and actor are required"])
    settings = {**copy.deepcopy(parent.settings), **copy.deepcopy(changes or {})}
    errors = validate_settings(settings, "exploratory")
    if errors:
        raise ProfileError(errors)
    return Profile(id=uuid4().hex, name=name, parent_id=parent.id, settings=settings,
                   status="exploratory", created_by=actor, created_at=datetime.utcnow())


def _from_row(row: ValidationProfile) -> Profile:
    return Profile(**{f: getattr(row, f) for f in Profile.model_fields})


def save(session, profile: Profile) -> Profile:
    if session.query(ValidationProfile).filter_by(name=profile.name).first():
        raise ProfileError([f"profile name already used: {profile.name}"])
    data = profile.model_dump()
    data["created_at"] = data["created_at"] or datetime.utcnow()
    session.add(ValidationProfile(**data))
    session.commit()
    return get_profile(session, profile.id)


def ensure_baseline(session) -> Profile:
    if session.get(ValidationProfile, BASELINE_ID) is None:
        return save(session, baseline_profile())
    return get_profile(session, BASELINE_ID)


def get_profile(session, profile_id: str) -> Optional[Profile]:
    row = session.get(ValidationProfile, profile_id)
    return None if row is None else _from_row(row)


def list_profiles(session) -> List[Profile]:
    rows = session.query(ValidationProfile).order_by(ValidationProfile.created_at).all()
    return [_from_row(r) for r in rows]


class PromotionConflict(ProfileError):
    """The profile is not exploratory."""


def promote(session, profile_id: str, actor: str, reason: str) -> Profile:
    """The only change ever made to a stored profile."""
    row = session.get(ValidationProfile, profile_id)
    if row is None:
        raise KeyError(profile_id)
    if row.status != "exploratory":
        raise PromotionConflict([f"only exploratory profiles can be promoted (status: {row.status})"])
    errors = validate_settings(row.settings, "official")
    if not actor:
        errors.append("actor is required")
    if len((reason or "").strip()) < MIN_REASON:
        errors.append(f"reason must be at least {MIN_REASON} characters")
    if errors:
        raise ProfileError(errors)
    row.status, row.promoted_at, row.promoted_by, row.reason = "official", datetime.utcnow(), actor, reason
    session.add(ValidationAudit(profile_id=row.id, action="promote_profile", actor=actor, reason=reason,
                                before={"status": "exploratory"}, after={"status": "official"}))
    session.commit()
    return _from_row(row)
