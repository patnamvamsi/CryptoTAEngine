"""Several series at once (file 13 C6) and cross-sections (C7).

Both decide target weights; each change is executed at the next bar's open, leg by leg,
with costs on the traded amount only (so turnover is what costs). A weight that does not
change is not traded again, so holdings drift with prices between decisions.
"""
from __future__ import annotations

import math
from abc import abstractmethod
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from execution_sim.costs import CostProfile, PreflightError
from execution_sim.records import Fill, RunResult, Trade, make_result
from execution_sim.window import start_index
from strategies.signals.base import SignalModel

CASH_BUFFER = 1.0 - 1e-9
MAX_SKIPPED_SHARE = 0.02
GROSS_TOLERANCE = 1e-9


def ledger_symbol(legs: Sequence[str]) -> str:
    """Ledger key of a multi-series strategy: "A|B", sorted (count_trials matches each leg)."""
    return "|".join(sorted({leg.upper() for leg in legs}))


class MultiSignalModel(SignalModel):
    """Decides weights in [-1, 1] per leg; gross exposure sum(|w|) must not exceed 1."""

    legs: tuple = ()
    market_neutral = False
    long_only = False       # weights may be negative; shorts need funding like any short

    @abstractmethod
    def prepare(self, frames: Mapping[str, pd.DataFrame]) -> Mapping: ...

    @abstractmethod
    def decide(self, i: int, ind: Mapping, weights: Mapping[str, float], state: dict) -> Mapping[str, float]:
        """Target weights after the next open; ``weights`` are those currently held."""


class UniverseModel(MultiSignalModel):
    """Weights over a universe. ``ind["members"][i]`` is the set of symbols eligible at bar i."""


def benchmark_returns(model: MultiSignalModel, daily_returns: Mapping[str, pd.Series]) -> pd.Series:
    """First leg unless the model is market neutral, which is judged against zero."""
    first = daily_returns[model.legs[0]]
    return first * 0.0 if model.market_neutral else first


def align(frames: Mapping[str, pd.DataFrame]):
    """Inner-join on timestamp. Returns (frames, skipped bars)."""
    union = frames[next(iter(frames))].index
    common = union
    for frame in frames.values():
        union, common = union.union(frame.index), common.intersection(frame.index)
    skipped = len(union) - len(common)
    if skipped / max(len(union), 1) > MAX_SKIPPED_SHARE:
        raise PreflightError(f"{skipped} of {len(union)} bars are missing in at least one leg "
                             f"(limit {MAX_SKIPPED_SHARE:.0%})")
    return {sym: frame.loc[common] for sym, frame in frames.items()}, skipped


def _members_table(membership: Optional[pd.DataFrame], symbols, index) -> List[frozenset]:
    if membership is None:
        return [frozenset(symbols)] * len(index)
    table = membership.copy()
    table["from"] = pd.to_datetime(table["from"])
    table["to"] = pd.to_datetime(table["to"])
    out = []
    for ts in index:
        live = table[(table["from"] <= ts) & (table["to"].isna() | (ts < table["to"]))]
        out.append(frozenset(s for s in live["symbol"] if s in symbols))
    return out


class _Group:
    """The fills between flat and flat of one trade for statistics."""

    def __init__(self):
        self.fills: List[tuple] = []        # (Fill, opening, cash_flow, side)
        self.funding = 0.0

    def add(self, fill: Fill, opening: bool, cash_flow: float, side: int):
        self.fills.append((fill, opening, cash_flow, side))

    def trade(self) -> Trade:
        opening = [f for f, o, _, _ in self.fills if o]
        closing = [f for f, o, _, _ in self.fills if not o]
        qty = sum(f.qty for f in opening)
        notional = sum(f.qty * f.price for f in opening)
        net = sum(cash for _, _, cash, _ in self.fills) - self.funding
        slippage = sum(f.qty * abs(f.price - f.ref) for f, *_ in self.fills)
        commission = sum(f.commission for f, *_ in self.fills)
        gross = net + slippage + commission + self.funding
        exit_q = sum(f.qty for f in closing)
        return Trade(
            entry_ts=self.fills[0][0].ts, exit_ts=self.fills[-1][0].ts, side=self.fills[0][3], qty=qty,
            entry_ref=sum(f.qty * f.ref for f in opening) / qty, exit_ref=sum(f.qty * f.ref for f in closing) / exit_q,
            entry_fill=notional / qty, exit_fill=sum(f.qty * f.price for f in closing) / exit_q,
            notional=notional, gross_pnl=gross, slippage_cost=slippage, commission=commission,
            net_pnl=net, ret=net / notional, gross_ret=gross / notional,
            cost_ret=(slippage + commission + self.funding) / notional,
            bars_held=self.fills[-1][0].index - self.fills[0][0].index, funding=self.funding)


def _simulate_weights(model: MultiSignalModel, frames: Mapping[str, pd.DataFrame], *, trade_start,
                      initial: float, cost: CostProfile, per_symbol: bool,
                      membership: Optional[pd.DataFrame], universe: bool,
                      funding: Optional[Mapping[str, pd.Series]] = None) -> RunResult:
    frames, skipped = align(frames)
    symbols = list(frames)
    index = frames[symbols[0]].index
    n, s = len(index), start_index(frames[symbols[0]], trade_start)
    opens = {k: f["open"].to_numpy(dtype="float64") for k, f in frames.items()}
    closes = {k: f["close"].to_numpy(dtype="float64") for k, f in frames.items()}
    model.run_start_index = s          # pairs fit on the bars before the first traded bar (file 15)
    model.run_index = index
    ind = dict(model.prepare(frames))
    if universe:
        ind["members"] = _members_table(membership, set(symbols), index)
    state = model.new_state()
    c, slip = cost.commission, cost.slippage
    # funding: cost per day on short legs only (owner 2026-12-20: a long leg is spot and pays
    # none); rate from CostProfile.funding_bps_per_day
    funding_per_bar = (cost.funding_bps_per_day or 0.0) / 1e4 / model.bpd
    funding_paid = 0.0
    flat_bars = 0          # short-leg bars charged at the flat rate (no stored series there)
    rates = _funding_by_bar(funding or {}, symbols, index, model.bpd)

    cash = float(initial)
    qty = {k: 0.0 for k in symbols}
    held = {k: 0.0 for k in symbols}          # weights as last executed
    pending: Optional[Dict[str, float]] = None
    groups: Dict[object, _Group] = {}
    trades: List[Trade] = []
    equity = np.empty(n)
    in_market = 0
    shorted = False

    for i in range(n):
        if pending is not None:
            changed = [k for k in symbols if abs(pending[k] - held[k]) > 1e-12]
            equity_open = cash + sum(qty[k] * opens[k][i] for k in symbols)
            open_before = {k for k in symbols if abs(qty[k]) > 1e-12}
            crossed, fresh = set(), {}     # opening parts of legs that went through zero
            for k in sorted(changed, key=lambda k: abs(pending[k]) - abs(held[k])):   # reduce first
                w = pending[k]
                price_buy, price_sell = opens[k][i] * (1 + slip), opens[k][i] * (1 - slip)
                size = abs(w) * equity_open / ((price_buy if w > 0 else price_sell) * (1 + c)) * CASH_BUFFER
                delta = (size if w > 0 else -size) - qty[k]
                if abs(delta) * opens[k][i] < 1e-9:
                    held[k] = w
                    continue
                buy = delta > 0
                price = price_buy if buy else price_sell
                commission = c * abs(delta) * price
                cash_flow = (-1 if buy else 1) * abs(delta) * price - commission
                cash += cash_flow
                before = qty[k]
                qty[k] += delta
                ts = index[i].to_pydatetime()
                key = k if per_symbol else "package"
                group = groups.setdefault(key, _Group())
                # a fill that crosses zero is a close then an open
                crossing = before * qty[k] < 0
                parts = [(abs(before), False), (abs(qty[k]), True)] if crossing else \
                        [(abs(delta), abs(qty[k]) > abs(before))]
                if crossing:
                    crossed.add(k)
                for part, opening in parts:
                    if part <= 0:
                        continue
                    share = part / abs(delta) if crossing else 1.0
                    args = (Fill(i, ts, opens[k][i], price, part, commission * share), opening,
                            cash_flow * share, 1 if (qty[k] > 0 if opening else before > 0) else -1)
                    if crossing and opening:
                        fresh.setdefault(key, []).append(args)
                    else:
                        group.add(*args)
                held[k] = w
                shorted = shorted or w < 0
            pending = None
            # A reversal (every open leg went through zero or to flat) ends one trade and
            # starts the next; a partial crossing stays inside the current trade.
            for key, items in fresh.items():
                members = [key] if per_symbol else symbols
                reversal = all(m in crossed or abs(qty[m]) < 1e-12 for m in members if m in open_before)
                if reversal:
                    trades.append(groups.pop(key).trade())
                    groups[key] = _Group()
                for args in items:
                    groups[key].add(*args)
            for key in list(groups):
                members = [key] if per_symbol else symbols
                if all(abs(qty[m]) < 1e-12 for m in members):
                    trades.append(groups.pop(key).trade())
        # funding on short legs: the stored 8-hourly rates where they cover the bar (a short
        # receives a positive rate), else the profile's flat cost per day
        leg_cost = {}
        for k in symbols:
            if qty[k] >= 0:
                continue
            notional = -qty[k] * closes[k][i]
            series = rates.get(k)
            if series is not None and series[1][i]:
                leg_cost[k] = -notional * series[0][i]
            elif funding_per_bar:
                leg_cost[k] = notional * funding_per_bar
                flat_bars += 1
        if leg_cost:
            charge = sum(leg_cost.values())
            cash -= charge
            funding_paid += charge
            for key, group in groups.items():
                group.funding += charge if not per_symbol else leg_cost.get(key, 0.0)
        equity[i] = cash + sum(qty[k] * closes[k][i] for k in symbols)
        if i >= s and any(abs(qty[k]) > 1e-12 for k in symbols):
            in_market += 1
        target = _checked_weights(model, symbols, model.decide(i, ind, dict(held), state), ind, i, universe)
        if i + 1 < s or i >= n - 2:
            target = {k: 0.0 for k in symbols}
        if any(abs(target[k] - held[k]) > 1e-12 for k in symbols):
            pending = target

    if shorted and cost.funding_bps_per_day is None:
        raise PreflightError(f"{model.id} went short: cost profile {cost.key} needs funding_bps_per_day")
    series = pd.Series(equity[s:], index=index[s:], name="equity")
    diagnostics = {"engine": "multi", "skipped_bars": skipped, "legs": symbols, "funding_paid": funding_paid,
                   "funding_source": {k: ("stored" if k in rates else "flat") for k in symbols},
                   "funding_flat_bars": flat_bars}
    report = getattr(model, "run_report", None)
    if report:
        diagnostics["model"] = report
    if universe and membership is None:
        diagnostics["biases"] = [{"name": "survivorship", "status": "FAIL",
                                  "detail": "no point-in-time membership table was supplied"}]
    return make_result(series, trades, in_market, initial, model.params, cost, diagnostics,
                       exchange=model.exchange)


def _funding_by_bar(funding: Mapping[str, pd.Series], symbols, index: pd.DatetimeIndex, bpd: float):
    """{leg: (sum of funding rates falling inside each bar, bar covered by the series)}.
    An event at time t belongs to the bar with start <= t < start + bar length; a bar is
    covered from one funding period before the first stored event onwards."""
    def ns(idx):
        idx = pd.DatetimeIndex(idx)
        return (idx.tz_convert(None) if idx.tz is not None else idx).asi8
    starts = ns(index)
    span = int(pd.Timedelta(days=1).value / bpd)
    period = pd.Timedelta(hours=8).value
    out = {}
    for k in symbols:
        series = funding.get(k)
        if series is None or len(series) == 0 or len(starts) == 0:
            continue
        events = ns(series.index)
        values = series.to_numpy(dtype="float64")
        keep = (events >= starts[0]) & (events < starts[-1] + span)
        where = np.searchsorted(starts, events[keep], side="right") - 1
        summed = np.zeros(len(starts))
        np.add.at(summed, where, values[keep])
        covered = starts >= events[0] - period
        out[k] = (summed, covered)
    return out


def _checked_weights(model, symbols, raw, ind, i, universe) -> Dict[str, float]:
    unknown = set(raw) - set(symbols)
    if unknown:
        raise ValueError(f"{model.id}: weights for unknown symbols {sorted(unknown)}")
    out = {k: float(raw.get(k, 0.0)) for k in symbols}
    if any(not math.isfinite(w) or abs(w) > 1 + GROSS_TOLERANCE for w in out.values()):
        raise ValueError(f"{model.id}: weights must be finite and within [-1, 1] at bar {i}")
    if sum(abs(w) for w in out.values()) > 1 + GROSS_TOLERANCE:
        raise ValueError(f"{model.id}: gross exposure above 1.0 at bar {i}")
    if universe:
        ineligible = [k for k, w in out.items() if w and k not in ind["members"][i]]
        if ineligible:
            raise ValueError(f"{model.id}: weights for symbols outside the universe at bar {i}: {ineligible}")
    return out


def simulate_multi(model: MultiSignalModel, frames: Mapping[str, pd.DataFrame], *, trade_start=None,
                   initial: float = 10_000.0, cost: CostProfile,
                   funding: Optional[Mapping[str, pd.Series]] = None) -> RunResult:
    """Package trades: flat to flat across every leg. ``funding``: stored 8-hourly perpetual
    funding rates per leg (D-05); short legs fall back to the profile's flat rate without it."""
    missing = set(model.legs) - set(frames)
    if missing:
        raise ValueError(f"{model.id}: no data for legs {sorted(missing)}")
    return _simulate_weights(model, {k: frames[k] for k in model.legs}, trade_start=trade_start,
                             initial=initial, cost=cost, per_symbol=False, membership=None, universe=False,
                             funding=funding)


def simulate_universe(model: UniverseModel, frames: Mapping[str, pd.DataFrame], *,
                      membership: Optional[pd.DataFrame] = None, trade_start=None,
                      initial: float = 10_000.0, cost: CostProfile) -> RunResult:
    """A trade for statistics is one symbol's holding period."""
    return _simulate_weights(model, dict(frames), trade_start=trade_start, initial=initial, cost=cost,
                             per_symbol=True, membership=membership, universe=True)
