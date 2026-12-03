"""Backtrader strategy registry. Not the shared SignalStrategy protocol (PR-08)."""
from typing import Any, Dict, List, Type

from strategies.bollinger_strategy import BollingerStrategy
from strategies.macd_strategy import MACDStrategy
from strategies.rsi_strategy import RSIStrategy

STRATEGY_REGISTRY: Dict[str, Type] = {
    "rsi": RSIStrategy,
    "macd": MACDStrategy,
    "bollinger": BollingerStrategy,
}

STRATEGY_META: Dict[str, Dict[str, Any]] = {
    "rsi": {
        "id": "rsi",
        "name": "RSI Strategy",
        "parameters": {
            "rsi_period": 14,
            "oversold": 30,
            "overbought": 70,
        },
    },
    "macd": {
        "id": "macd",
        "name": "MACD Strategy",
        "parameters": {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
        },
    },
    "bollinger": {
        "id": "bollinger",
        "name": "Bollinger Bands",
        "parameters": {
            "period": 20,
            "devfactor": 2.0,
        },
    },
}


def get_strategy_class(name: str):
    return STRATEGY_REGISTRY.get(name)


def list_strategies() -> List[Dict[str, Any]]:
    return [dict(STRATEGY_META[key]) for key in STRATEGY_REGISTRY]
