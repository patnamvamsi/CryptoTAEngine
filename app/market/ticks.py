"""Price tick sizes ("one tick" in file 14).

Binance spot PRICE_FILTER.tickSize from /api/v3/exchangeInfo, checked 2026-12-12. Add a
symbol here before running a tick-based strategy on it; an unknown symbol is refused
rather than guessed.
"""
from __future__ import annotations

import pandas as pd

TICK_SIZES = {
    ("binance", "BTCUSDT"): 0.01,
    ("binance", "ETHUSDT"): 0.01,
    ("binance", "BNBUSDT"): 0.01,
    ("binance", "XRPUSDT"): 0.0001,
    ("binance", "DOGEUSDT"): 0.00001,
    ("binance", "XRPAUD"): 0.0001,
}


def tick_size(exchange: str, symbol: str) -> float:
    try:
        return TICK_SIZES[(exchange, symbol.upper())]
    except KeyError:
        raise ValueError(f"tick size of {exchange}/{symbol} is not known (market/ticks.py)") from None


def bars_tick(bars: pd.DataFrame, exchange: str) -> float:
    """Tick size for loaded bars: an explicit ``tick_size`` attribute, else by symbol."""
    if "tick_size" in bars.attrs:
        return float(bars.attrs["tick_size"])
    symbol = bars.attrs.get("symbol")
    if not symbol:
        raise ValueError("bars carry no symbol, so the tick size is not known")
    return tick_size(exchange, symbol)
