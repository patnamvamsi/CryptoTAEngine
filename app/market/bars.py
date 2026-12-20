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
        self.provider = provider
        self.earliest = {}
        self.frames = {}
        self.loads = 0

    @staticmethod
    def _key(req: BarRequest):
        return req.exchange, req.symbol.upper(), req.timeframe, req.end_exclusive

    def plan(self, req: BarRequest) -> None:
        key = self._key(req)
        self.earliest[key] = min(self.earliest.get(key, req.start), req.start)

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
        return bars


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
