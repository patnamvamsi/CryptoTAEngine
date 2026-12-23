"""Backtest data-coverage preflight (1m hypertables are the source of truth)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Optional

from data.nse_holidays import is_nse_holiday

COVERAGE_THRESHOLD = 0.95
NSE_SESSION_OPEN = time(3, 45)  # 09:15 IST
NSE_SESSION_CLOSE = time(10, 0)  # 15:30 IST
NSE_BARS_PER_FULL_SESSION = 375  # 6h15m of 1m bars


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass
class CoverageReport:
    table_name: str
    exchange: str
    symbol: str
    start_date: str
    end_date: str
    actual_bars: int
    expected_bars: int
    coverage: float
    threshold: float = COVERAGE_THRESHOLD
    table_exists: bool = True
    reason: Optional[str] = None

    @property
    def ok(self) -> bool:
        if not self.table_exists:
            return False
        if self.actual_bars <= 0:
            return False
        if self.expected_bars <= 0:
            return False
        return self.coverage >= self.threshold

    def to_detail(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["error"] = "DataCoverage"
        return payload


def expected_binance_1m(start: datetime, end: datetime) -> int:
    start = as_utc(start)
    end = as_utc(end)
    if end <= start:
        return 0
    return int((end - start).total_seconds() // 60)


def expected_nse_1m(start: datetime, end: datetime) -> int:
    """Session-adjusted expected 1m bars: 03:45–10:00 UTC, weekdays, minus holidays.

    Partial days are prorated so a 2-hour window does not demand 375 bars.
    """
    start = as_utc(start)
    end = as_utc(end)
    if end <= start:
        return 0

    total = 0
    day = start.date()
    last = end.date()
    while day <= last:
        if day.weekday() < 5 and not is_nse_holiday(day):
            open_dt = datetime.combine(day, NSE_SESSION_OPEN, tzinfo=timezone.utc)
            close_dt = datetime.combine(day, NSE_SESSION_CLOSE, tzinfo=timezone.utc)
            lo = max(start, open_dt)
            hi = min(end, close_dt)
            if hi > lo:
                total += int((hi - lo).total_seconds() // 60)
        day += timedelta(days=1)
    return total


def expected_1m_bars(exchange: str, start: datetime, end: datetime) -> int:
    if (exchange or "").lower() == "zerodha":
        return expected_nse_1m(start, end)
    return expected_binance_1m(start, end)


def build_report(
    *,
    table_name: str,
    exchange: str,
    symbol: str,
    start: datetime,
    end: datetime,
    table_exists: bool,
    actual_bars: int,
) -> CoverageReport:
    expected = expected_1m_bars(exchange, start, end)
    if not table_exists:
        reason = "table_missing"
        coverage = 0.0
        actual_bars = 0
    elif actual_bars <= 0:
        reason = "empty"
        coverage = 0.0
    elif expected <= 0:
        reason = "empty"
        coverage = 0.0
    else:
        coverage = actual_bars / expected
        reason = None if coverage >= COVERAGE_THRESHOLD else "insufficient_coverage"

    return CoverageReport(
        table_name=table_name,
        exchange=exchange.lower(),
        symbol=symbol,
        start_date=as_utc(start).isoformat(),
        end_date=as_utc(end).isoformat(),
        actual_bars=actual_bars,
        expected_bars=expected,
        coverage=round(coverage, 6),
        table_exists=table_exists,
        reason=reason,
    )


def expected_nse_days(start: datetime, end: datetime) -> int:
    """Weekdays that are not NSE holidays, both end dates included."""
    day, last = as_utc(start).date(), as_utc(end).date()
    total = 0
    while day <= last:
        if day.weekday() < 5 and not is_nse_holiday(day):
            total += 1
        day += timedelta(days=1)
    return total


def build_daily_report(
    *,
    table_name: str,
    exchange: str,
    symbol: str,
    start: datetime,
    end: datetime,
    actual_bars: int,
) -> CoverageReport:
    expected = expected_nse_days(start, end)
    if actual_bars <= 0 or expected <= 0:
        coverage, reason = 0.0, "empty"
    else:
        coverage = actual_bars / expected
        reason = None if coverage >= COVERAGE_THRESHOLD else "insufficient_coverage"
    return CoverageReport(
        table_name=table_name,
        exchange=exchange.lower(),
        symbol=symbol,
        start_date=as_utc(start).isoformat(),
        end_date=as_utc(end).isoformat(),
        actual_bars=actual_bars,
        expected_bars=expected,
        coverage=round(coverage, 6),
        reason=reason,
    )


def build_session_report(
    *,
    table_name: str,
    exchange: str,
    symbol: str,
    start: datetime,
    end: datetime,
    symbol_exists: bool,
    actual_sessions: int,
    expected_sessions: int,
) -> CoverageReport:
    """US equities: sessions with at least one regular-hours bar against NYSE sessions."""
    if not symbol_exists:
        coverage, reason, actual_sessions = 0.0, "table_missing", 0
    elif actual_sessions <= 0 or expected_sessions <= 0:
        coverage, reason = 0.0, "empty"
    else:
        coverage = min(1.0, actual_sessions / expected_sessions)
        reason = None if coverage >= COVERAGE_THRESHOLD else "insufficient_coverage"
    return CoverageReport(
        table_name=f"{table_name}[{symbol}]",
        exchange=exchange.lower(),
        symbol=symbol,
        start_date=as_utc(start).isoformat(),
        end_date=as_utc(end).isoformat(),
        actual_bars=actual_sessions,
        expected_bars=expected_sessions,
        coverage=round(coverage, 6),
        table_exists=symbol_exists,
        reason=reason,
    )
