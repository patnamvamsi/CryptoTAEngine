"""Order-level reference simulator (file 13 C1-C4).

Authoritative for resting orders, shorts, units, sessions and funding (DEC-15).
Models that use none of these keep running through ``simulate``; this engine reproduces
that result for them (tested), so the two never disagree on the shared ground.
"""
from __future__ import annotations

import math
from datetime import timedelta
from typing import List, Optional

import numpy as np
import pandas as pd

from execution_sim.costs import CostProfile, PreflightError
from execution_sim.orders import BarFill, is_entry, resolve_bar, validate_order
from execution_sim.records import Fill, RunResult, Trade, make_package_trade, make_result
from execution_sim.window import start_index
from market.timebase import bars_per_day
from strategies.signals.base import Order, Position, SignalModel, orders_from_decision

CASH_BUFFER = 1.0 - 1e-9


class Intrabar:
    """Finer bars (normally 1m) held as arrays, so one bar's sub-bars are found by binary
    search. Build once per validation run and pass to every simulation of that symbol."""

    def __init__(self, bars: pd.DataFrame):
        if len(bars) and not bars.index.is_monotonic_increasing:
            raise ValueError("intrabar bars must be in time order")
        self.ts = bars.index.asi8 if len(bars) else np.array([], dtype="int64")
        self.o = bars["open"].to_numpy(dtype="float64")
        self.h = bars["high"].to_numpy(dtype="float64")
        self.l = bars["low"].to_numpy(dtype="float64")
        self.c = bars["close"].to_numpy(dtype="float64")
        self.first = bars.index[0] if len(bars) else None
        self.last = bars.index[-1] if len(bars) else None

    def __len__(self) -> int:
        return len(self.ts)

    @classmethod
    def of(cls, value) -> Optional["Intrabar"]:
        if value is None or isinstance(value, Intrabar):
            return value
        return cls(value)

    def window(self, start: pd.Timestamp, end: pd.Timestamp):
        """Sub-bars with start <= ts < end, as (o, h, l, c) tuples; None if there are none."""
        a = int(np.searchsorted(self.ts, start.value, side="left"))
        b = int(np.searchsorted(self.ts, end.value, side="left"))
        if a >= b:
            return None
        return list(zip(self.o[a:b], self.h[a:b], self.l[a:b], self.c[a:b]))


class OrderEngine:
    """Steps one model through bars. ``step(i)`` resolves the orders issued at ``i-1``
    against bar ``i``, marks the account at the close, then asks the model for ``i``."""

    def __init__(self, model: SignalModel, bars: pd.DataFrame, *, trade_start=None,
                 initial: float = 10_000.0, cost: CostProfile, lot_integer: bool = False,
                 intrabar=None):
        if not model.long_only and cost.funding_bps_per_day is None:
            raise PreflightError(
                f"{model.id} can go short: cost profile {cost.key} needs funding_bps_per_day "
                "(a stored funding series is not available)")
        self.model, self.bars, self.cost, self.lot_integer = model, bars, cost, lot_integer
        model.run_cost = cost   # models that keep shadow books price them like the live run
        model.run_initial = float(initial)   # e.g. a shadow book's starting account (file 14)
        self.n = len(bars)
        self.s = start_index(bars, trade_start)
        self.ind = model.prepare(bars)
        self.state = model.new_state()
        self.o = bars["open"].to_numpy(dtype="float64")
        self.h = bars["high"].to_numpy(dtype="float64")
        self.l = bars["low"].to_numpy(dtype="float64")
        self.c = bars["close"].to_numpy(dtype="float64")
        self.max_units = int(model.max_units)
        self.bpd = bars_per_day(model.exchange, model.timeframe)
        self.intrabar = Intrabar.of(intrabar)
        self.bar_span = timedelta(days=1) / self.bpd
        self.initial = float(initial)
        self.cash, self.qty, self.units, self.side = float(initial), 0.0, 0, 0
        self.entry_index: Optional[int] = None
        self.entries: List[Fill] = []
        self.exits: List[Fill] = []
        self.funding_paid = 0.0
        self.pending: List[Order] = []
        self.trades: List[Trade] = []
        self.equity = np.full(self.n, np.nan)
        self.in_market = 0
        self.ambiguous_bars = 0
        self.dropped_entries = 0
        self.unreplayed_bars = 0    # bars with orders to resolve but no finer bars available
        self.last_closed_pnl: Optional[float] = None
        self.last_exit = (None, "", 0)       # (bar index, tag, side) of the latest exit fill

    # --- account -----------------------------------------------------------------
    def position(self) -> Position:
        exit_index, exit_tag, exit_side = self.last_exit
        if not self.side:
            return Position(last_exit_index=exit_index, last_exit_tag=exit_tag, last_exit_side=exit_side)
        notional = sum(f.qty * f.price for f in self.entries)
        quantity = sum(f.qty for f in self.entries)
        before = self.entry_index - 1
        entry_equity = float(self.equity[before]) if before >= 0 and np.isfinite(self.equity[before]) \
            else self.initial
        return Position(self.side, self.entry_index, notional / quantity, self.units,
                        exit_index, exit_tag, exit_side, abs(self.qty), entry_equity)

    def _fill(self, i: int, bf: BarFill) -> None:
        order, ref = bf.order, bf.raw
        c, slip = self.cost.commission, self.cost.slippage
        buy = order.action in ("enter_long", "exit_short")
        price = ref * (1.0 + slip) if buy else ref * (1.0 - slip)
        ts = self.bars.index[i].to_pydatetime()
        if is_entry(order):
            if self.units + order.units > self.max_units:
                return
            direction = 1 if order.action == "enter_long" else -1
            equity = self.cash + self.qty * ref
            size = equity / self.max_units * order.units / (price * (1.0 + c)) * CASH_BUFFER
            if direction == 1:
                size = min(size, self.cash / (price * (1.0 + c)) * CASH_BUFFER)
            if self.lot_integer:
                size = float(math.floor(size))
            if not size > 0:
                return
            commission = c * size * price
            self.cash += (-1 if direction == 1 else 1) * size * price - commission
            self.qty += direction * size
            if not self.side:
                self.entry_index = i
            self.side, self.units = direction, self.units + order.units
            self.entries.append(Fill(i, ts, ref, price, size, commission))
            return
        taken = min(order.units, self.units)
        size = abs(self.qty) if taken == self.units else abs(self.qty) * taken / self.units
        commission = c * size * price
        if self.side == 1:
            self.cash += size * price - commission
            self.qty -= size
        else:
            self.cash -= size * price + commission
            self.qty += size
        self.units -= taken
        self.exits.append(Fill(i, ts, ref, price, size, commission))
        self.last_exit = (i, order.tag, self.side)
        if self.units == 0:
            trade = make_package_trade(self.entries, self.exits, self.side, self.funding_paid)
            self.trades.append(trade)
            self.last_closed_pnl = trade.net_pnl
            self.qty, self.side, self.entry_index = 0.0, 0, None
            self.entries, self.exits, self.funding_paid = [], [], 0.0

    # --- one bar -----------------------------------------------------------------
    def _finer(self, i: int):
        if self.intrabar is None:
            return None
        start = self.bars.index[i]
        sub = self.intrabar.window(start, start + self.bar_span)
        if sub is None:
            self.unreplayed_bars += 1
        return sub

    def _resolve(self, i: int) -> None:
        pending, self.pending = self.pending, []
        session = self.model.session
        if session is not None:
            inside = session.inside(self.bars.index[i])
            kept = [od for od in pending if inside or not is_entry(od)]
            self.dropped_entries += len(pending) - len(kept)
            pending = kept
        if not pending:
            return
        fills, ambiguous = resolve_bar(pending, self.side, self.units, self.max_units,
                                       self.o[i], self.h[i], self.l[i], self.c[i], self._finer(i))
        self.ambiguous_bars += ambiguous
        for bf in fills:
            self._fill(i, bf)

    def _orders_from(self, decision) -> List[Order]:
        orders = orders_from_decision(decision, self.position(), self.max_units, self.model.long_only,
                                      self.model.id)
        for order in orders:
            validate_order(order)
        return orders

    def step(self, i: int) -> None:
        self._resolve(i)
        rate = self.cost.funding_bps_per_day
        if rate is not None and self.qty:
            charge = abs(self.qty) * self.c[i] * rate / 1e4 / self.bpd
            self.cash -= charge
            self.funding_paid += charge
        self.equity[i] = self.cash + self.qty * self.c[i]
        if i >= self.s and self.qty:
            self.in_market += 1
        orders = self._orders_from(self.model.decide(i, self.ind, self.position(), self.state))
        if i + 1 < self.s:
            orders = []
        elif i >= self.n - 2:       # flat by the open of the last bar (DEC-05)
            orders = ([Order("market", "exit_long" if self.side == 1 else "exit_short", units=self.units)]
                      if self.side else [])
        self.pending = orders

    def current_equity(self, i: int) -> float:
        return float(self.equity[i])


def simulate_orders(model: SignalModel, bars: pd.DataFrame, *, trade_start=None, initial: float = 10_000.0,
                    cost: CostProfile, lot_integer: bool = False,
                    intrabar=None) -> RunResult:
    engine = OrderEngine(model, bars, trade_start=trade_start, initial=initial, cost=cost,
                         lot_integer=lot_integer, intrabar=intrabar)
    for i in range(engine.n):
        engine.step(i)
    series = pd.Series(engine.equity[engine.s:], index=bars.index[engine.s:], name="equity")
    diagnostics = {"engine": "order_sim", "ambiguous_bars": engine.ambiguous_bars,
                   "dropped_entries": engine.dropped_entries, "intrabar": intrabar is not None,
                   "unreplayed_bars": engine.unreplayed_bars}
    return make_result(series, engine.trades, engine.in_market, initial, model.params, cost, diagnostics)
