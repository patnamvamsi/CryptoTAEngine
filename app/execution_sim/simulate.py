"""Reference simulator (tests and parity) and the public run_model entry point."""
from __future__ import annotations

import math
from typing import List, Optional

import numpy as np
import pandas as pd

from execution_sim.costs import CostProfile, resolve_cost_profile
from execution_sim.records import Fill, RunResult, make_result, make_trade
from execution_sim.window import model_target, start_index, windowed_target
from strategies.signals.base import Position, SignalModel
from market.timebase import SESSION_VENUES

CASH_BUFFER = 1.0 - 1e-9
ENGINES = ("backtrader", "reference")


def entry_quantity(cash: float, fill: float, commission: float, lot_integer: bool) -> float:
    qty = cash / (fill * (1.0 + commission)) * CASH_BUFFER
    return float(math.floor(qty)) if lot_integer else qty


def decision_trace(model: SignalModel, bars: pd.DataFrame) -> np.ndarray:
    """Raw targets for every bar, filled at the next open, with no window overrides."""
    ind = model.prepare(bars)
    state = model.new_state()
    opens = bars["open"].to_numpy(dtype="float64")
    pos, pending = Position(), 0
    out = np.zeros(len(bars), dtype=int)
    for i in range(len(bars)):
        if pending != pos.side:
            pos = Position(1, i, float(opens[i])) if pending else Position()
        pending = out[i] = model_target(model, i, ind, pos, state)
    return out


def simulate(model: SignalModel, bars: pd.DataFrame, *, trade_start=None, initial: float = 10_000.0,
             cost: CostProfile, lot_integer: bool = False) -> RunResult:
    n = len(bars)
    s = start_index(bars, trade_start)
    ind = model.prepare(bars)
    state = model.new_state()
    opens = bars["open"].to_numpy(dtype="float64")
    closes = bars["close"].to_numpy(dtype="float64")
    c, slip = cost.commission, cost.slippage

    cash, qty = float(initial), 0.0
    pos, pending = Position(), 0
    entry: Optional[Fill] = None
    trades: List = []
    equity = np.empty(n)
    in_market = 0
    for i in range(n):
        ts, ref = bars.index[i].to_pydatetime(), float(opens[i])
        if pending and not pos.side:
            price = ref * (1.0 + slip)
            size = entry_quantity(cash, price, c, lot_integer)
            if size > 0:
                entry = Fill(i, ts, ref, price, size, c * size * price)
                cash -= size * price + entry.commission
                qty, pos = size, Position(1, i, price)
        elif not pending and pos.side:
            price = ref * (1.0 - slip)
            exit_ = Fill(i, ts, ref, price, qty, c * qty * price)
            cash += qty * price - exit_.commission
            trades.append(make_trade(entry, exit_))
            qty, pos, entry = 0.0, Position(), None
        equity[i] = cash + qty * closes[i]
        if i >= s and pos.side:
            in_market += 1
        pending = windowed_target(model_target(model, i, ind, pos, state), i, n, s)

    series = pd.Series(equity[s:], index=bars.index[s:], name="equity")
    return make_result(series, trades, in_market, initial, model.params, cost, exchange=model.exchange)


def run_model(model: SignalModel, bars: pd.DataFrame, *, trade_start=None, initial: float = 10_000.0,
              cost: Optional[CostProfile] = None, lot_integer: Optional[bool] = None,
              engine: str = "backtrader", intrabar: Optional[pd.DataFrame] = None,
              force_order_engine: bool = False) -> RunResult:
    """Public entry point. Reported runs use backtrader, except models that need orders,
    shorts, units or sessions: those run on the order-level reference simulator (DEC-15)."""
    if engine not in ENGINES:
        raise ValueError(f"unknown engine {engine!r}")
    if len(bars) == 0:
        raise ValueError("no bars")
    cost = cost or resolve_cost_profile(model.exchange)
    if lot_integer is None:
        lot_integer = model.exchange in SESSION_VENUES
    # options: the strategy runs on the underlying, its positions become structures
    if model.exchange == "us_options":
        from execution_sim.options_sim import simulate_options
        return simulate_options(model, bars, trade_start=trade_start, initial=initial, cost=cost)
    # futures accounts (contracts, rolls, interest, margin) exist only in the order engine
    if force_order_engine or model.needs_order_engine or model.exchange == "us_futures":
        from execution_sim.order_sim import simulate_orders
        return simulate_orders(model, bars, trade_start=trade_start, initial=initial, cost=cost,
                               lot_integer=lot_integer, intrabar=intrabar)
    if engine == "reference":
        run = simulate
    else:
        from execution_sim.bt_executor import run_backtrader as run
    return run(model, bars, trade_start=trade_start, initial=initial, cost=cost, lot_integer=lot_integer)
