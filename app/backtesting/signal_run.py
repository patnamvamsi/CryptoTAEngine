"""Manual backtest of a signal strategy, in the legacy /backtest response shape."""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from backtesting.serialize import jsonable
from data.us_options import OptionsPlan, attach_plan, is_options, split_params
from execution_sim.costs import resolve_cost_profile
from execution_sim.records import to_legacy
from execution_sim.simulate import run_model
from market.bars import BarRequest, load_bars
from strategies.signals.registry import create
from market.timebase import SESSION_VENUES


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def warmup_calendar_days(exchange: str, warmup_days: int) -> int:
    """NSE warm-up is counted in sessions, so reach further back on the calendar."""
    if exchange in SESSION_VENUES:
        return math.ceil(warmup_days * 1.5) + 10
    return warmup_days


def manual_costs(exchange: str, commission: float):
    """The request may raise commission above the profile, never lower it."""
    profile = resolve_cost_profile(exchange)
    if profile.per_contract:
        basis = ("per-contract commission and fees plus a modelled half-spread per leg" if profile.key.startswith("us_options")
                 else "per-contract commission and tick slippage from the contract spec")
        return profile, f"{profile.key}: {basis}; the request's commission rate does not apply"
    requested = commission * 1e4
    if requested >= profile.commission_bps - 1e-9:
        return resolve_cost_profile(exchange, overrides={"commission_bps": requested}), None
    note = (f"commission {requested:g} bps raised to the {profile.key} "
            f"profile value of {profile.commission_bps:g} bps")
    return profile, note


def run_signal_backtest(*, job_id: str, strategy: str, symbol: str, exchange: str, timeframe: str,
                        start: datetime, end: datetime, initial_capital: float, commission: float,
                        parameters: Optional[dict], provider, data_coverage: Optional[dict] = None) -> dict:
    began = time.time()
    start, end = _naive_utc(start), _naive_utc(end)
    parameters, plan = split_params(parameters)
    model = create(strategy, parameters, exchange, timeframe)
    data_start = start - timedelta(days=warmup_calendar_days(exchange, model.warmup_days()))
    bars = load_bars(BarRequest(exchange, symbol, timeframe, data_start, end + timedelta(minutes=1)),
                     provider)
    if is_options(exchange):
        plan = plan or OptionsPlan()
        attach_plan(bars, plan)
    cost, note = manual_costs(exchange, commission)
    run = run_model(model, bars, trade_start=start, initial=initial_capital, cost=cost)
    result = to_legacy(run, symbol=symbol)
    result.update(jsonable({
        "job_id": job_id,
        "strategy": strategy,
        "engine": "signal",
        "intent_replay": [],
        "plot_html": None,
        "data_coverage": data_coverage,
        "costs": {"key": cost.key, "commission_bps": cost.commission_bps,
                  "slippage_bps": cost.slippage_bps},
        "cost_note": note,
        "warmup": {"required_bars": model.n(model.warmup_days()),
                   "available_bars": int((bars.index < start).sum()),
                   "gap_bars": bars.attrs.get("gap_bars", 0)},
        "execution_time": time.time() - began,
    }))
    if "options" in run.diagnostics:
        # plan, structures opened and dropped, expiries, assignments, costs, interest (us_options)
        result["options"] = jsonable(run.diagnostics["options"])
        result["parameters"] = {**result["parameters"], **plan.as_params()}    # the plan is a trial parameter
    if "futures" in run.diagnostics:
        # contract, rolls carried and their cost, interest credited, margin calls (us_futures)
        result["futures"] = jsonable({**run.diagnostics["futures"],
                                      "rolls_adjusted": bars.attrs.get("futures_rolls", [])})
    return result
