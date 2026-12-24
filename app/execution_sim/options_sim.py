"""Options account for us_options runs (rules in data/us_options.py).

The signal strategy runs on the underlying first (as on us_equity); its positions are the
intervals in which one options structure is held. This module turns those intervals into
structures, fills them against real prints, marks them at every underlying bar close and
returns a RunResult like every other engine, so walk-forward, gates and reports need nothing
options-specific.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from data import us_market, us_options as uo
from execution_sim.costs import CostProfile, PreflightError, resolve_cost_profile
from execution_sim.records import RunResult, Trade, make_result
from execution_sim.window import start_index

UNDERLYING_CAPITAL = 1e12      # the underlying run only supplies timing; it must never skip a trade


@dataclass
class Leg:
    right: str
    strike: float
    sign: int                  # +1 long, -1 short
    prints: uo.Prints
    entry_ref: float = 0.0
    entry_fill: float = 0.0


@dataclass
class Structure:
    kind: str
    expiry: date
    legs: List[Leg]
    n: int
    entry_i: int
    interval: int
    side: int
    max_loss: float            # per contract, $ (premium or width - credit, plus round-trip fees)
    width: float               # strike distance, points (0 for one leg)
    cutoff: datetime
    commission: float = 0.0
    slippage: float = 0.0
    entry_net_ref: float = 0.0
    entry_net_fill: float = 0.0
    last_marks: Dict[int, float] = field(default_factory=dict)

    @property
    def credit(self) -> bool:
        return self.kind in uo.CREDIT


def _bar_times(bars: pd.DataFrame, timeframe: str) -> Tuple[np.ndarray, np.ndarray]:
    """Real (open, close) of every bar, naive UTC; daily bars span the regular session."""
    opens, closes = [], []
    minutes = us_market.FRAME_MINUTES.get(timeframe)
    for ts in bars.index:
        o, c = us_market.session_bounds_utc(ts.date())
        if minutes is None:
            opens.append(o)
            closes.append(c)
        else:
            start = ts.to_pydatetime()
            opens.append(start)
            closes.append(min(start + timedelta(minutes=minutes), c))
    return np.array(opens, dtype="datetime64[ns]"), np.array(closes, dtype="datetime64[ns]")


def _intervals(trades, bars: pd.DataFrame, opens_ref: np.ndarray) -> List[Tuple[int, int, int]]:
    """(entry_i, exit_i, side) of each underlying position, acted on at those bars' opens. An
    intrabar fill (stop or limit) is not known before its bar closes, so the options side acts
    at the next bar's open instead; a position opened and closed inside one bar is skipped."""
    pos = {ts: i for i, ts in enumerate(bars.index)}
    n, out = len(bars), []
    for t in trades:
        i, j = pos.get(pd.Timestamp(t.entry_ts)), pos.get(pd.Timestamp(t.exit_ts))
        if i is None or j is None:
            continue
        if not math.isclose(float(t.entry_ref), float(opens_ref[i]), rel_tol=1e-9, abs_tol=1e-9):
            i += 1
        if not math.isclose(float(t.exit_ref), float(opens_ref[j]), rel_tol=1e-9, abs_tol=1e-9):
            j += 1
        j = min(j, n - 1)
        if j > i:
            out.append((i, j, int(t.side)))
    return out


class OptionsEngine:
    def __init__(self, model, bars: pd.DataFrame, trade_start, initial: float, cost: CostProfile):
        terms = bars.attrs.get("options")
        if terms is None or terms.chain is None:
            raise PreflightError("us_options bars carry no options terms (bars.attrs['options']); "
                                 "load them through the market-data provider")
        if not cost.per_contract:
            raise PreflightError(f"us_options needs a per-contract cost profile, got {cost.key}")
        self.model, self.bars, self.terms = model, bars, terms
        self.plan = terms.plan or uo.OptionsPlan()
        self.chain = terms.chain
        self.scale = float(cost.contract_cost_scale)
        self.fee = (uo.COMMISSION + uo.FEES) * self.scale
        self.n = len(bars)
        self.s = start_index(bars, trade_start)
        self.opens, self.closes = _bar_times(bars, model.timeframe)
        raw = terms.raw_close.reindex(bars.index)
        if raw.isna().any():
            raise PreflightError("us_options: raw underlying closes do not cover the bars")
        self.raw = raw.to_numpy(dtype="float64")
        self.dates = [ts.date() for ts in bars.index]
        self.rate = uo.rate_by_bar(terms.rates, bars.index)
        self.dividends = {d: a for d, a in terms.dividends}
        self.cash = float(initial)
        self.initial = float(initial)
        self.equity = np.empty(self.n)
        self.trades: List[Trade] = []
        self.in_market = 0
        self.stats = {"structures": 0, "rolls": 0, "dropped_no_contract": 0, "dropped_no_print": 0,
                      "dropped_below_one_contract": 0, "dropped_bad_price": 0, "late_exits": 0,
                      "expiry_closes": 0, "settled_at_intrinsic": 0, "assignments": 0,
                      "stale_marks": 0, "retries": 0,
                      "interest": 0.0, "commission": 0.0, "half_spread": 0.0}

    # ---------------------------------------------------------------- selection
    def _signal_spot(self, i: int) -> float:
        """Raw underlying close of the bar the decision was made on (strikes are raw)."""
        return float(self.raw[max(i - 1, 0)])

    def _previous_session(self, day: date) -> date:
        d = day - timedelta(days=1)
        while not us_market.is_trading_day(d):
            d -= timedelta(days=1)
        return d

    def _select(self, entry_day: date, spot: float, side: int):
        """(kind, expiry, [(right, strike, sign)]) or None."""
        plan = self.plan
        kind = plan.structure_for(side)
        liquid = self.chain.liquid(self._previous_session(entry_day))
        if liquid.empty:
            return None
        right = "C" if kind in ("call_debit_spread", "long_call", "call_credit_spread") else "P"
        f = liquid[liquid["right"] == right]
        dte = np.array([(e - entry_day).days for e in f["expiry"]])
        f = f[(dte >= max(plan.dte_min, uo.MIN_DTE)) & (dte <= plan.dte_max)]
        if f.empty:
            return None
        mid = (plan.dte_min + plan.dte_max) / 2.0
        otm, width = plan.otm_pct / 100.0, plan.width_pct / 100.0
        up = right == "C"                         # further out of the money = higher strike for calls
        target1 = spot * (1 + otm) if up else spot * (1 - otm)
        tol = uo.STRIKE_TOLERANCE * spot
        debit = kind.endswith("debit_spread")
        # expiries nearest the middle of the window first (later on a tie); the first one whose
        # liquid strikes give every leg within tolerance of its target is used
        for expiry in sorted(set(f["expiry"]), key=lambda e: (abs((e - entry_day).days - mid), -e.toordinal())):
            strikes = np.sort(f[f["expiry"] == expiry]["strike"].unique())
            k1 = float(strikes[int(np.argmin(np.abs(strikes - target1)))])
            if abs(k1 - target1) > tol:
                continue
            if plan.legs == 1:
                return kind, expiry, [(right, k1, +1)]
            target2 = k1 + spot * width if up else k1 - spot * width
            beyond = strikes[strikes > k1] if up else strikes[strikes < k1]
            if not len(beyond):
                continue
            k2 = float(beyond[int(np.argmin(np.abs(beyond - target2)))])
            if abs(k2 - target2) > max(tol, 0.5 * spot * width):
                continue
            # debit: buy the nearer strike, sell the further; credit: sell the nearer, buy the further
            return kind, expiry, [(right, k1, +1 if debit else -1), (right, k2, -1 if debit else +1)]
        return None

    # ---------------------------------------------------------------- fills
    def _fill(self, price: float, sign: int, buying: bool) -> Tuple[float, float]:
        hs = uo.half_spread(price, self.scale)
        fill = price + hs if buying else max(price - hs, 0.01)
        return fill, abs(fill - price)

    def _open(self, i: int, interval: int, side: int, roll: bool) -> None:
        t = pd.Timestamp(self.opens[i]).to_pydatetime()
        pick = self._select(self.dates[i], self._signal_spot(i), side)
        if pick is None:
            self.stats["dropped_no_contract"] += 1
            return
        kind, expiry, specs = pick
        since = self.dates[i] - timedelta(days=7)        # one load serves entries of the same week
        books = self.chain.prints(expiry, specs[0][0], [k for _, k, _ in specs], since)
        legs = []
        for right, strike, sign in specs:
            prints = books[float(strike)]
            hit = prints.first(t, t + uo.FILL_WINDOW)
            if hit is None:
                self.stats["dropped_no_print"] += 1
                return
            fill, _ = self._fill(hit[1], sign, buying=sign > 0)
            legs.append(Leg(right, strike, sign, prints, hit[1], fill))
        net_ref = sum(l.sign * l.entry_ref for l in legs)
        net_fill = sum(l.sign * l.entry_fill for l in legs)
        width = abs(legs[0].strike - legs[1].strike) if len(legs) > 1 else 0.0
        fees_rt = 2 * self.fee * len(legs)
        if kind in uo.CREDIT:
            credit = -net_fill
            if credit <= 0 or credit >= width:
                self.stats["dropped_bad_price"] += 1
                return
            max_loss = (width - credit) * uo.MULTIPLIER + fees_rt
        else:
            if net_fill <= 0:
                self.stats["dropped_bad_price"] += 1
                return
            max_loss = net_fill * uo.MULTIPLIER + fees_rt
        equity = self.cash      # flat: equity is cash
        budget = min(equity * self.plan.risk_pct / 100.0, self.cash)
        n = int(math.floor(budget / max_loss)) if max_loss > 0 else 0
        if n < 1:
            self.stats["dropped_below_one_contract"] += 1
            return
        commission = self.fee * len(legs) * n
        slippage = sum(abs(l.entry_fill - l.entry_ref) for l in legs) * uo.MULTIPLIER * n
        self.cash -= net_fill * uo.MULTIPLIER * n + commission
        self.stats["commission"] += commission
        self.stats["half_spread"] += slippage
        self.stats["structures"] += 1
        if roll:
            self.stats["rolls"] += 1
        self.pos = Structure(kind, expiry, legs, n, i, interval, side, max_loss, width, uo.cutoff_utc(expiry),
                             commission=commission, slippage=slippage, entry_net_ref=net_ref, entry_net_fill=net_fill)

    def _expiry_spot(self, expiry: date) -> Optional[float]:
        days = [k for k, d in enumerate(self.dates) if d == expiry]
        return float(self.raw[days[-1]]) if days else None

    def _close(self, i: int, t: datetime, reason: str, settle_spot: Optional[float] = None) -> None:
        """Close the structure: at intrinsic when ``settle_spot`` is given, else each leg at its
        first print from ``t`` (before the expiry cutoff) less the half-spread; a leg with no
        print by then settles at intrinsic from the expiry-day close."""
        p = self.pos
        exit_ref = exit_fill = 0.0
        commission = slippage = 0.0
        settled = settle_spot is not None
        for leg in p.legs:
            if settle_spot is not None:
                value = uo.intrinsic(leg.right, leg.strike, settle_spot)
                exit_ref += leg.sign * value
                exit_fill += leg.sign * value
                continue
            hit = leg.prints.first(t, p.cutoff) if t < p.cutoff else None
            if hit is None and reason == "expiry":
                hit = leg.prints.first(t, pd.Timestamp(us_market.session_bounds_utc(p.expiry)[1]).to_pydatetime())
            if hit is None:
                spot = self._expiry_spot(p.expiry)
                if spot is None:                  # expiry after the data: last mark
                    value = p.last_marks.get(id(leg), leg.entry_ref)
                    fill, slip = self._fill(value, -leg.sign, buying=leg.sign < 0)
                    exit_ref += leg.sign * value
                    exit_fill += leg.sign * fill
                    slippage += slip
                    commission += self.fee
                else:
                    value = uo.intrinsic(leg.right, leg.strike, spot)
                    exit_ref += leg.sign * value
                    exit_fill += leg.sign * value
                    settled = True
                continue
            if reason == "signal" and hit[0] - t > uo.FILL_WINDOW:
                self.stats["late_exits"] += 1
            fill, slip = self._fill(hit[1], -leg.sign, buying=leg.sign < 0)
            exit_ref += leg.sign * hit[1]
            exit_fill += leg.sign * fill
            slippage += slip
            commission += self.fee
        if settled:
            self.stats["settled_at_intrinsic"] += 1
        commission *= p.n
        slippage *= uo.MULTIPLIER * p.n
        self.cash += exit_fill * uo.MULTIPLIER * p.n - commission
        self.stats["commission"] += commission
        self.stats["half_spread"] += slippage
        gross = (exit_ref - p.entry_net_ref) * uo.MULTIPLIER * p.n
        total_slip = p.slippage + slippage
        total_comm = p.commission + commission
        net = gross - total_slip - total_comm
        notional = p.max_loss * p.n
        self.trades.append(Trade(
            entry_ts=self.bars.index[p.entry_i].to_pydatetime(), exit_ts=self.bars.index[i].to_pydatetime(),
            side=p.side, qty=float(p.n), entry_ref=p.entry_net_ref, exit_ref=exit_ref,
            entry_fill=p.entry_net_fill, exit_fill=exit_fill, notional=notional, gross_pnl=gross,
            slippage_cost=total_slip, commission=total_comm, net_pnl=net, ret=net / notional,
            gross_ret=gross / notional, cost_ret=(total_slip + total_comm) / notional,
            bars_held=i - p.entry_i))
        self.pos = None

    # ---------------------------------------------------------------- marks and assignment
    def _value(self, i: int) -> float:
        p = self.pos
        t = pd.Timestamp(self.closes[i]).to_pydatetime()
        spot = float(self.raw[i])
        total = 0.0
        for leg in p.legs:
            last = leg.prints.last(t)
            mark = leg.entry_ref if last is None else last[1]
            if last is not None and t - last[0] > uo.STALE_MARK:
                self.stats["stale_marks"] += 1
            mark = max(mark, uo.intrinsic(leg.right, leg.strike, spot))
            p.last_marks[id(leg)] = mark
            total += leg.sign * mark
        return total * uo.MULTIPLIER * p.n

    def _assigned(self, i: int) -> bool:
        p = self.pos
        t = pd.Timestamp(self.closes[i]).to_pydatetime()
        spot = float(self.raw[i])
        last_of_day = i + 1 >= self.n or self.dates[i + 1] != self.dates[i]
        next_day = self.dates[i] + timedelta(days=1)
        while not us_market.is_trading_day(next_day):
            next_day += timedelta(days=1)
        for leg in p.legs:
            if leg.sign > 0:
                continue
            value = uo.intrinsic(leg.right, leg.strike, spot)
            if value <= 0:
                continue
            last = leg.prints.last(t)
            if last is None or last[0].date() != t.date():      # judged on a print from this session
                continue
            extrinsic = last[1] - value
            if leg.right == "C" and last_of_day and next_day in self.dividends and extrinsic < self.dividends[next_day]:
                return True
            if leg.right == "P" and extrinsic <= uo.ASSIGN_PUT_EXTRINSIC:
                return True
        return False

    # ---------------------------------------------------------------- run
    def run(self, intervals) -> None:
        self.pos: Optional[Structure] = None
        by_entry = {i: k for k, (i, _, _) in enumerate(intervals)}
        current = None            # index into intervals of the open underlying position
        held = tried = False      # a structure was held in this interval / the last attempt failed
        for i in range(self.n):
            if i > self.s and self.cash > 0 and self.rate[i]:
                days = (pd.Timestamp(self.closes[i]) - pd.Timestamp(self.closes[i - 1])).total_seconds() / 86400.0
                interest = self.cash * float(self.rate[i]) * days / 365.0
                self.cash += interest
                self.stats["interest"] += interest
            # the underlying position closes at this bar's open
            if current is not None and intervals[current][1] == i:
                if self.pos is not None:
                    self._close(i, pd.Timestamp(self.opens[i]).to_pydatetime(), "signal")
                current = None
            # ... or opens; while it is open and no structure is held (entry not filled yet, expired,
            # assigned) a structure is tried at every bar's open
            if current is None and i in by_entry and i >= self.s:
                current, held, tried = by_entry[i], False, False
            if current is not None and self.pos is None:
                if tried:
                    self.stats["retries"] += 1
                self._open(i, current, intervals[current][2], roll=held)
                tried = self.pos is None
                held = held or self.pos is not None
            # expiry-day cutoff inside this bar; roll at the next bar while the signal holds
            if self.pos is not None and self.pos.cutoff < pd.Timestamp(self.closes[i]).to_pydatetime():
                self.stats["expiry_closes"] += 1
                self._close(i, max(self.pos.cutoff, pd.Timestamp(self.opens[i]).to_pydatetime()), "expiry")
                tried = False             # the roll's first attempt is not a retry
            if self.pos is not None and self._assigned(i):
                self.stats["assignments"] += 1
                self._close(i, pd.Timestamp(self.closes[i]).to_pydatetime(), "assignment",
                            settle_spot=float(self.raw[i]))
                tried = False             # the roll's first attempt is not a retry
            value = self._value(i) if self.pos is not None else 0.0
            self.equity[i] = self.cash + value
            if i >= self.s and self.pos is not None:
                self.in_market += 1
        if self.pos is not None:           # the underlying is flat by the last open; safety net
            self._close(self.n - 1, pd.Timestamp(self.closes[self.n - 1]).to_pydatetime(), "end")
            self.equity[-1] = self.cash


def simulate_options(model, bars: pd.DataFrame, *, trade_start=None, initial: float = 10_000.0,
                     cost: CostProfile) -> RunResult:
    from execution_sim.simulate import run_model
    terms = bars.attrs.get("options")
    if terms is not None and terms.splits:
        raise PreflightError(f"us_options: {terms.underlying} split inside the window "
                             f"({', '.join(str(d) for d in terms.splits)}); option strikes are not mapped yet")
    underlying_model = copy.copy(model)        # same parameters and bars per day, run as us_equity
    underlying_model.exchange = us_market.US_EQUITY
    plain = bars.copy()
    plain.attrs = {k: v for k, v in bars.attrs.items() if k != "options"}
    under = run_model(underlying_model, plain, trade_start=trade_start, initial=UNDERLYING_CAPITAL,
                      cost=resolve_cost_profile(us_market.US_EQUITY))
    engine = OptionsEngine(model, bars, trade_start, initial, cost)
    engine.run(_intervals(under.trades, bars, bars["open"].to_numpy(dtype="float64")))
    s = engine.s
    series = pd.Series(engine.equity[s:], index=bars.index[s:], name="equity")
    stats = dict(engine.stats)
    stats["chain_queries"] = engine.chain.queries
    diagnostics = {"options": {"underlying": terms.underlying, "plan": engine.plan.as_dict(),
                               "underlying_trades": len(under.trades), **stats}}
    return make_result(series, engine.trades, engine.in_market, initial, model.params, cost, diagnostics,
                       exchange=model.exchange)
