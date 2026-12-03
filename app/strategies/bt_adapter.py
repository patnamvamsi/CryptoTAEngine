"""Only Backtrader-aware wrapper. Goldens and POST /backtest/run do not import this."""
from __future__ import annotations

from datetime import timezone
from typing import List, Optional

import backtrader as bt

from shared.schemas import Bar, Side, StrategyState, Venue


class BacktraderStrategyAdapter(bt.Strategy):
    params = (("inner", None), ("venue", "binance"), ("symbol", "SYNTH"))

    def __init__(self):
        super().__init__()
        self.inner = self.p.inner
        if self.inner is None:
            raise ValueError("BacktraderStrategyAdapter requires inner SignalStrategy")
        self.state = StrategyState()
        self.recorded_sides: List[str] = []

    def next(self):
        dt = self.data.datetime.datetime(0)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        symbol = self.p.symbol or getattr(self.data, "_name", None) or "SYNTH"
        bar = Bar(
            ts=dt,
            open=float(self.data.open[0]),
            high=float(self.data.high[0]),
            low=float(self.data.low[0]),
            close=float(self.data.close[0]),
            volume=float(self.data.volume[0]),
            venue=Venue(self.p.venue),
            symbol=str(symbol).upper(),
        )
        self.state.bars.append(bar)
        period = int(getattr(self.inner, "warmup", 14) or 14)
        cap = min(500, max(period, int(self.inner.params.get("rsi_period", period))) + 1)
        if len(self.state.bars) > cap:
            self.state.bars = self.state.bars[-cap:]
        before = len(self.state.bars)
        intent = self.inner.on_bar(bar, self.state)
        if len(self.state.bars) != before:
            raise RuntimeError("on_bar must not grow state.bars")
        side = intent.side.value if intent is not None else "HOLD"
        self.recorded_sides.append(side)
        if intent is not None and intent.side == Side.BUY and not self.position:
            self.buy()
        elif intent is not None and intent.side == Side.SELL and self.position:
            self.close()
