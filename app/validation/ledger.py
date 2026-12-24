"""Append-only, deduplicated log of every parameter combination ever evaluated."""
from __future__ import annotations

import hashlib
import json
import math
from typing import List, Optional

import numpy as np
from sqlalchemy import func, or_, select
from sqlalchemy.dialects import postgresql, sqlite

from strategies.registry import STRATEGY_META
from strategies.signals.registry import SIGNAL_REGISTRY
from validation.store import TrialLedger as TrialRow

CONTEXTS = ("base_run", "wfa_is", "manual")
_NOT_A_TRIAL_PARAMETER = ("position_size", "printlog")
_KEY = ["strategy", "symbol", "timeframe", "params_hash"]


def _normalise(value):
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.number)):
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("trial parameters must be finite")
        return int(value) if value == int(value) else round(value, 10)
    return value


def canonical_params(strategy: str, params: Optional[dict]) -> dict:
    """All parameters of the strategy, defaults filled, numbers normalised. An options plan
    (us_options, ``opt_*`` keys) is part of the combination: every field filled and checked."""
    from data.us_options import split_params
    params, plan = split_params(params)
    extra = plan.as_params() if plan is not None else {}
    if strategy in SIGNAL_REGISTRY:
        defaults = {p.name: p.default for p in SIGNAL_REGISTRY[strategy].params}
        unknown = sorted(set(params) - set(defaults))
        if unknown:
            raise ValueError(f"{strategy}: unknown parameters {unknown}")
    elif strategy in STRATEGY_META:
        defaults = dict(STRATEGY_META[strategy]["parameters"])
    else:
        raise ValueError(f"unknown strategy: {strategy}")
    merged = {**defaults, **params, **extra}
    return {k: _normalise(v) for k, v in sorted(merged.items()) if k not in _NOT_A_TRIAL_PARAMETER}


def params_hash(params: dict) -> str:
    text = json.dumps({k: _normalise(v) for k, v in params.items()}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def record_trial(session, *, strategy, symbol, exchange, timeframe, params, context,
                 sharpe_net=None, validation_id=None, first_run_id=None) -> bool:
    """Insert and commit. Returns True if this combination is new."""
    if context not in CONTEXTS:
        raise ValueError(f"unknown trial context: {context}")
    canonical = canonical_params(strategy, params)
    if sharpe_net is not None and not math.isfinite(sharpe_net):
        sharpe_net = None
    insert = {"sqlite": sqlite.insert, "postgresql": postgresql.insert}[session.get_bind().dialect.name]
    statement = insert(TrialRow).values(
        strategy=strategy, symbol=symbol.upper(), exchange=exchange, timeframe=timeframe,
        params=canonical, params_hash=params_hash(canonical), context=context,
        sharpe_net=None if sharpe_net is None else float(sharpe_net),
        validation_id=validation_id, first_run_id=first_run_id,
    ).on_conflict_do_nothing(index_elements=_KEY)
    result = session.execute(statement)
    session.commit()
    return result.rowcount == 1


def _covers(symbol: str):
    """Trials on this symbol, including multi-series strategies stored as "A|B" (file 13 C6).
    For a pair "A|B": every trial touching A or B (file 15: the pair is mined from both)."""
    if "|" in symbol:
        return or_(*(_covers(leg) for leg in symbol.split("|") if leg))
    s = symbol.upper()
    column = TrialRow.symbol
    return or_(column == s, column.startswith(s + "|", autoescape=True),
               column.endswith("|" + s, autoescape=True), column.contains("|" + s + "|", autoescape=True))


def count_trials(session, symbol: str) -> int:
    query = select(func.count()).select_from(TrialRow).where(_covers(symbol))
    return int(session.execute(query).scalar_one())


def list_trials(session, symbol: str) -> List[TrialRow]:
    query = select(TrialRow).where(_covers(symbol)).order_by(TrialRow.id)
    return list(session.execute(query).scalars())
