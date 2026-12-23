"""NSE index daily closes (regime labels only; never tradable). Read-only."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
from sqlalchemy import text

from core.exceptions import DataFetchError
from data.coverage import CoverageReport, build_daily_report

# Columns as created by CryptoMarketData app/ingest/nse_index_daily_ingest.py.
TABLE = "nse_index_daily"


def _engine(engine):
    if engine is not None:
        return engine
    from data.storage.timeseries import timeseries_db

    if timeseries_db.engine is None:
        timeseries_db.initialize()
    return timeseries_db.engine


def _as_date(value) -> date:
    return value.date() if isinstance(value, datetime) else value


def fetch_index_daily(index: str, start, end, engine=None) -> pd.Series:
    """Close by date for start <= date <= end. Index name match ignores case."""
    query = text(
        f"SELECT time, close FROM {TABLE} "
        "WHERE lower(index_name) = lower(:index_name) AND time >= :start AND time <= :end "
        "ORDER BY time"
    )
    params = {"index_name": index, "start": _as_date(start), "end": _as_date(end)}
    try:
        with _engine(engine).connect() as conn:
            rows = conn.execute(query, params).fetchall()
    except Exception as exc:
        raise DataFetchError(f"Failed to fetch index {index}: {exc}") from exc
    series = pd.Series(
        [None if r[1] is None else float(r[1]) for r in rows],
        index=pd.DatetimeIndex(pd.to_datetime([r[0] for r in rows]), name="timestamp"),
        dtype="float64",
        name="close",
    )
    series = series.dropna()
    return series[~series.index.duplicated(keep="last")]


def assess_index_coverage(index: str, start, end, engine=None) -> CoverageReport:
    actual = len(fetch_index_daily(index, start, end, engine=engine))
    return build_daily_report(
        table_name=TABLE, exchange="zerodha", symbol=index,
        start=start, end=end, actual_bars=actual,
    )
