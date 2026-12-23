"""
Data fetching and management routes.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Dict, Optional
from datetime import datetime
import logging

from api.dependencies import get_data_provider, verify_api_key
from core.models import DataFetchRequest
from core.exceptions import DataFetchError
from data.providers.index_provider import assess_index_coverage
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data import us_market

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
    if us_market.is_us(exchange):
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
    """Probable splits inferred from overnight gaps (US prices are not adjusted; the source has
    no US corporate actions). A validation over a window with any of these is refused."""
    if not us_market.is_us(exchange):
        raise HTTPException(status_code=422, detail="corporate-action inference is for us_equity only")
    try:
        daily = data_provider.fetch_ohlcv(symbol=symbol, timeframe="1d", start_date=start_date,
                                          end_date=end_date, exchange=exchange)
        return {"symbol": symbol.upper(), "exchange": exchange, "adjusted": False,
                "sessions": len(daily), "probable_splits": us_market.probable_splits(daily)}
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
