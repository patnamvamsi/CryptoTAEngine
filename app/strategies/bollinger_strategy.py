"""Bollinger Bands trading strategy (Backtrader subclass; not the shared protocol)."""
from typing import Dict

import backtrader as bt

from strategies.base import LongOnlyStrategy


class BollingerStrategy(LongOnlyStrategy):
    """
    Mean-reversion Bollinger Bands strategy.

    BUY when close is below the lower band.
    SELL when close is above the upper band.
    """

    params = (
        ("period", 20),
        ("devfactor", 2.0),
        ("position_size", 1.0),
        ("printlog", False),
    )

    def setup_indicators(self):
        self.bb = bt.indicators.BollingerBands(
            self.data.close,
            period=self.params.period,
            devfactor=self.params.devfactor,
        )

    def generate_signals(self) -> Dict[str, bool]:
        signals = {"buy": False, "sell": False}
        if len(self.data) < self.params.period:
            return signals

        close = self.data.close[0]
        if close < self.bb.bot[0]:
            signals["buy"] = True
        if close > self.bb.top[0]:
            signals["sell"] = True
        return signals
