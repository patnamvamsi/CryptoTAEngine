"""MR-20 narrow_range_day (Pruitt Box 3.6), 5m bars, UTC days.

at the first bar of day D (completed days only):
  can_trade = TR(D-1) < mean(TR, 10 days ending D-1);  rng = that mean
  side = long if close(D-1) >= close(D-2) else short
if can_trade, flat and no entry yet today: buy stop 2 units at open(D) + 0.2*rng
long, 2 units: after a bar with high > entry + s, exit 1 unit on a sell stop at day_high - s
long, 1 unit : sell stop at entry (breakeven)
always       : close the rest at the last bar of the day (close order)

ADAPT (signed off 2026-12-12): the book's s = 4.00 Mini-Russell points is s = 0.25*rng.
Built as boxed: no protective stop before the scale-out (the text mentions one, the box
does not); maximum adverse excursion is reported (``max_adverse_excursion``). open(D) is
known only once the first bar of D has opened, so the entry order works from the second
bar of the day. "Days" are UTC calendar days that have bars; a missing day is skipped.
Long only: short days are not traded.
"""
from typing import List

import numpy as np
import pandas as pd

from execution_sim.session import daily_session_end
from indicators import core
from market.daily import day_labels, to_daily
from strategies.signals.base import Order, ParamSpec, SignalModel, defaults_of
from strategies.signals.order_rules import NO_ORDERS, buy_stop, orders, sell_stop

PARAMS = (
    ParamSpec("tr_days", 10, (10,), "days"),
    ParamSpec("entry_frac", 0.2, (0.2,), "range", float),
    ParamSpec("s_frac", 0.25, (0.25,), "range", float),
)
WARMUP_DAYS = 12
UNITS = 2


class NarrowRangeDay(SignalModel):
    id = "narrow_range_day"
    defaults = defaults_of(PARAMS)
    uses_orders = True
    max_units = UNITS

    def warmup_days(self):
        return WARMUP_DAYS

    def prepare(self, bars):
        p = self.params
        daily = to_daily(bars, self.exchange)
        tr = core.true_range(daily["high"], daily["low"], daily["close"])
        tr[0] = np.nan                                     # needs the previous close
        mean = core.sma(np.nan_to_num(tr, nan=np.inf), p["tr_days"])
        mean[~np.isfinite(mean)] = np.nan
        close = daily["close"].to_numpy(dtype="float64")
        up = np.full(len(close), False)
        up[1:] = close[1:] >= close[:-1]
        # per day D, the values of day D-1 (the previous day with bars)
        prev = pd.DataFrame({"can": tr < mean, "rng": mean, "up": up}, index=daily.index).shift(1)
        day = day_labels(bars.index, self.exchange)
        row = prev.reindex(day)
        high = bars["high"].to_numpy(dtype="float64")
        day_high = pd.Series(high, index=bars.index).groupby(day).cummax().to_numpy()
        first = np.r_[True, day[1:] != day[:-1]]
        day_open = pd.Series(bars["open"].to_numpy(dtype="float64"), index=bars.index).groupby(day).transform("first")
        return {"can": row["can"].fillna(False).to_numpy(dtype=bool) & row["up"].fillna(False).to_numpy(dtype=bool),
                "rng": row["rng"].to_numpy(dtype="float64"),
                "day_open": day_open.to_numpy(), "day_high": day_high, "high": high,
                "day": np.asarray(day.asi8), "first": first, "end": daily_session_end(bars.index, self.exchange)}

    def decide(self, i, ind, pos, state):
        p = self.params
        last_next = i + 1 < len(ind["end"]) and ind["end"][i + 1]   # bar i+1 closes the day
        if ind["end"][i]:
            return NO_ORDERS                 # the next bar is another day
        rng = ind["rng"][i]
        if not pos.side:
            traded_today = pos.last_exit_index is not None and ind["day"][pos.last_exit_index] == ind["day"][i]
            if traded_today or not ind["can"][i] or np.isnan(rng):
                return NO_ORDERS
            return orders(buy_stop(ind["day_open"][i] + p["entry_frac"] * rng, "entry:narrow", units=UNITS))
        s = p["s_frac"] * rng
        out: List[Order] = []
        if pos.units >= UNITS:
            if np.max(ind["high"][pos.entry_index:i + 1]) > pos.entry_price + s:
                out.append(sell_stop(pos, ind["day_high"][i] - s, "exit:scale", units=1))
        else:
            out.append(sell_stop(pos, pos.entry_price, "exit:breakeven"))
        if last_next:
            out.append(Order("close", "exit_long", units=pos.units, tag="exit:day_close"))
        return orders(*out)


def max_adverse_excursion(trades, bars: pd.DataFrame) -> List[float]:
    """Per trade, the largest fall below the entry fill while held, as a fraction (long)."""
    low = bars["low"]
    out = []
    for t in trades:
        held = low[(low.index >= t.entry_ts) & (low.index <= t.exit_ts)]
        out.append(max(0.0, 1.0 - float(held.min()) / t.entry_fill) if len(held) else 0.0)
    return out
