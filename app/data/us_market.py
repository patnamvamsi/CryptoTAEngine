"""US equities venue (``us_equity``): NYSE calendar, regular-hours sessions, bar queries.

Source: CryptoMarketData's ``us_equity_ohlcv`` hypertable (one table, keyed by symbol; 1m bars
including extended hours; mito0o852 and live bars raw, h0d4r1 gap-fill bars split-adjusted).
Symbol coverage comes from ``us_symbol_catalog``; splits and dividends from
``us_corporate_actions`` (Yahoo). All read only.

Interpretations (reversible, logged in PROGRESS):
- Bars are regular trading hours only, 09:30-16:00 America/New_York (13:00 on early-close days).
- Intraday buckets are anchored at the open (1h: 09:30, 10:30, ... 15:30; 4h: 09:30, 13:30).
  The last bucket of a session is shorter. Daily bars are labelled 00:00 UTC of the trade date,
  as crypto and NSE daily bars are.
- Bars are aggregated in SQL: a 1d series over decades never leaves the database as 1m rows.
- Coverage counts sessions with at least one regular-hours bar against NYSE sessions: a minute
  without a trade has no bar in this source, so minute coverage would reject illiquid names.
- Bars are read in raw prices, one source per session (raw_minutes_sql), then back-adjusted
  for recorded splits and cash dividends anchored at the request's end (adjust_for_actions):
  a total-return series, like Yahoo's adjusted close. US_ADJUST_DIVIDENDS=false keeps splits only.
- A split-like overnight gap left after adjustment (no recorded action: typically a delisted
  symbol Yahoo does not know) blocks a validation, since an unadjusted split reads as a crash.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import Dict, FrozenSet, List, Optional
from zoneinfo import ZoneInfo

import pandas as pd

US_EQUITY = "us_equity"
US_OPTIONS = "us_options"       # options on an underlying's regular-hours bars (data/us_options.py)
US_EXCHANGES = (US_EQUITY, US_OPTIONS)
EQUITY_TABLE = "us_equity_ohlcv"
CATALOG_TABLE = "us_symbol_catalog"
ACTIONS_TABLE = "us_corporate_actions"
CATALOG_DATASET = {US_EQUITY: "equity", US_OPTIONS: "equity"}
NY = ZoneInfo("America/New_York")
RTH_OPEN = time(9, 30)
RTH_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)
FULL_SESSION_MINUTES = 390
FRAME_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": None}
BARS_PER_SESSION = {tf: (1 if m is None else math.ceil(FULL_SESSION_MINUTES / m)) for tf, m in FRAME_MINUTES.items()}
_SYMBOL_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")

# Unscheduled full-day closures (national mourning, weather, 9/11).
SPECIAL_CLOSURES: FrozenSet[date] = frozenset({
    date(1994, 4, 27), date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11), date(2007, 1, 2), date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5),
    date(2025, 1, 9),
})


def is_us(exchange: Optional[str]) -> bool:
    return (exchange or "").lower() in US_EXCHANGES


def norm_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not s or len(s) > 20 or not set(s) <= _SYMBOL_OK:
        raise ValueError(f"invalid US symbol: {symbol!r}")
    return s


# ------------------------------------------------------------------ calendar

def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(d: date) -> Optional[date]:
    """Saturday holidays move to Friday, Sunday holidays to Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=None)
def nyse_holidays(year: int) -> FrozenSet[date]:
    days = set()
    new_year = date(year, 1, 1)
    if new_year.weekday() == 6:
        days.add(new_year + timedelta(days=1))
    elif new_year.weekday() < 5:
        days.add(new_year)            # a Saturday New Year is not observed on the Friday before
    if year >= 1998:
        days.add(_nth_weekday(year, 1, 0, 3))          # Martin Luther King Jr. Day
    days.add(_nth_weekday(year, 2, 0, 3))              # Washington's Birthday
    days.add(_easter(year) - timedelta(days=2))        # Good Friday
    days.add(_last_weekday(year, 5, 0))                # Memorial Day
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))         # Juneteenth
    days.add(_observed(date(year, 7, 4)))              # Independence Day
    days.add(_nth_weekday(year, 9, 0, 1))              # Labor Day
    days.add(_nth_weekday(year, 11, 3, 4))             # Thanksgiving
    days.add(_observed(date(year, 12, 25)))            # Christmas
    days |= {d for d in SPECIAL_CLOSURES if d.year == year}
    return frozenset(days)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in nyse_holidays(d.year)


def is_early_close(d: date) -> bool:
    """13:00 closes: 3 July, the day after Thanksgiving, 24 December (when trading days)."""
    if not is_trading_day(d):
        return False
    if d.month == 7 and d.day == 3:
        return True
    if d.month == 11 and d == _nth_weekday(d.year, 11, 3, 4) + timedelta(days=1):
        return True
    return d.month == 12 and d.day == 24


def session_close_local(d: date) -> time:
    return EARLY_CLOSE if is_early_close(d) else RTH_CLOSE


def session_bounds_utc(d: date):
    """(open, close) of a session as naive UTC datetimes."""
    o = datetime.combine(d, RTH_OPEN, tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    c = datetime.combine(d, session_close_local(d), tzinfo=NY).astimezone(timezone.utc).replace(tzinfo=None)
    return o, c


def _as_naive_utc(dt) -> datetime:
    ts = pd.Timestamp(dt)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts.to_pydatetime()


def sessions(start, end) -> List[date]:
    """Trading days whose session overlaps [start, end] (naive values are UTC)."""
    lo, hi = _as_naive_utc(start), _as_naive_utc(end)
    out, d = [], (lo - timedelta(days=1)).date()
    while d <= hi.date():
        if is_trading_day(d):
            o, c = session_bounds_utc(d)
            if c > lo and o <= hi:
                out.append(d)
        d += timedelta(days=1)
    return out


def expected_session_minutes(start, end) -> int:
    lo, hi = _as_naive_utc(start), _as_naive_utc(end)
    total = 0
    for d in sessions(lo, hi):
        o, c = session_bounds_utc(d)
        a, b = max(o, lo), min(c, hi + timedelta(minutes=1))
        if b > a:
            total += int((b - a).total_seconds() // 60)
    return total


def expected_bars(timeframe: str, start, end) -> int:
    """Expected bars in [start, end): sessions times bars per full session, early closes prorated."""
    minutes = FRAME_MINUTES[timeframe]
    total = 0
    for d in sessions(start, end - timedelta(microseconds=1) if isinstance(end, datetime) else end):
        if minutes is None:
            total += 1
        else:
            o, c = session_bounds_utc(d)
            total += math.ceil((c - o).total_seconds() / 60 / minutes)
    return total


# ------------------------------------------------------------------ queries

_RTH_WHERE = ("lt::time >= TIME '09:30' AND lt::time < TIME '16:00' "
              "AND extract(isodow FROM lt) < 6")


# h0d4r1 bars are not dividend-adjusted, and split-adjusted only for SOME symbols; mito0o852
# and live bars are raw. Measured h0d4r1/mito before a split (2026-12-27): adjusted for NVDA (1/40
# before 2021-07, 1/10 to 2024-06), MLI (incl. 2:1 on 2026-07-01), WMT, AVGO, SMCI, FAST, COKE;
# raw for ETFs (IJH, SPXN, NVDX, VUG 6:1 on 2026-04-21, IWF) and some stocks and ADRs (MTH, USLM,
# SONY, HDB, REX). So each split is checked against h0d4r1's own bars: a jump of about the ratio
# across the ex-date means h0d4r1 is raw there (no factor); no jump means adjusted.
GAP_FILL_SOURCE = "h0d4r1"
GAP_FILL_ADJUSTED_THROUGH = "2026-10-23"


def raw_minutes_sql() -> str:
    """Regular-hours 1m rows for :symbol, :start <= time <= :end, in raw (traded) prices.

    One source per session: sessions with any raw row (mito0o852, live) use only raw rows, so
    split-adjusted h0d4r1 minutes never mix into a raw session. Sessions with only h0d4r1 rows
    are converted back to raw prices with the splits recorded after the session and up to the
    revision's last bar (us_corporate_actions) that h0d4r1 itself adjusted for: a split counts
    only when h0d4r1's last close before the ex-date over its last close in the four days from
    the ex-date (not the first print, which can be wild: CTVA 2026-10-01) is closer to 1 than
    to the ratio (in log terms). A split with no h0d4r1 bar on either side
    does not count. A symbol without recorded splits keeps h0d4r1's prices there, which the split
    preflight then sees as a gap if they were adjusted."""
    return (
        f"WITH m AS (SELECT time, open, high, low, close, volume, source, "
        f"(time AT TIME ZONE 'America/New_York') AS lt FROM {EQUITY_TABLE} "
        f"WHERE symbol = :symbol AND time >= :start AND time <= :end), "
        f"r AS (SELECT *, bool_or(source IS DISTINCT FROM '{GAP_FILL_SOURCE}') "
        f"OVER (PARTITION BY lt::date) AS has_raw FROM m WHERE {_RTH_WHERE}), "
        f"sp AS (SELECT a.ex_date, a.ratio FROM {ACTIONS_TABLE} a "
        f"WHERE a.symbol = :symbol AND a.action = 'split' AND a.ratio > 0 AND a.ratio <> 1 "
        f"AND a.ex_date <= DATE '{GAP_FILL_ADJUSTED_THROUGH}' "
        f"AND abs(ln((SELECT b.close FROM {EQUITY_TABLE} b WHERE b.symbol = :symbol "
        f"AND b.source = '{GAP_FILL_SOURCE}' AND b.time < (a.ex_date::timestamp AT TIME ZONE 'America/New_York') "
        f"AND b.close > 0 ORDER BY b.time DESC LIMIT 1) / (SELECT b.close FROM {EQUITY_TABLE} b "
        f"WHERE b.symbol = :symbol AND b.source = '{GAP_FILL_SOURCE}' "
        f"AND b.time >= (a.ex_date::timestamp AT TIME ZONE 'America/New_York') "
        f"AND b.time < ((a.ex_date + 4)::timestamp AT TIME ZONE 'America/New_York') AND b.close > 0 "
        f"ORDER BY b.time DESC LIMIT 1))) < abs(ln(a.ratio)) / 2), "
        f"k AS (SELECT d, coalesce((SELECT exp(sum(ln(sp.ratio))) FROM sp WHERE sp.ex_date > d), 1)::float8 AS k "
        f"FROM (SELECT DISTINCT lt::date AS d FROM r WHERE NOT has_raw) s) "
        f"SELECT r.time, r.lt, r.open * coalesce(k.k, 1) AS open, r.high * coalesce(k.k, 1) AS high, "
        f"r.low * coalesce(k.k, 1) AS low, r.close * coalesce(k.k, 1) AS close, "
        f"r.volume / coalesce(k.k, 1) AS volume FROM r LEFT JOIN k ON k.d = r.lt::date "
        f"WHERE NOT r.has_raw OR r.source IS DISTINCT FROM '{GAP_FILL_SOURCE}'")


def bars_sql(timeframe: str) -> str:
    """Regular-hours bars for :symbol with :start <= time <= :end, labelled in New York time
    (daily: the trade date), in raw prices (see raw_minutes_sql). Bound parameters: symbol,
    start, end."""
    if timeframe not in FRAME_MINUTES:
        raise ValueError(f"unsupported US timeframe: {timeframe}")
    minutes = FRAME_MINUTES[timeframe]
    base = raw_minutes_sql()
    if minutes == 1:
        return f"SELECT lt AS bucket, open, high, low, close, volume, 1 AS n FROM ({base}) m ORDER BY time"
    bucket = "lt::date" if minutes is None else \
        f"time_bucket(INTERVAL '{minutes} minutes', lt, TIMESTAMP '2000-01-03 09:30:00')"
    return (f"SELECT {bucket} AS bucket, first(open, time) AS open, max(high) AS high, "
            f"min(low) AS low, last(close, time) AS close, sum(volume) AS volume, count(*) AS n "
            f"FROM ({base}) m GROUP BY 1 ORDER BY 1")


def frame_from_rows(rows, timeframe: str, end=None) -> pd.DataFrame:
    """DataFrame indexed by naive UTC bar open (daily: 00:00 UTC of the trade date). Buckets
    whose session part is not over by ``end`` are dropped, so a forming bar never enters."""
    cols = ["open", "high", "low", "close", "volume"]
    if not rows:
        return pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name="timestamp"), dtype="float64")
    frame = pd.DataFrame([tuple(r) for r in rows], columns=["bucket"] + cols + ["n"])
    for c in cols:
        frame[c] = pd.to_numeric(frame[c], errors="coerce").astype("float64")
    frame["volume"] = frame["volume"].fillna(0.0)
    minutes = FRAME_MINUTES[timeframe]
    if minutes is None:
        days = pd.to_datetime(frame["bucket"])
        index = pd.DatetimeIndex(days.dt.normalize())
        closes = [session_bounds_utc(d.date())[1] for d in index]
    else:
        local = pd.DatetimeIndex(pd.to_datetime(frame["bucket"])).tz_localize(NY)
        index = local.tz_convert("UTC").tz_localize(None)
        closes = [min(ts + timedelta(minutes=minutes), session_bounds_utc(ts.date())[1]) for ts in index]
    frame.index = index.rename("timestamp")
    frame = frame[cols]
    if end is not None and len(frame):
        limit = _as_naive_utc(end) + timedelta(minutes=1)
        frame = frame[[c <= limit for c in closes]]
    return frame


# ------------------------------------------------------------------ corporate actions

SPLIT_RATIOS = (1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50, 100)
SPLIT_TOLERANCE = 0.03


def probable_splits(daily: pd.DataFrame) -> List[Dict]:
    """Overnight gaps (previous close to open) within 3% of a split ratio, either direction.
    Run on adjusted bars it finds the splits no recorded corporate action explains."""
    if daily is None or len(daily) < 2:
        return []
    prev_close = daily["close"].shift(1)
    ratio = (prev_close / daily["open"]).iloc[1:]
    found = []
    for ts, r in ratio.items():
        if not (r > 0 and math.isfinite(r)):
            continue
        for direction, value in (("split", r), ("reverse_split", 1 / r)):
            if value < 1.4:
                continue
            nearest = min(SPLIT_RATIOS, key=lambda s: abs(value / s - 1))
            if abs(value / nearest - 1) <= SPLIT_TOLERANCE:
                found.append({"date": pd.Timestamp(ts).date().isoformat(), "kind": direction,
                              "ratio": nearest, "gap": round(float(r), 6)})
    return found


# ---------------------------------------------------------------- corporate-action adjustment
ACTIONS_SQL = (f"SELECT ex_date, action, ratio, amount FROM {ACTIONS_TABLE} "
               "WHERE symbol = :symbol AND ex_date > :start ORDER BY ex_date")


def adjust_for_actions(df: pd.DataFrame, actions, end, dividends: bool = True):
    """Back-adjust raw bars for splits (and cash dividends), anchored at ``end``.

    ``actions``: rows (ex_date, action, ratio, amount) from ``us_corporate_actions`` with
    ex_date after the first bar; actions after ``end`` only rescale dividend amounts. Bars
    keep the prices they traded at on ``end``'s date; every bar before an ex-date is scaled:

      split r:          prices / r, volume * r
      dividend D:       prices * (1 - D / C), C = the close of the last bar before the ex-date
                        (the same rule Yahoo's adjusted close uses: returns include the cash)

    Yahoo reports dividends in today's share units, so D is first rescaled by the splits after
    ``end`` to the anchor's units. Bar dates are UTC dates: the trade date for daily bars and
    the session date for regular-hours bars, which never cross UTC midnight.

    Returns (adjusted frame, list of applied actions).
    """
    if df is None or df.empty or not actions:
        return df, []
    anchor = pd.Timestamp(_as_naive_utc(end)).date() if end is not None else df.index[-1].date()
    acts = []
    for ex, kind, ratio, amount in actions:
        ex = ex if isinstance(ex, date) and not isinstance(ex, datetime) else pd.Timestamp(ex).date()
        acts.append((ex, kind, float(ratio) if ratio is not None else None,
                     float(amount) if amount is not None else None))
    bar_dates = pd.Index([ts.date() for ts in df.index])
    first = bar_dates[0]
    in_window = [a for a in acts if first < a[0] <= anchor]
    later_split = math.prod(r for ex, kind, r, _ in acts if kind == "split" and ex > anchor and r and r > 0)

    out = df.copy()
    prices = ["open", "high", "low", "close"]
    applied = []
    split_factor = pd.Series(1.0, index=df.index)
    for ex, kind, r, _ in in_window:
        if kind == "split" and r and r > 0 and math.isfinite(r):
            mask = bar_dates < ex
            split_factor[mask] /= r
            applied.append({"ex_date": ex.isoformat(), "action": "split", "ratio": r})
    out[prices] = out[prices].mul(split_factor, axis=0)
    if "volume" in out:
        out["volume"] = out["volume"].div(split_factor)

    if dividends:
        div_factor = pd.Series(1.0, index=df.index)
        for ex, kind, _, amount in in_window:
            if kind != "dividend" or not amount or amount <= 0:
                continue
            before = bar_dates < ex
            if not before.any():
                continue
            prev_close = float(out["close"][before].iloc[-1])        # split-adjusted, anchor units
            f = 1.0 - amount * later_split / prev_close if prev_close > 0 else float("nan")
            if not (0.0 < f < 1.0):
                continue                                             # bad record: never invert prices
            div_factor[before] *= f
            applied.append({"ex_date": ex.isoformat(), "action": "dividend", "amount": amount,
                            "factor": round(f, 6)})
        out[prices] = out[prices].mul(div_factor, axis=0)
    return out, applied
