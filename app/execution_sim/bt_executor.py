"""Generic backtrader executor for signal models (04 §4, DEC-02)."""
from __future__ import annotations

import backtrader as bt
import numpy as np
import pandas as pd

from core.exceptions import BacktestError
from execution_sim.costs import CostProfile
from execution_sim.records import Fill, RunResult, make_result, make_trade
from execution_sim.simulate import entry_quantity
from execution_sim.window import model_target, start_index, windowed_target
from strategies.signals.base import Position

_BAD_STATUS = ("Margin", "Rejected", "Canceled", "Expired", "Partial")


class SignalModelExecutor(bt.Strategy):
    params = (("model", None), ("ind", None), ("trade_start_idx", 0), ("cost", None),
              ("n_bars", 0), ("lot_integer", False))

    def __init__(self):
        self.state = self.p.model.new_state()
        self.pending = 0
        self.pos = Position()
        self.entry = None
        self.round_trips = []
        self.equity = np.full(self.p.n_bars, np.nan)
        self.in_market = 0
        self.open_orders = 0

    def next_open(self):
        if self.open_orders:
            raise BacktestError("an order from an earlier bar was never filled")
        if self.pending and not self.position:
            price = self.data.open[0] * (1.0 + self.p.cost.slippage)
            size = entry_quantity(self.broker.getcash(), price, self.p.cost.commission, self.p.lot_integer)
            if size > 0:
                self.open_orders += 1
                self.buy(size=size)
        elif not self.pending and self.position:
            self.open_orders += 1
            self.close()

    def next(self):
        i = len(self.data) - 1
        self.equity[i] = self.broker.getvalue()
        if i >= self.p.trade_start_idx and self.pos.side:
            self.in_market += 1
        target = model_target(self.p.model, i, self.p.ind, self.pos, self.state)
        self.pending = windowed_target(target, i, self.p.n_bars, self.p.trade_start_idx)

    def notify_order(self, order):
        if order.status in (order.Submitted, order.Accepted):
            return
        status = order.getstatusname()
        if status in _BAD_STATUS:
            raise BacktestError(f"order {status} at bar {len(self.data) - 1}")
        self.open_orders -= 1
        i = len(self.data) - 1
        fill = Fill(i, self.data.datetime.datetime(0), float(self.data.open[0]),
                    float(order.executed.price), abs(float(order.executed.size)),
                    float(order.executed.comm))
        if order.isbuy():
            self.entry, self.pos = fill, Position(1, i, fill.price)
        else:
            self.round_trips.append(make_trade(self.entry, fill))
            self.entry, self.pos = None, Position()


def run_backtrader(model, bars: pd.DataFrame, *, trade_start=None, initial: float = 10_000.0,
                   cost: CostProfile, lot_integer: bool = False) -> RunResult:
    n = len(bars)
    s = start_index(bars, trade_start)
    cerebro = bt.Cerebro(cheat_on_open=True, stdstats=False)
    cerebro.broker.setcash(float(initial))
    cerebro.broker.setcommission(commission=cost.commission)
    if cost.slippage:
        cerebro.broker.set_slippage_perc(perc=cost.slippage, slip_open=True, slip_limit=True,
                                         slip_match=True, slip_out=True)
    cerebro.adddata(bt.feeds.PandasData(dataname=bars, openinterest=None))
    cerebro.addstrategy(SignalModelExecutor, model=model, ind=model.prepare(bars), trade_start_idx=s,
                        cost=cost, n_bars=n, lot_integer=lot_integer)
    strategy = cerebro.run()[0]
    if strategy.open_orders or strategy.entry is not None:
        raise BacktestError("run ended with an unfilled order or an open position")
    if np.isnan(strategy.equity).any():
        raise BacktestError("backtrader skipped bars")
    series = pd.Series(strategy.equity[s:], index=bars.index[s:], name="equity")
    return make_result(series, strategy.round_trips, strategy.in_market, initial, model.params, cost,
                       exchange=model.exchange)
