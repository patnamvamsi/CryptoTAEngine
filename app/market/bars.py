"""One way to load bars."""
from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from core.exceptions import DataFetchError
from data.nse_holidays import is_nse_holiday
from data import us_market, us_futures
from market.timebase import bars_per_day

logger = logging.getLogger(__name__)

PRICE_COLUMNS = ["open", "high", "low", "close"]
COLUMNS = PRICE_COLUMNS + ["volume"]
CACHE_SIZE = 4
_cache: "OrderedDict[BarRequest, pd.DataFrame]" = OrderedDict()


@dataclass(frozen=True)
class BarRequest:
    exchange: str
    symbol: str
    timeframe: str
    start: datetime
    end_exclusive: datetime


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """UTC-naive sorted index, float64 OHLCV, no duplicates, no unusable rows."""
    if "timestamp" in df.columns:
        df = df.set_index("timestamp")
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise DataFetchError(f"bars are missing columns: {missing}")
    index = pd.DatetimeIndex(pd.to_datetime(df.index))
    if index.tz is not None:
        index = index.tz_convert("UTC").tz_localize(None)
    out = df[COLUMNS].astype("float64")
    out.index = index.rename("timestamp")
    out = out.sort_index(kind="mergesort")
    duplicated = out.index.duplicated(keep="last")
    if duplicated.any():
        logger.warning("dropping %d duplicate timestamps", int(duplicated.sum()))
        out = out[~duplicated]
    finite = np.isfinite(out.to_numpy()).all(axis=1)
    usable = finite & (out[PRICE_COLUMNS] > 0).all(axis=1).to_numpy()
    dropped = int((~usable).sum())
    if dropped:
        logger.warning("dropping %d rows with NaN or non-positive prices", dropped)
        out = out[usable]
    if (out["volume"] < 0).any():
        raise DataFetchError("bars contain negative volume")
    out = out.copy()
    out.attrs["dropped_rows"] = dropped
    return out


def _expected_bars(req: BarRequest) -> int:
    per_day = bars_per_day(req.exchange, req.timeframe)
    if us_market.is_us(req.exchange):
        return us_market.expected_bars(req.timeframe, req.start, req.end_exclusive)
    if us_futures.is_futures(req.exchange):
        return us_futures.expected_bars(req.timeframe, req.start, req.end_exclusive)
    if req.exchange == "zerodha":
        days = pd.date_range(req.start.date(), (req.end_exclusive - timedelta(microseconds=1)).date())
        return per_day * sum(1 for d in days if d.weekday() < 5 and not is_nse_holiday(d.date()))
    span = (req.end_exclusive - req.start).total_seconds()
    return int(span // (86400 / per_day))


def clear_cache() -> None:
    _cache.clear()


class BarPool:
    """Loads each (exchange, symbol, timeframe, end) once from the earliest start that will be
    asked for, then serves narrower requests by slicing. A slice has exactly the rows that
    ``load_bars`` would return for the same request; only the diagnostic attrs differ
    (``dropped_rows`` counts the wider load). Used by the trials stage, where every trial has
    its own warm-up start but most share a series."""

    def __init__(self, provider):
        self.provider = _MinuteSharing(provider)
        self.earliest = {}
        self.frames = {}
        self.loads = 0

    @staticmethod
    def _key(req: BarRequest):
        return req.exchange, req.symbol.upper(), req.timeframe, req.end_exclusive

    def plan(self, req: BarRequest) -> None:
        key = self._key(req)
        self.earliest[key] = min(self.earliest.get(key, req.start), req.start)
        self.provider.plan(req.exchange, req.symbol, req.start, req.end_exclusive - timedelta(minutes=1))

    def load(self, req: BarRequest) -> pd.DataFrame:
        key = self._key(req)
        start = min(self.earliest.get(key, req.start), req.start)
        wide = self.frames.get(key)
        if wide is None or wide.attrs["pool_start"] > req.start:
            wide = load_bars(BarRequest(req.exchange, req.symbol, req.timeframe, start, req.end_exclusive),
                             self.provider)
            wide.attrs["pool_start"] = start
            self.frames[key] = wide
            self.loads += 1
        bars = wide[(wide.index >= req.start) & (wide.index < req.end_exclusive)].copy()
        if bars.empty:
            raise DataFetchError(f"no data for {req.exchange}/{req.symbol} {req.timeframe} in window")
        bars.attrs = {"dropped_rows": wide.attrs.get("dropped_rows", 0), "symbol": req.symbol.upper(),
                      "exchange": req.exchange, "gap_bars": max(0, _expected_bars(req) - len(bars))}
        for terms in ("futures", "options"):  # account terms (us_futures, us_options)
            if terms in wide.attrs:
                bars.attrs[terms] = wide.attrs[terms]
        return bars


class _MinuteSharing:
    """Provider wrapper for BarPool: the timescale provider builds every timeframe from its 1m
    table, so one 1m query per (exchange, symbol) over the planned range can feed all of them.
    Each request slices the 1m frame with the provider's own bounds (start <= open_time <= end)
    and runs the provider's own aggregation, so the bars are the same as a direct query.
    Providers without ``_aggregate_ohlcv`` (test doubles) are passed through."""

    def __init__(self, provider):
        self.provider = provider
        self.shares = hasattr(provider, "_aggregate_ohlcv")
        self.ranges = {}
        self.minutes = {}
        self.minute_loads = 0

    def plan(self, exchange, symbol, start, end) -> None:
        key = (exchange, symbol.upper())
        lo, hi = self.ranges.get(key, (start, end))
        self.ranges[key] = (min(lo, start), max(hi, end))

    def fetch_ohlcv(self, symbol, timeframe, start_date=None, end_date=None, exchange="binance", **kw):
        key = (exchange, symbol.upper())
        if not self.shares or us_market.is_us(exchange) or us_futures.is_futures(exchange) or kw.get("limit") or key not in self.ranges or start_date is None or end_date is None:
            return self.provider.fetch_ohlcv(symbol=symbol, timeframe=timeframe, start_date=start_date,
                                             end_date=end_date, exchange=exchange, **kw)
        lo, hi = self.ranges[key]
        held = self.minutes.get(key)
        if held is None or held[0] > start_date or held[1] < end_date:
            lo, hi = min(lo, start_date), max(hi, end_date)
            frame = self.provider.fetch_ohlcv(symbol=symbol, timeframe="1m", start_date=lo, end_date=hi,
                                              exchange=exchange)
            held = (lo, hi, frame)
            self.minutes[key] = held
            self.minute_loads += 1
        frame = held[2]
        if frame is None or frame.empty:
            return frame
        lo_ts, hi_ts = pd.Timestamp(start_date), pd.Timestamp(end_date)
        if frame.index.tz is not None:       # the database compares naive bounds as UTC
            lo_ts = lo_ts.tz_localize("UTC") if lo_ts.tz is None else lo_ts
            hi_ts = hi_ts.tz_localize("UTC") if hi_ts.tz is None else hi_ts
        part = frame[(frame.index >= lo_ts) & (frame.index <= hi_ts)].copy()
        if part.empty or timeframe == "1m":
            return part
        return self.provider._aggregate_ohlcv(part, timeframe)


def load_bars(req: BarRequest, provider) -> pd.DataFrame:
    """Bars with start <= open time < end_exclusive. Gaps are not filled."""
    if req in _cache:
        _cache.move_to_end(req)
        return _cache[req].copy()
    bars_per_day(req.exchange, req.timeframe)  # reject unsupported before querying
    raw = provider.fetch_ohlcv(
        symbol=req.symbol,
        timeframe=req.timeframe,
        start_date=req.start,
        end_date=req.end_exclusive - timedelta(minutes=1),
        exchange=req.exchange,
    )
    if raw is None or raw.empty:
        raise DataFetchError(f"no data for {req.exchange}/{req.symbol} {req.timeframe}")
    bars = normalise(raw)
    dropped = bars.attrs.get("dropped_rows", 0)
    bars = bars[(bars.index >= req.start) & (bars.index < req.end_exclusive)].copy()
    if bars.empty:
        raise DataFetchError(f"no data for {req.exchange}/{req.symbol} {req.timeframe} in window")
    bars.attrs["dropped_rows"] = dropped
    bars.attrs["symbol"] = req.symbol.upper()      # tick size lookup (file 14)
    bars.attrs["exchange"] = req.exchange
    bars.attrs["gap_bars"] = max(0, _expected_bars(req) - len(bars))
    # A window that is still open can gain bars, so only closed windows are cached.
    if req.end_exclusive <= datetime.utcnow():
        _cache[req] = bars
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return bars.copy()
