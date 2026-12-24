"""Trade and run records, and the mapping to the legacy /backtest response."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Sequence

import pandas as pd

from backtesting.metrics import PerformanceMetrics
from backtesting.serialize import jsonable
from execution_sim.costs import CostProfile
from market.daily import daily_equity, daily_returns


@dataclass(frozen=True)
class Trade:
    entry_ts: datetime
    exit_ts: datetime
    side: int
    qty: float
    entry_ref: float      # bar opens
    exit_ref: float
    entry_fill: float
    exit_fill: float
    notional: float       # qty * entry_fill
    gross_pnl: float      # side * qty * (exit_ref - entry_ref)
    slippage_cost: float
    commission: float
    net_pnl: float        # gross - slippage - commission
    ret: float            # net_pnl / notional
    gross_ret: float
    cost_ret: float
    bars_held: int        # exit index - entry index
    funding: float = 0.0  # funding paid while held; included in net_pnl and cost_ret


@dataclass(frozen=True)
class Fill:
    index: int
    ts: datetime
    ref: float            # bar open
    price: float          # including slippage
    qty: float            # positive
    commission: float


def make_trade(entry: Fill, exit_: Fill, side: int = 1) -> Trade:
    qty = entry.qty
    notional = qty * entry.price
    gross = side * qty * (exit_.ref - entry.ref)
    slippage = qty * (abs(entry.price - entry.ref) + abs(exit_.price - exit_.ref))
    commission = entry.commission + exit_.commission
    net = gross - slippage - commission
    return Trade(
        entry_ts=entry.ts, exit_ts=exit_.ts, side=side, qty=qty,
        entry_ref=entry.ref, exit_ref=exit_.ref, entry_fill=entry.price, exit_fill=exit_.price,
        notional=notional, gross_pnl=gross, slippage_cost=slippage, commission=commission,
        net_pnl=net, ret=net / notional, gross_ret=gross / notional,
        cost_ret=(slippage + commission) / notional, bars_held=exit_.index - entry.index,
    )


def make_package_trade(entries: Sequence[Fill], exits: Sequence[Fill], side: int,
                       funding: float = 0.0) -> Trade:
    """One trade for statistics: everything from flat to flat (file 13 C3).

    ret = sum(net pnl) / sum(entry notional). Entry and exit quantities are equal.
    """
    qty = sum(f.qty for f in entries)
    notional = sum(f.qty * f.price for f in entries)
    entry_ref = sum(f.qty * f.ref for f in entries)
    exit_ref = sum(f.qty * f.ref for f in exits)
    gross = side * (exit_ref - entry_ref)
    slippage = sum(f.qty * abs(f.price - f.ref) for f in (*entries, *exits))
    commission = sum(f.commission for f in (*entries, *exits))
    net = gross - slippage - commission - funding
    return Trade(
        entry_ts=entries[0].ts, exit_ts=exits[-1].ts, side=side, qty=qty,
        entry_ref=entry_ref / qty, exit_ref=exit_ref / qty,
        entry_fill=notional / qty, exit_fill=sum(f.qty * f.price for f in exits) / qty,
        notional=notional, gross_pnl=gross, slippage_cost=slippage, commission=commission,
        net_pnl=net, ret=net / notional, gross_ret=gross / notional,
        cost_ret=(slippage + commission + funding) / notional,
        bars_held=exits[-1].index - entries[0].index, funding=funding,
    )


@dataclass
class RunResult:
    equity: pd.Series        # per bar, from trade_start
    daily: pd.Series         # daily returns from trade_start
    trades: List[Trade]
    in_market_bars: int
    total_bars: int
    initial: float
    final: float
    params: dict
    cost: CostProfile
    # order-engine counters: ambiguous_bars, dropped_entries, skipped_bars, biases ...
    diagnostics: dict = field(default_factory=dict)
    exchange: Optional[str] = None   # decides the day of each bar (market/daily.py)


def make_result(equity: pd.Series, trades, in_market_bars: int, initial: float,
                params: dict, cost: CostProfile, diagnostics: dict = None,
                exchange: Optional[str] = None) -> RunResult:
    return RunResult(
        equity=equity, daily=daily_returns(equity, initial, exchange), trades=list(trades),
        in_market_bars=in_market_bars, total_bars=len(equity), initial=float(initial),
        final=float(equity.iloc[-1]), params=dict(params), cost=cost,
        diagnostics=dict(diagnostics or {}), exchange=exchange,
    )


def _legacy_trade(trade: Trade, symbol: str) -> dict:
    return {
        "entry_date": trade.entry_ts.isoformat(),
        "exit_date": trade.exit_ts.isoformat(),
        "symbol": symbol,
        "side": "BUY" if trade.side > 0 else "SELL",
        "entry_price": trade.entry_fill,
        "exit_price": trade.exit_fill,
        "quantity": trade.qty,
        "pnl": trade.net_pnl,
        "pnl_percent": trade.ret * 100.0,
        "commission": trade.commission,
        "status": "closed",
    }


def to_legacy(result: RunResult, symbol: str = "UNKNOWN") -> dict:
    """The existing /backtest response shape. Metrics are computed on daily equity."""
    trades = [_legacy_trade(t, symbol) for t in result.trades]
    # The initial capital leads the series so the first day's move is counted.
    values = [result.initial] + daily_equity(result.equity, result.exchange).tolist()
    return jsonable({
        "symbol": symbol,
        "initial_capital": result.initial,
        "final_capital": result.final,
        "parameters": result.params,
        "metrics": PerformanceMetrics.calculate_all(values, trades, result.initial),
        "trades": trades,
        "equity_curve": PerformanceMetrics.calculate_equity_curve(
            result.equity.tolist(), list(result.equity.index)),
        "status": "completed",
    })
