"""File 16 §4 calendar rules (owner named 2026-12-29): SE-01, SE-02, SE-04, SE-05. Long-only.

SE-01 seasonal_index (Ruggiero 2), daily bars:
  key = (month, day) of the bar's day (29 Feb counts as 28 Feb); r = close[+N]/close - 1.
  For a bar in year Y, from rows of earlier years whose N-day return was complete before Y's
  first bar:  v(key) = mean(r) * fraction(r > 0);  index = v / max|v| over all keys (ADAPT:
  scaled to [-1, 1]).  A key needs samples from >= min_years earlier years, else no index.
  flat: enter (target) when index < -entry_level and close < sma(ma_days)
  long: exit after hold_days bars held (enter at the next open, exit at the open hold_days later)
  The bond variant (8-year window, hold 6, momentum filter) is not built.

SE-02 day_of_week (Ruggiero 2): long over the sessions of Monday and Wednesday, flat otherwise:
  bought on the close before each such session, sold on its close (market-on-close orders,
  file 13 C1). Only this day-set: every other set would be another trial. Kestner, a different
  period, found Monday weak.

SE-04 day_of_month (Kestner 10): in the market over sessions dated on calendar days 1-5 and
  27-31, by the same close-to-close orders. The {12-18} variant is not built.

SE-05 last_bar_of_month (Pruitt Box 3.5), 1-hour bars:
  on the first trading day of a month, at the bar before the session's last bar:
    chg = (C[-1] - C[-2]) / C[-2] * 100   (daily closes of the two previous trading days)
    if chg < -move_pct and price < today's open: buy at the session close (close order)
  exit at the open of the 5th trading day after the entry day (market order on the last bar of
  the 4th), or on a sell stop at entry - stop_atr * ATR(atr_days) of the days before entry.
  ADAPT: the book's $2,000 stop is 3 x ATR20. "close < open" is read one bar before the close
  (the order must be placed before the session ends). The mirrored short is not traded.

Calendar dates come from the venue calendar (data.us_market for US venues, NSE holidays for
zerodha, every day for crypto), so an order for the next session never reads a later bar.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from indicators import core
from market.daily import day_labels, to_daily
from execution_sim.session import daily_session_end
from strategies.signals.base import Decision, Order, ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, orders, sell_stop

US_VENUES = ("us_equity", "us_futures", "us_options")


def next_session(d: date, exchange: str) -> date:
    """The venue's next trading day after ``d``."""
    d = d + timedelta(days=1)
    if exchange in US_VENUES:
        from data import us_market
        while not us_market.is_trading_day(d):
            d += timedelta(days=1)
    elif exchange == "zerodha":
        from data.nse_holidays import is_nse_holiday
        while d.weekday() >= 5 or is_nse_holiday(d):
            d += timedelta(days=1)
    return d


def _bar_dates(bars: pd.DataFrame, exchange: str) -> list:
    return [ts.date() for ts in day_labels(bars.index, exchange)]


# ------------------------------------------------------------------ SE-01

SEASONAL_PARAMS = (
    ParamSpec("forward_days", 5, (5,), "days"),
    ParamSpec("hold_days", 5, (5,), "days"),
    ParamSpec("ma_days", 10, (10,), "days"),
    ParamSpec("entry_level", 0.2, (0.2,), "index", float),
    ParamSpec("min_years", 4, (4,), "years"),
)
SEASONAL_WARMUP_DAYS = 4 * 366 + 10


def season_key(d: date) -> int:
    day = 28 if (d.month == 2 and d.day == 29) else d.day
    return d.month * 100 + day


def seasonal_index(dates, close: np.ndarray, forward: int, min_years: int) -> np.ndarray:
    """Per bar, the scaled index of its (month, day) from earlier years only (see docstring)."""
    close = np.asarray(close, dtype="float64")
    n = len(close)
    out = np.full(n, np.nan)
    if n == 0:
        return out
    keys = np.array([season_key(d) for d in dates])
    years = np.array([d.year for d in dates])
    fwd = np.full(n, np.nan)
    if n > forward:
        fwd[:-forward] = close[forward:] / close[:-forward] - 1.0
    for y in np.unique(years):
        first = int(np.argmax(years == y))
        known = np.arange(n) + forward < first          # return complete before year y starts
        if not known.any():
            continue
        f = pd.DataFrame({"key": keys[known], "year": years[known], "r": fwd[known]}).dropna()
        if f.empty:
            continue
        g = f.groupby("key")
        v = g["r"].mean() * g["r"].apply(lambda r: float((r > 0).mean()))
        v = v[g["year"].nunique() >= min_years]
        scale = float(v.abs().max()) if len(v) else 0.0
        if not scale > 0:
            continue
        idx = v / scale
        rows = np.where(years == y)[0]
        out[rows] = pd.Series(keys[rows]).map(idx).to_numpy(dtype="float64")
    return out


class SeasonalIndex(SignalModel):
    id = "seasonal_index"
    defaults = defaults_of(SEASONAL_PARAMS)

    def warmup_days(self):
        return SEASONAL_WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        close = bars["close"].to_numpy(dtype="float64")
        return {"close": close, "ma": core.sma(close, self.n(p["ma_days"])),
                "index": seasonal_index(_bar_dates(bars, self.exchange), close, self.n(p["forward_days"]),
                                        p["min_years"])}

    def decide(self, i, ind, pos, state):
        p = self.params
        if pos.side:
            # entry filled at the open of bar entry_index; out at the open hold_days bars later
            if i + 1 - pos.entry_index >= self.n(p["hold_days"]):
                return Decision(0, "exit:hold")
            return Decision(1)
        idx, ma = ind["index"][i], ind["ma"][i]
        if np.isnan(idx) or np.isnan(ma):
            return Decision(0)
        if idx < -p["entry_level"] and ind["close"][i] < ma:
            return Decision(1, "entry:seasonal_low")
        return Decision(0)


# ------------------------------------------------------------------ SE-02 / SE-04

class _CalendarHold(SignalModel):
    """Long over the sessions whose date ``holds``: bought on the close of the session before,
    sold on the close of the last held session. Daily bars only."""
    defaults = {}
    uses_orders = True

    def holds(self, d: date) -> bool:
        raise NotImplementedError

    def warmup_days(self):
        return 0

    def prepare(self, bars):
        dates = _bar_dates(bars, self.exchange)
        after_next = []
        for d in dates:
            nxt = next_session(d, self.exchange)
            after_next.append(self.holds(next_session(nxt, self.exchange)))
        return {"hold_after_next": np.array(after_next, dtype=bool)}

    def decide(self, i, ind, pos, state):
        # an order placed now fills at the close of the next session (bar i+1); the position it
        # leaves is held over the session after that
        want = bool(ind["hold_after_next"][i])
        if not pos.side and want:
            return orders(Order("close", "enter_long", tag="entry:calendar_close"))
        if pos.side and not want:
            return orders(Order("close", "exit_long", units=pos.units, tag="exit:calendar_close"))
        return NO_ORDERS


DOW_PARAMS = ()
DOW_DAYS = (0, 2)                    # Monday, Wednesday


class DayOfWeek(_CalendarHold):
    id = "day_of_week"

    def holds(self, d):
        return d.weekday() in DOW_DAYS


DOM_PARAMS = ()
DOM_DAYS = frozenset(range(1, 6)) | frozenset(range(27, 32))


class DayOfMonth(_CalendarHold):
    id = "day_of_month"

    def holds(self, d):
        return d.day in DOM_DAYS


# ------------------------------------------------------------------ SE-05

LBM_PARAMS = (
    ParamSpec("move_pct", 0.2, (0.2,), "pct", float),
    ParamSpec("exit_day", 5, (5,), "days"),
    ParamSpec("stop_atr", 3.0, (3.0,), "atr", float),
    ParamSpec("atr_days", 20, (20,), "days"),
)
LBM_WARMUP_DAYS = 22


class LastBarOfMonth(SignalModel):
    id = "last_bar_of_month"
    defaults = defaults_of(LBM_PARAMS)
    uses_orders = True

    def warmup_days(self):
        return LBM_WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        day = day_labels(bars.index, self.exchange)
        daily = to_daily(bars, self.exchange)
        dc = daily["close"].to_numpy(dtype="float64")
        chg = np.full(len(dc), np.nan)
        chg[2:] = (dc[1:-1] - dc[:-2]) / dc[:-2] * 100.0                  # day D: C[D-1] vs C[D-2]
        months = np.array([ts.year * 12 + ts.month for ts in daily.index])
        first = np.r_[False, months[1:] != months[:-1]]                    # first day seen of a month
        atr = core.atr(daily["high"].to_numpy(), daily["low"].to_numpy(), dc, int(p["atr_days"]))
        prev_atr = np.r_[np.nan, atr[:-1]]                                 # completed days only
        per_day = pd.DataFrame({"chg": chg, "first": first, "atr": prev_atr,
                                "no": np.arange(len(dc))}, index=daily.index)
        row = per_day.reindex(day)
        day_open = pd.Series(bars["open"].to_numpy(dtype="float64"), index=bars.index).groupby(day).transform("first")
        return {"close": bars["close"].to_numpy(dtype="float64"), "day_open": day_open.to_numpy(),
                "chg": row["chg"].to_numpy(dtype="float64"), "first": row["first"].fillna(False).to_numpy(dtype=bool),
                "atr": row["atr"].to_numpy(dtype="float64"), "day_no": row["no"].to_numpy(dtype="int64"),
                "end": daily_session_end(bars.index, self.exchange)}

    def decide(self, i, ind, pos, state):
        p = self.params
        last_next = i + 1 < len(ind["end"]) and ind["end"][i + 1]   # bar i+1 closes the session
        if not pos.side:
            if not (last_next and ind["first"][i]) or np.isnan(ind["chg"][i]) or np.isnan(ind["atr"][i]):
                return NO_ORDERS
            if pos.last_exit_index is not None and ind["day_no"][pos.last_exit_index] == ind["day_no"][i]:
                return NO_ORDERS
            if ind["chg"][i] < -p["move_pct"] and ind["close"][i] < ind["day_open"][i]:
                state["atr_at_entry"] = float(ind["atr"][i])
                state["entry_day"] = int(ind["day_no"][i])
                return orders(Order("close", "enter_long", tag="entry:month_turn"))
            return NO_ORDERS
        out = [sell_stop(pos, pos.entry_price - p["stop_atr"] * state["atr_at_entry"], "exit:stop")]
        if ind["end"][i] and ind["day_no"][i] - state["entry_day"] >= p["exit_day"] - 1:
            out = [Order("market", "exit_long", units=pos.units, tag="exit:day5_open")]
        return orders(*out)
