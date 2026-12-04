"""Strategy against beta-matched buy and hold."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from execution_sim.costs import CostProfile
from validation.stats import annualised_sharpe, max_drawdown_from_returns

MIN_COVERAGE = 0.99
_ZERO = 1e-12


@dataclass(frozen=True)
class BenchResult:
    beta: Optional[float]
    alpha_ann: Optional[float]
    t_alpha: Optional[float]
    ir_ann: Optional[float]
    n_days: int
    n_trades: int
    bh_total_return: float
    bh_sharpe_ann: float
    bh_mdd: float
    strategy_total_return: float
    strategy_sharpe_ann: float
    strategy_mdd: float
    corr_to_breakout: Optional[float] = None
    na_reason: Optional[str] = None


def buy_and_hold(daily_bars: pd.DataFrame, span, cost: CostProfile) -> pd.Series:
    """Daily returns: bought at the first day's open, sold at the last day's close."""
    start, end = pd.Timestamp(span[0]), pd.Timestamp(span[1])
    window = daily_bars[(daily_bars.index >= start) & (daily_bars.index < end)]
    if window.empty:
        raise ValueError("no daily bars in the benchmark span")
    value = window["close"].astype("float64").copy()
    value.iloc[-1] *= (1.0 - cost.slippage) * (1.0 - cost.commission)
    previous = value.shift(1)
    previous.iloc[0] = window["open"].iloc[0] * (1.0 + cost.slippage) * (1.0 + cost.commission)
    return (value / previous - 1.0).rename("buy_and_hold")


def _total(r: np.ndarray) -> float:
    return float(np.prod(1.0 + r) - 1.0)


def benchmark_vs_buyhold(strat_daily: pd.Series, bench_daily: pd.Series, trades, ppy: int) -> BenchResult:
    joined = pd.concat([strat_daily.rename("s"), bench_daily.rename("b")], axis=1, join="inner").dropna()
    if not len(strat_daily) or len(joined) < MIN_COVERAGE * len(strat_daily):
        raise ValueError(f"benchmark covers {len(joined)} of {len(strat_daily)} strategy days")
    s, b = joined["s"].to_numpy(), joined["b"].to_numpy()
    stats = dict(
        n_days=len(joined), n_trades=len(trades),
        bh_total_return=_total(b), bh_sharpe_ann=annualised_sharpe(b, ppy), bh_mdd=max_drawdown_from_returns(b),
        strategy_total_return=_total(s), strategy_sharpe_ann=annualised_sharpe(s, ppy),
        strategy_mdd=max_drawdown_from_returns(s),
    )

    def unavailable(reason, beta=None):
        return BenchResult(beta, None, None, None, na_reason=reason, **stats)

    if len(joined) < 2 or np.ptp(b) == 0:
        return unavailable("benchmark has no variance")
    beta = float(np.cov(s, b, ddof=1)[0, 1] / np.var(b, ddof=1))
    if not beta > _ZERO:
        return unavailable("beta <= 0: no beta-matched benchmark", beta)
    x = s - beta * b
    spread = float(x.std(ddof=1))
    if spread <= _ZERO:
        return unavailable("excess return has no variance", beta)
    ratio = float(x.mean()) / spread
    return BenchResult(beta, float(x.mean()) * ppy, ratio * math.sqrt(len(x)), ratio * math.sqrt(ppy), **stats)


def correlation(a: pd.Series, b: pd.Series) -> Optional[float]:
    joined = pd.concat([a, b], axis=1, join="inner").dropna()
    if len(joined) < 2 or np.ptp(joined.iloc[:, 0]) == 0 or np.ptp(joined.iloc[:, 1]) == 0:
        return None
    return float(joined.corr().iloc[0, 1])
