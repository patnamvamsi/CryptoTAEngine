"""Run one parameter set over one segment, and join segments."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pandas as pd

from backtesting.signal_run import warmup_calendar_days
from execution_sim.costs import CostProfile, resolve_cost_profile
from execution_sim.records import RunResult
from execution_sim.simulate import run_model
from market.timebase import PERIODS_PER_YEAR
from strategies.signals.registry import StrategyMeta, create
from validation.profiles import Profile
from validation.stats import annualised_sharpe, max_drawdown_from_returns

DEFAULT_CAPITAL = 10_000.0


def cost_for(exchange: str, profile: Profile) -> CostProfile:
    key = resolve_cost_profile(exchange).key
    return resolve_cost_profile(exchange, overrides=profile.get("costs.profile_overrides").get(key))


def warmup_delta(meta: StrategyMeta, exchange: str) -> pd.Timedelta:
    return pd.Timedelta(days=warmup_calendar_days(exchange, meta.warmup_days))


def segment(bars: pd.DataFrame, meta: StrategyMeta, exchange: str, start, end) -> pd.DataFrame:
    """Bars of [start, end) preceded by the warm-up. Nothing at or after end is visible."""
    first = pd.Timestamp(start) - warmup_delta(meta, exchange)
    return bars[(bars.index >= first) & (bars.index < pd.Timestamp(end))]


def run_params(meta: StrategyMeta, bars: pd.DataFrame, params: Optional[dict], exchange: str, timeframe: str,
               start, end, cost: CostProfile, initial: float = DEFAULT_CAPITAL,
               engine: str = "backtrader", intrabar=None) -> RunResult:
    """``intrabar``: finer bars (an ``Intrabar`` or DataFrame) that the order-level simulator
    replays to settle bars where more than one order could have filled. Ignored by target models."""
    model = create(meta.id, params, exchange, timeframe)
    return run_model(model, segment(bars, meta, exchange, start, end), trade_start=pd.Timestamp(start),
                     initial=initial, cost=cost, engine=engine, intrabar=intrabar)


def sharpe_of(result: RunResult, exchange: str) -> float:
    """Annualised net daily Sharpe. A run without trades scores 0."""
    if not result.trades:
        return 0.0
    return annualised_sharpe(result.daily.to_numpy(), PERIODS_PER_YEAR[exchange])


@dataclass
class Stitched:
    daily: pd.Series
    equity: pd.Series      # daily equity compounded from initial
    trades: List
    in_market_bars: int
    total_bars: int


def stitch(results: List[RunResult], initial: float = DEFAULT_CAPITAL) -> Stitched:
    daily = pd.concat([r.daily for r in results])
    if daily.index.duplicated().any() or not daily.index.is_monotonic_increasing:
        raise ValueError("segments overlap or are out of order")
    equity = pd.Series(initial * np.cumprod(1.0 + daily.to_numpy()), index=daily.index, name="equity")
    return Stitched(daily, equity, [t for r in results for t in r.trades],
                    sum(r.in_market_bars for r in results), sum(r.total_bars for r in results))


def summary(stitched: Stitched, exchange: str) -> dict:
    daily = stitched.daily.to_numpy()
    return {
        "sharpe": annualised_sharpe(daily, PERIODS_PER_YEAR[exchange]) if stitched.trades else 0.0,
        "mdd": max_drawdown_from_returns(daily),
        "trades": len(stitched.trades),
        "total_return": float(np.prod(1.0 + daily) - 1.0),
        "days": len(daily),
        "exposure": stitched.in_market_bars / stitched.total_bars if stitched.total_bars else 0.0,
    }
