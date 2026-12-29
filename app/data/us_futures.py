"""US index futures venue (``us_futures``): contracts, CME trade dates, roll back-adjustment.

Source: CryptoMarketData's ``us_futures_ohlcv`` (h0d4r1 seed): one 1-minute series per root
(ES, NQ) with no contract code and **no roll adjustment**. The series switches to the next
quarterly contract a few days before expiry, so a long held across a roll would book the
calendar spread (about 1% a quarter at 2023-2025 rates) as profit. Owner decisions 2026-12-23
(docs/research/2026-12-23-futures-options-backtest-rules.md, decisions 1-3): back-adjust the
stored series through an ETF proxy (F1-A), micros as the default contracts, T-bill interest on
the account.

Rolls (measured on market_data 2016-2026, see PROGRESS 2026-12-23):
- Until mid 2022 the series rolled at 00:00 UTC on the Friday eight days before expiry
  (20:00 ET Thursday); from 2022-09 at the Sunday 18:00 ET open of expiry week.
- Each roll is found from the data, not from a calendar rule: for every quarterly expiry the
  trading day in [expiry - 8, expiry - 3] with the largest change in the future/ETF ratio
  (ETF close-to-close, ex-dividends removed) is the roll day. The roll minute is 00:00 UTC of
  that date when the future jumps there by at least half the day's ratio change, else the
  session open before it (the two instants the vendor used).
- The gap is the change in the future/ETF ratio between the 30 regular-hours minutes before
  and after the roll minute, times the ETF price: what the new contract cost over the old one.
- Bars are ratio (proportionally) adjusted: every minute before a roll is multiplied by
  new/old contract price at that roll, anchored at the request's end, so every percentage
  return is exact. (The research doc proposed difference adjustment; measured 2026-12-23 it
  raised ES 2016 prices by ~40% - 2023-26 gaps are 50-70 points each - and understated early
  returns by ~2.5%/yr against SPY. Contract counts far back are sized on adjusted prices,
  ES 2016 x1.146, which only moves whole-contract rounding.)

Trade dates follow CME: the session opening 18:00 ET belongs to the next day; minutes on a day
NYSE is closed join the next trading day (CME's holiday sessions do the same). Daily bars are
labelled 00:00 UTC of the trade date, as every other venue's daily bars are. Intraday bars
(1m-4h, buckets anchored at 18:00 ET) are labelled with their real UTC open; daily figures
built from them group by trade date (market/daily.py day_labels). In the November DST change
the two real 01:00 ET hours fall in one local bucket and make one bar, labelled at the first.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from data import us_market

US_FUTURES = "us_futures"
FUTURES_TABLE = "us_futures_ohlcv"
RATES_TABLE = "us_rates"
RATE_SYMBOL = "US3M"            # 3-month T-bill, percent (h0d4r1 fed_rate)
NY = us_market.NY
SESSION_OPEN = time(18, 0)      # Globex opens 18:00 ET for the next trade date
SESSION_SHIFT = timedelta(hours=6)
FRAME_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": None}
SESSION_MINUTES = 1380          # 18:00 to 17:00 ET
BARS_PER_SESSION = {tf: (1 if m is None else math.ceil(SESSION_MINUTES / m)) for tf, m in FRAME_MINUTES.items()}
RTH_MINUTES = (time(9, 30), time(16, 0))
ROLL_WINDOW = 30                # matched regular-hours minutes each side of a roll
OPEN_WINDOW_CONFIDENCE = 3.0   # a roll whose window the data has not passed yet needs a clear jump
ROLL_METHOD = "proxy-ratio-v2"  # stored with each detected roll; bump when detection changes
# v2 (2026-12-29): Yahoo's continuous series (from 2026-10-21) switches contracts mid-session
# (NQ=F 2026-12-14 ~11:00 ET, +1.03%), not at either h0d4r1 instant. When the gap measured at the
# vendor instant explains less than half the roll day's ratio change, the roll minute is the
# regular-hours minute with the largest one-minute ratio change on the roll day. Every roll the
# v1 rule placed passes the test unchanged (checked on 2016-2026 ES and NQ).
INTRADAY_ROLL_SHARE = 0.5


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    data_root: str              # series in us_futures_ohlcv (micros trade the minis' prices)
    multiplier: float           # dollars per index point
    tick: float
    commission: float           # all-in dollars per contract per side (broker + exchange + NFA)
    proxy: str                  # ETF used to measure roll gaps
    initial_margin: float = 0.08      # of notional (CME publishes dollars; ~7-8% of notional 2023-26)
    maintenance_margin: float = 0.07

    @property
    def tick_value(self) -> float:
        return self.tick * self.multiplier


# F2 and F5 of the research doc. Micros are the default (owner decision 2): same prices, 1/10 size.
SPECS: Dict[str, ContractSpec] = {
    "MES": ContractSpec("MES", "ES", 5.0, 0.25, 0.62, "SPY"),
    "ES": ContractSpec("ES", "ES", 50.0, 0.25, 2.25, "SPY"),
    "MNQ": ContractSpec("MNQ", "NQ", 2.0, 0.25, 0.62, "QQQ"),
    "NQ": ContractSpec("NQ", "NQ", 20.0, 0.25, 2.25, "QQQ"),
}
DEFAULT_SYMBOLS = ("MES", "MNQ")
SLIPPAGE_TICKS_RTH = 1          # 09:30-16:00 ET
SLIPPAGE_TICKS_ETH = 2          # overnight (daily bars fill at the 18:00 ET open)
ROLL_LEGS = 2                   # a roll closes the old contract and opens the new one


def is_futures(exchange: Optional[str]) -> bool:
    return (exchange or "").lower() == US_FUTURES


def spec_for(symbol: str) -> ContractSpec:
    s = (symbol or "").strip().upper()
    if s not in SPECS:
        raise ValueError(f"unsupported US futures contract {symbol!r}; supported: {', '.join(SPECS)} "
                         "(GC, SI and VIX wait for more history)")
    return SPECS[s]


def in_rth(ts_utc) -> bool:
    ts = pd.Timestamp(ts_utc)
    lt = (ts.tz_localize("UTC") if ts.tzinfo is None else ts).tz_convert(NY)
    return lt.weekday() < 5 and RTH_MINUTES[0] <= lt.time() < RTH_MINUTES[1]


# ------------------------------------------------------------------ calendar

def next_trading_day(d: date) -> date:
    while not us_market.is_trading_day(d):
        d += timedelta(days=1)
    return d


def trade_date(ts_utc) -> date:
    """CME trade date of a minute (naive UTC or aware): 18:00 ET opens the next day; a day NYSE
    is closed rolls into the next trading day."""
    ts = pd.Timestamp(ts_utc)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
    local = ts.tz_convert(NY).tz_localize(None)
    return next_trading_day((local + SESSION_SHIFT).date())


def trade_date_index(index) -> pd.DatetimeIndex:
    """``trade_date`` of every timestamp (naive UTC or aware), as naive 00:00 UTC of the date:
    the label of that session's daily bar."""
    index = pd.DatetimeIndex(index)
    if not len(index):
        return pd.DatetimeIndex([], name=index.name)
    aware = index.tz_localize("UTC") if index.tz is None else index.tz_convert("UTC")
    local = aware.tz_convert(NY).tz_localize(None) + SESSION_SHIFT
    days = local.normalize()
    mapping = {d: pd.Timestamp(next_trading_day(d.date())) for d in days.unique()}
    return pd.DatetimeIndex([mapping[d] for d in days], name=index.name)


def session_bounds_utc(d: date) -> Tuple[datetime, datetime]:
    """(open, close) of trade date ``d`` as naive UTC: 18:00 ET the previous calendar evening
    (Sunday for Monday) to 17:00 ET on ``d``. Minutes of a holiday session before it also map
    to ``d`` (``trade_date``); they are not counted here."""
    o = datetime.combine(d - timedelta(days=1), SESSION_OPEN, tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    c = datetime.combine(d, time(17, 0), tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    return o, c


def sessions(start, end) -> List[date]:
    """Trade dates whose session overlaps [start, end] (naive values are UTC)."""
    lo, hi = us_market._as_naive_utc(start), us_market._as_naive_utc(end)
    out, d = [], lo.date()
    while d <= (hi + timedelta(days=1)).date():
        if us_market.is_trading_day(d):
            o, c = session_bounds_utc(d)
            if c > lo and o <= hi:
                out.append(d)
        d += timedelta(days=1)
    return out


def expected_bars(timeframe: str, start, end) -> int:
    per = BARS_PER_SESSION[timeframe]
    end = end - timedelta(microseconds=1) if isinstance(end, datetime) else end
    return per * len(sessions(start, end))


def quarterly_expiries(start: date, end: date) -> List[date]:
    """Third Fridays of March, June, September and December in [start, end]."""
    out = []
    for y in range(start.year, end.year + 1):
        for m in (3, 6, 9, 12):
            e = us_market._nth_weekday(y, m, 4, 3)
            if start <= e <= end:
                out.append(e)
    return out


# ------------------------------------------------------------------ bars

def bars_sql(timeframe: str) -> str:
    """Bars for :symbol, :start <= time <= :end, split by roll segment so each part can take
    its own price factor before the parts are joined (``frame_from_rows``). ``:rolls`` is the
    sorted timestamptz[] of roll minutes; segment k holds minutes with k rolls at or before
    them (width_bucket). Bound parameters: symbol, start, end, rolls."""
    if timeframe not in FRAME_MINUTES:
        raise ValueError(f"unsupported US futures timeframe: {timeframe}")
    minutes = FRAME_MINUTES[timeframe]
    if minutes is None:
        bucket = "((time AT TIME ZONE 'America/New_York') + INTERVAL '6 hours')::date"
    elif minutes == 1:
        bucket = "(time AT TIME ZONE 'America/New_York')"
    else:
        bucket = (f"time_bucket(INTERVAL '{minutes} minutes', (time AT TIME ZONE 'America/New_York'), "
                  f"TIMESTAMP '2000-01-02 18:00:00')")
    return (f"SELECT {bucket} AS bucket, width_bucket(time, CAST(:rolls AS timestamptz[])) AS seg, "
            f"first(open, time) AS open, max(high) AS high, min(low) AS low, last(close, time) AS close, "
            f"sum(volume) AS volume, count(*) AS n, min(time) AS t0 "
            f"FROM {FUTURES_TABLE} WHERE symbol = :symbol AND time >= :start AND time <= :end "
            f"GROUP BY 1, 2 ORDER BY 1, 2")


def segment_factors(ratios: Sequence[float]) -> List[float]:
    """Price factor of segment k (0..n): the product of new/old of rolls k..n-1, i.e. every
    roll after the minute. Segment n (after the last roll) is unadjusted."""
    out, total = [1.0] * (len(ratios) + 1), 1.0
    for k in range(len(ratios) - 1, -1, -1):
        total *= float(ratios[k])
        out[k] = total
    return out


def frame_from_rows(rows, timeframe: str, ratios: Sequence[float] = (), end=None) -> pd.DataFrame:
    """Join the roll segments of each bucket with their adjustments; index naive UTC bar open
    (daily: 00:00 UTC of the trade date). Daily buckets on a closed NYSE day join the next
    trading day. Buckets not over by ``end`` are dropped."""
    cols = ["open", "high", "low", "close", "volume"]
    empty = pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name="timestamp"), dtype="float64")
    if not rows:
        return empty
    adj = segment_factors(ratios)
    f = pd.DataFrame([tuple(r) for r in rows], columns=["bucket", "seg"] + cols + ["n", "t0"])
    for c in cols:
        f[c] = pd.to_numeric(f[c], errors="coerce").astype("float64")
    f["volume"] = f["volume"].fillna(0.0)
    factor = f["seg"].astype(int).clip(0, len(adj) - 1).map(lambda k: adj[k])
    for c in ("open", "high", "low", "close"):
        f[c] = f[c] * factor
    minutes = FRAME_MINUTES[timeframe]
    if minutes is None:
        f["bucket"] = [next_trading_day(pd.Timestamp(b).date()) for b in f["bucket"]]
    f = f.sort_values(["bucket", "seg"], kind="mergesort")
    g = f.groupby("bucket", sort=True)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum()})
    if minutes is None:
        index = pd.DatetimeIndex(pd.to_datetime(list(out.index)))
        closes = [session_bounds_utc(d.date())[1] for d in index]
    else:
        local = pd.DatetimeIndex(pd.to_datetime(list(out.index))).tz_localize(NY, ambiguous=True,
                                                                            nonexistent="shift_forward")
        index = local.tz_convert("UTC").tz_localize(None)
        closes = [ts + timedelta(minutes=minutes) for ts in index]
    out.index = index.rename("timestamp")
    out = out[~out.index.isna()]
    if end is not None and len(out):
        limit = us_market._as_naive_utc(end) + timedelta(minutes=1)
        keep = [c <= limit for c, ts in zip(closes, index) if not pd.isna(ts)]
        out = out[keep]
    return out[cols]


# ------------------------------------------------------------------ rolls

@dataclass(frozen=True)
class Roll:
    expiry: date
    time: datetime              # naive UTC: first minute of the new contract
    gap: float                  # new minus old contract, index points
    gap_pct: float              # gap / old contract price, percent
    ratio_change_pct: float     # the roll day's dividend-corrected future/ETF ratio change
    confidence: float           # largest / second largest ratio change in the window
    roll_day: date

    @property
    def ratio(self) -> float:
        """New / old contract price: the factor applied to every earlier bar."""
        return 1.0 + self.gap_pct / 100.0

    def as_dict(self) -> dict:
        return {"expiry": self.expiry.isoformat(), "time": self.time.isoformat() + "Z",
                "roll_day": self.roll_day.isoformat(), "gap_points": round(self.gap, 4),
                "gap_pct": round(self.gap_pct, 4), "ratio_change_pct": round(self.ratio_change_pct, 4),
                "confidence": round(self.confidence, 2)}


ROLL_MINUTES_SQL = (f"SELECT time, open::float8, close::float8 FROM {FUTURES_TABLE} "
                    "WHERE symbol = :symbol AND time >= :start AND time <= :end ORDER BY time")
# One row per minute: raw sources first (the ETF proxies never split in the window used).
PROXY_MINUTES_SQL = (f"SELECT DISTINCT ON (time) time, close::float8 FROM {us_market.EQUITY_TABLE} "
                     "WHERE symbol = :symbol AND time >= :start AND time <= :end "
                     f"ORDER BY time, (source IS DISTINCT FROM '{us_market.GAP_FILL_SOURCE}') DESC")
PROXY_DIVIDENDS_SQL = (f"SELECT ex_date, amount::float8 FROM {us_market.ACTIONS_TABLE} "
                       "WHERE symbol = :symbol AND action = 'dividend' AND ex_date >= :a AND ex_date <= :b")


def _rth_mask(index: pd.DatetimeIndex) -> np.ndarray:
    local = index.tz_localize("UTC").tz_convert(NY)
    t = np.asarray(local.hour * 60 + local.minute)
    return (t >= 570) & (t < 960) & (np.asarray(local.weekday) < 5)


def detect_roll(expiry: date, fut: pd.DataFrame, etf: pd.Series, dividends: Dict[date, float]) -> Optional[Roll]:
    """One quarterly roll from minute data around ``expiry`` (see the module docstring).

    ``fut``: naive-UTC-indexed frame with open and close; ``etf``: naive-UTC-indexed closes;
    ``dividends``: ETF ex-date -> cash amount. None when the window lacks data."""
    if fut.empty or etf.empty:
        return None
    joined = pd.DataFrame({"f": fut["close"]}).join(etf.rename("e"), how="inner")
    joined = joined[_rth_mask(joined.index)]
    joined = joined[(joined["f"] > 0) & (joined["e"] > 0)]
    if joined.empty:
        return None
    local_day = joined.index.tz_localize("UTC").tz_convert(NY).date
    joined["day"] = local_day
    joined["ratio"] = joined["f"] / joined["e"]
    last = joined[joined.index.tz_localize("UTC").tz_convert(NY).time >= time(15, 30)]
    daily = last.groupby("day").agg(f=("f", "last"), e=("e", "last"))
    if len(daily) < 3:
        return None
    days = list(daily.index)
    changes = {}
    for prev, d in zip(days[:-1], days[1:]):
        div = sum(a for ex, a in dividends.items() if prev < ex <= d)
        before = daily.loc[prev, "f"] / daily.loc[prev, "e"]
        after = daily.loc[d, "f"] / (daily.loc[d, "e"] + div)
        changes[d] = (after / before - 1.0) * 100.0
    lo, hi = expiry - timedelta(days=8), expiry - timedelta(days=3)
    candidates = {d: c for d, c in changes.items() if lo <= d <= hi}
    if not candidates:
        return None
    roll_day = max(candidates, key=lambda d: abs(candidates[d]))
    others = sorted((abs(c) for d, c in changes.items() if d != roll_day), reverse=True)
    confidence = abs(candidates[roll_day]) / others[0] if others and others[0] > 0 else float("inf")
    prev_day = days[days.index(roll_day) - 1]

    # roll minute: the vendor switches at 00:00 UTC of the roll date (19:00/20:00 ET the evening
    # before) or at the session open just before it. A jump at 00:00 UTC of at least half the
    # day's ratio change marks the first; otherwise the session open is taken.
    span_lo = datetime.combine(prev_day, time(16, 0), tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    span_hi = datetime.combine(roll_day, time(9, 30), tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    night = fut[(fut.index > span_lo) & (fut.index <= span_hi)]
    if night.empty:
        return None
    prev_close = fut["close"].shift(1)
    midnight = datetime.combine(roll_day, time(0, 0))
    at = night[(night.index >= midnight) & (night.index < midnight + timedelta(minutes=5))]
    expected = abs(candidates[roll_day]) / 100.0
    roll_time = None
    if len(at):
        t0 = at.index[0]
        jump = abs(float(fut.loc[t0, "open"]) / float(prev_close.loc[t0]) - 1.0) if prev_close.loc[t0] > 0 else 0.0
        if expected > 0 and jump >= 0.5 * expected:
            roll_time = t0
    if roll_time is None:
        gaps = pd.Series(night.index, index=night.index).diff() > pd.Timedelta(minutes=30)
        opens = list(night.index[gaps.to_numpy()])
        roll_time = opens[0] if opens else night.index[0]      # not a limit-halt reopen

    measured = _roll_gap(joined, roll_time, dividends)
    if measured is None:
        return None
    if abs(measured[1]) < INTRADAY_ROLL_SHARE * abs(candidates[roll_day]):
        intraday = _intraday_roll_minute(joined, roll_day)
        if intraday is not None:
            alt = _roll_gap(joined, intraday, dividends)
            if alt is not None and abs(alt[1]) >= INTRADAY_ROLL_SHARE * abs(candidates[roll_day]):
                roll_time, measured = intraday, alt
    gap, gap_pct = measured
    return Roll(expiry, pd.Timestamp(roll_time).to_pydatetime(), gap, gap_pct,
                candidates[roll_day], confidence, roll_day)


def _roll_gap(joined: pd.DataFrame, roll_time, dividends: Dict[date, float]) -> Optional[Tuple[float, float]]:
    """(gap points, gap percent) from the matched regular-hours minutes around ``roll_time``."""
    before = joined[joined.index < roll_time].tail(ROLL_WINDOW)
    after = joined[joined.index >= roll_time].head(ROLL_WINDOW)
    if len(before) < 5 or len(after) < 5:
        return None
    div = sum(a for ex, a in dividends.items() if before.index[-1].date() < ex <= after.index[0].date())
    e_after = float(after["e"].median())
    r_before = float(before["ratio"].median())
    r_after = float((after["f"] / (after["e"] + div)).median())
    gap = (r_after - r_before) * (e_after + div)
    old = r_before * (e_after + div)
    return gap, gap / old * 100.0


def _intraday_roll_minute(joined: pd.DataFrame, roll_day: date):
    """The roll day's regular-hours minute whose future/ETF ratio moved most from the minute
    before (the first minute of the new contract), or None."""
    day = joined[joined["day"] == roll_day]
    if len(day) < 2:
        return None
    step = (day["ratio"] / day["ratio"].shift(1) - 1.0).abs().iloc[1:]
    return step.idxmax() if len(step) else None


def window_for(expiry: date) -> Tuple[datetime, datetime]:
    """Minute range fetched to detect the roll of ``expiry`` (naive UTC)."""
    return (datetime.combine(expiry - timedelta(days=12), time(0, 0)),
            datetime.combine(expiry - timedelta(days=1), time(23, 59)))


# ------------------------------------------------------------------ account terms

@dataclass(frozen=True)
class FuturesTerms:
    """Everything the order simulator needs for a futures account, carried on the bars as
    ``bars.attrs['futures']`` (the same channel as the tick size): contract, roll minutes,
    and the T-bill rate by date (percent)."""
    spec: ContractSpec
    rolls: Tuple[datetime, ...] = ()
    rates: Tuple[Tuple[date, float], ...] = ()
    leverage: float = 1.0       # notional / equity at entry

    def rate_series(self) -> pd.Series:
        if not self.rates:
            return pd.Series(dtype="float64")
        return pd.Series([r for _, r in self.rates], index=pd.DatetimeIndex([pd.Timestamp(d) for d, _ in self.rates]),
                         dtype="float64").sort_index()

    def roll_flags(self, index: pd.DatetimeIndex, bar_span: timedelta) -> np.ndarray:
        """True on the bar a roll happens in (or the first bar after it): a position carried
        into that bar rolled."""
        flags = np.zeros(len(index), dtype=bool)
        if not len(index):
            return flags
        starts = index.asi8
        span = int(bar_span / timedelta(microseconds=1)) * 1000
        for t in self.rolls:
            v = pd.Timestamp(t).value
            i = int(np.searchsorted(starts, v, side="right")) - 1
            if i < 0:
                i = 0
            elif v >= starts[i] + span:
                i += 1
            if 0 <= i < len(flags) and (i > 0 or v >= starts[0]):
                flags[i] = True
        return flags

    def daily_rates(self, index: pd.DatetimeIndex) -> np.ndarray:
        """Annual T-bill rate (fraction) in force at each bar (last published on or before)."""
        s = self.rate_series()
        if s.empty:
            return np.zeros(len(index))
        days = pd.DatetimeIndex(index.normalize())
        unique = days.unique()                    # intraday bars share a day
        by_day = s.reindex(s.index.union(unique)).sort_index().ffill().reindex(unique).fillna(0.0) / 100.0
        return by_day.reindex(days).to_numpy()
