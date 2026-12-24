"""Ledger writes for the manual backtest and optimisation paths.

A write failure propagates: an unrecorded trial is not allowed.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from market.daily import daily_returns
from market.timebase import PERIODS_PER_YEAR
from validation.ledger import record_trial
from validation.stats import annualised_sharpe


def sharpe_of_curve(equity_curve, initial: float, exchange: str) -> Optional[float]:
    if not equity_curve:
        return None
    series = pd.Series([p["value"] for p in equity_curve],
                       index=pd.DatetimeIndex(pd.to_datetime([p["ts"] for p in equity_curve])))
    return annualised_sharpe(daily_returns(series, initial, exchange).to_numpy(), PERIODS_PER_YEAR.get(exchange, 365))


def record_manual_run(session, *, strategy, symbol, exchange, timeframe, parameters, result, run_id,
                      initial_capital) -> None:
    record_trial(session, strategy=strategy, symbol=symbol, exchange=exchange, timeframe=timeframe,
                 params=parameters, context="manual", first_run_id=run_id,
                 sharpe_net=sharpe_of_curve(result.get("equity_curve"), initial_capital, exchange))


def record_optimisation(session, *, strategy, symbol, exchange, timeframe, optimisation, run_id) -> None:
    """One row per evaluated combination."""
    for row in optimisation["all_results"]:
        record_trial(session, strategy=strategy, symbol=symbol, exchange=exchange, timeframe=timeframe,
                     params=row["parameters"], context="manual", first_run_id=run_id)
