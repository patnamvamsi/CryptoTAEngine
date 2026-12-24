"""
Data fetching and management routes.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Dict, Optional
from datetime import datetime
import logging

import numpy as np
import pandas as pd

from core.config import settings

from api.dependencies import get_data_provider, verify_api_key
from core.models import DataFetchRequest
from core.exceptions import DataFetchError
from data.providers.index_provider import assess_index_coverage
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data import us_market, us_futures, us_options

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/data",
    tags=["Data"],
    dependencies=[Depends(verify_api_key)],
)


def _reraise_data_errors(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, DataFetchError):
        raise HTTPException(
            status_code=409,
            detail={"error": "DataCoverage", "reason": "fetch_failed", "detail": str(exc)},
        )
    logger.error("Error fetching data: %s", exc, exc_info=True)
    raise HTTPException(status_code=500, detail=str(exc))


@router.post("/fetch")
async def fetch_historical_data(
    request: DataFetchRequest,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider)
):
    """
    Fetch historical market data.

    Returns OHLCV data for the specified symbol and time range.
    """
    try:
        data = data_provider.fetch_ohlcv(
            symbol=request.symbol,
            timeframe=request.timeframe.value,
            start_date=request.start_date,
            end_date=request.end_date,
            exchange=request.source,
        )

        # Convert to JSON-serializable format
        data_dict = data.reset_index().to_dict(orient='records')

        return {
            'symbol': request.symbol,
            'timeframe': request.timeframe.value,
            'start_date': request.start_date,
            'end_date': request.end_date,
            'count': len(data_dict),
            'data': data_dict
        }

    except Exception as e:
        _reraise_data_errors(e)


@router.get("/coverage")
async def get_data_coverage(
    symbol: str,
    start_date: datetime,
    end_date: datetime,
    exchange: str = "binance",
    table_kind: Optional[str] = None,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider),
):
    """Coverage preflight. 409 if below 95% or empty.

    Default: the 1m hypertable. table_kind=daily: NSE index daily table, where
    symbol is the index name.
    """
    if table_kind not in (None, "daily"):
        raise HTTPException(status_code=422, detail="table_kind must be 'daily'")
    if table_kind == "daily" and exchange != "zerodha":
        raise HTTPException(status_code=422, detail="daily tables exist for zerodha only")
    try:
        if table_kind == "daily":
            report = assess_index_coverage(symbol, start_date, end_date)
            detail = {**report.to_detail(), "table_kind": "daily"}
        else:
            report = data_provider.assess_coverage(
                exchange=exchange,
                symbol=symbol,
                start_date=start_date,
                end_date=end_date,
            )
            detail = report.to_detail()
        if not report.ok:
            raise HTTPException(status_code=409, detail=detail)
        return detail
    except Exception as e:
        _reraise_data_errors(e)


@router.get("/symbols")
async def list_symbols(
    exchange: str = "binance",
    prefix: Optional[str] = None,
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    order: str = Query("rows", pattern="^(rows|symbol)$"),
    data_provider: SharedTimescaleProvider = Depends(get_data_provider),
):
    """Symbols of a venue. us_equity: from us_symbol_catalog (prefix search, most history first)."""
    if exchange == us_market.US_OPTIONS:
        # options underlyings supported so far (data/us_options.py), with their equity catalog rows
        symbols = []
        for s in us_options.UNDERLYINGS:
            if prefix and not s.startswith(prefix.upper()):
                continue
            row = next((r for r in data_provider.us_symbols(us_market.US_EQUITY, prefix=s, limit=10)
                        if r.get("symbol") == s), {"symbol": s})
            symbols.append({**row, "exchange": exchange})
        symbols = symbols[offset:offset + limit]
    elif us_market.is_us(exchange):
        symbols = data_provider.us_symbols(exchange, prefix=prefix, limit=limit, offset=offset, order=order)
    else:
        symbols = data_provider.get_available_symbols(exchange)
        if prefix:
            symbols = [x for x in symbols if str(x.get("symbol", "")).upper().startswith(prefix.upper())]
        symbols = symbols[offset:offset + limit]
    return {"exchange": exchange, "count": len(symbols), "symbols": symbols}


@router.get("/corporate-actions")
async def probable_corporate_actions(
    symbol: str,
    start_date: datetime,
    end_date: datetime,
    exchange: str = us_market.US_EQUITY,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider),
):
    """Recorded splits/dividends in the window (us_corporate_actions, from Yahoo) and the
    probable splits still visible in the adjusted bars: overnight gaps no recorded action
    explains (typically delisted symbols Yahoo does not know). A validation over a window with
    any probable split is refused."""
    if not us_market.is_us(exchange):
        raise HTTPException(status_code=422, detail="corporate actions are for us_equity only")
    try:
        daily = data_provider.fetch_ohlcv(symbol=symbol, timeframe="1d", start_date=start_date,
                                          end_date=end_date, exchange=exchange)
        recorded = [{"ex_date": str(ex), "action": kind, "ratio": float(r) if r is not None else None,
                     "amount": float(a) if a is not None else None}
                    for ex, kind, r, a in data_provider.us_corporate_actions(symbol, start_date)
                    if pd.Timestamp(ex) <= pd.Timestamp(end_date)]
        return {"symbol": symbol.upper(), "exchange": exchange, "adjusted": True,
                "dividends_adjusted": settings.US_ADJUST_DIVIDENDS, "sessions": len(daily),
                "recorded_actions": recorded, "probable_splits": us_market.probable_splits(daily)}
    except Exception as e:
        _reraise_data_errors(e)


@router.get("/futures-rolls")
def futures_rolls(
    symbol: str,
    start_date: datetime,
    end_date: datetime,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider),
):
    """Rolls detected in the unadjusted futures series between the dates, with the gap each
    adds to earlier bars (data/us_futures.py). First call for a decade can take a minute: each
    roll is measured once from minute data and then stored."""
    try:
        spec = us_futures.spec_for(symbol)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        lo, hi = us_market._as_naive_utc(start_date), us_market._as_naive_utc(end_date)
        rolls = [r for r in data_provider.futures_rolls(spec.symbol, lo, hi) if lo < r.time <= hi]
        return {"symbol": spec.symbol, "data_root": spec.data_root, "proxy": spec.proxy,
                "method": us_futures.ROLL_METHOD,
                "adjustment": "ratio (earlier bars multiplied by new/old contract price)",
                "count": len(rolls),
                "cumulative_factor": round(float(np.prod([r.ratio for r in rolls])) if rolls else 1.0, 6),
                "rolls": [r.as_dict() for r in rolls]}
    except Exception as e:
        _reraise_data_errors(e)


@router.get("/price/{symbol}")
async def get_current_price(
    symbol: str,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider)
):
    """Get current market price for a symbol."""
    try:
        price = data_provider.get_current_price(symbol)
        return {
            'symbol': symbol,
            'price': price,
            'timestamp': datetime.utcnow()
        }

    except Exception as e:
        logger.error(f"Error fetching price: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/orderbook/{symbol}")
async def get_orderbook(
    symbol: str,
    limit: int = 10,
    data_provider: SharedTimescaleProvider = Depends(get_data_provider)
):
    """Get order book for a symbol."""
    try:
        orderbook = data_provider.get_orderbook(symbol, limit)
        return {
            'symbol': symbol,
            'best_bid': orderbook['best_bid'],
            'best_ask': orderbook['best_ask'],
            'bids': orderbook['bids'][:limit],
            'asks': orderbook['asks'][:limit]
        }

    except Exception as e:
        logger.error(f"Error fetching orderbook: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
