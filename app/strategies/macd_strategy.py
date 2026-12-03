"""MACD trading strategy (Backtrader subclass; not the shared protocol)."""
from typing import Dict

import backtrader as bt

from strategies.base import LongOnlyStrategy


class MACDStrategy(LongOnlyStrategy):
    """
    MACD crossover strategy.

    BUY when MACD crosses above the signal line.
    SELL when MACD crosses below the signal line.
    """

    params = (
        ("fast_period", 12),
        ("slow_period", 26),
        ("signal_period", 9),
        ("position_size", 1.0),
        ("printlog", False),
    )

    def setup_indicators(self):
        self.macd = bt.indicators.MACD(
            self.data.close,
            period_me1=self.params.fast_period,
            period_me2=self.params.slow_period,
            period_signal=self.params.signal_period,
        )

    def generate_signals(self) -> Dict[str, bool]:
        signals = {"buy": False, "sell": False}
        warmup = self.params.slow_period + self.params.signal_period
        if len(self.data) < warmup:
            return signals

        macd_now = self.macd.macd[0]
        macd_prev = self.macd.macd[-1]
        signal_now = self.macd.signal[0]
        signal_prev = self.macd.signal[-1]

        if macd_prev <= signal_prev and macd_now > signal_now:
            signals["buy"] = True
        if macd_prev >= signal_prev and macd_now < signal_now:
            signals["sell"] = True
        return signals
