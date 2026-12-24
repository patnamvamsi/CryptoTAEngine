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

from data import us_futures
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
        self.fut = self._futures_terms(model, bars, cost)

    # --- futures account (us_futures; owner decisions 2026-12-23) ---------------------
    def _futures_terms(self, model, bars, cost):
        """Contract, roll bars, T-bill rates and session flags for a futures run, else None.

        Account: whole contracts, notional = leverage x equity / max_units per unit at entry,
        P&L in points x multiplier (qty is held in index units: contracts x multiplier), costs
        per contract and in ticks, one extra round trip for a position carried across a roll,
        the T-bill rate credited on equity from the trade start (collateral earns interest),
        and liquidation at the next open when equity falls below maintenance margin."""
        if not us_futures.is_futures(model.exchange):
            return None
        terms = bars.attrs.get("futures")
        if terms is None:
            raise PreflightError("us_futures bars carry no contract terms (bars.attrs['futures']); "
                                 "load them through the market-data provider")
        if not cost.per_contract:
            raise PreflightError(f"us_futures needs a per-contract cost profile, got {cost.key}")
        self.roll = terms.roll_flags(bars.index, self.bar_span)
        self.rate = terms.daily_rates(bars.index)
        self.rth = np.array([us_futures.in_rth(ts) for ts in bars.index], dtype=bool)
        self.fee = terms.spec.commission * cost.contract_cost_scale
        self.tick_cost = terms.spec.tick * cost.contract_cost_scale    # per tick of slippage, in points
        self.futures_stats = {"rolls_carried": 0, "roll_costs": 0.0, "interest": 0.0,
                              "margin_calls": 0, "entries_below_one_contract": 0}
        return terms

    def _contracts(self, qty: float) -> int:
        return int(round(abs(qty) / self.fut.spec.multiplier))

    def _futures_bar_start(self, i: int) -> None:
        """Interest for the time since the previous bar, then the roll charge, both before any
        fill of bar ``i`` (the position carried into the bar is the one that rolled)."""
        if i == 0 or i <= self.s:
            return
        prev_equity = float(self.equity[i - 1])
        rate = float(self.rate[i])
        if rate and np.isfinite(prev_equity) and prev_equity > 0:
            days = (self.bars.index[i] - self.bars.index[i - 1]).total_seconds() / 86400.0
            interest = prev_equity * rate * days / 365.0
            self.cash += interest
            self.futures_stats["interest"] += interest
        if self.roll[i] and self.qty:
            n = self._contracts(self.qty)
            ticks = us_futures.SLIPPAGE_TICKS_RTH * us_futures.ROLL_LEGS
            charge = n * (2 * self.fee + ticks * self.tick_cost * self.fut.spec.multiplier)
            self.cash -= charge
            self.funding_paid += charge
            self.futures_stats["rolls_carried"] += 1
            self.futures_stats["roll_costs"] += charge

    def _fill_futures(self, i: int, bf: BarFill) -> None:
        order, ref = bf.order, bf.raw
        spec = self.fut.spec
        ticks = us_futures.SLIPPAGE_TICKS_RTH if self.rth[i] else us_futures.SLIPPAGE_TICKS_ETH
        buy = order.action in ("enter_long", "exit_short")
        price = ref + ticks * self.tick_cost if buy else ref - ticks * self.tick_cost
        ts = self.bars.index[i].to_pydatetime()
        if is_entry(order):
            if self.units + order.units > self.max_units:
                return
            direction = 1 if order.action == "enter_long" else -1
            equity = self.cash + self.qty * ref
            target = self.fut.leverage * equity / self.max_units * order.units
            contracts = int(math.floor(target / (price * spec.multiplier) * CASH_BUFFER))
            if contracts < 1:
                self.futures_stats["entries_below_one_contract"] += 1
                return
            size = contracts * spec.multiplier
            commission = self.fee * contracts
            self.cash += (-1 if direction == 1 else 1) * size * price - commission
            self.qty += direction * size
            if not self.side:
                self.entry_index = i
            self.side, self.units = direction, self.units + order.units
            self.entries.append(Fill(i, ts, ref, price, size, commission))
            return
        taken = min(order.units, self.units)
        held = self._contracts(self.qty)
        out = held if taken == self.units else max(1, min(held, int(round(held * taken / self.units))))
        size = out * spec.multiplier
        commission = self.fee * out
        if self.side == 1:
            self.cash += size * price - commission
            self.qty -= size
        else:
            self.cash -= size * price + commission
            self.qty += size
        self.units = 0 if out == held else self.units - taken
        self.exits.append(Fill(i, ts, ref, price, size, commission))
        self.last_exit = (i, order.tag, self.side)
        if self.units == 0:
            self.qty = 0.0
            trade = make_package_trade(self.entries, self.exits, self.side, self.funding_paid)
            self.trades.append(trade)
            self.last_closed_pnl = trade.net_pnl
            self.side, self.entry_index = 0, None
            self.entries, self.exits, self.funding_paid = [], [], 0.0

    def _margin_call(self, i: int) -> bool:
        if not self.qty:
            return False
        notional = abs(self.qty) * self.c[i]
        return float(self.equity[i]) < self.fut.spec.maintenance_margin * notional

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
        if self.fut is not None:
            return self._fill_futures(i, bf)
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
        if self.fut is not None:
            self._futures_bar_start(i)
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
        elif self.fut is not None and self._margin_call(i):
            # below maintenance margin: the broker liquidates at the next open; no new orders
            self.futures_stats["margin_calls"] += 1
            orders = [Order("market", "exit_long" if self.side == 1 else "exit_short", units=self.units)]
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
    if engine.fut is not None:
        diagnostics["futures"] = {"contract": engine.fut.spec.symbol, "multiplier": engine.fut.spec.multiplier,
                                  "leverage": engine.fut.leverage, "rolls_in_window": int(engine.roll[engine.s:].sum()),
                                  **{k: (round(v, 2) if isinstance(v, float) else v)
                                     for k, v in engine.futures_stats.items()}}
    return make_result(series, engine.trades, engine.in_market, initial, model.params, cost, diagnostics,
                       exchange=model.exchange)
