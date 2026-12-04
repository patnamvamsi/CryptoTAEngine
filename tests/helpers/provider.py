"""A market-data provider backed by an in-memory frame."""
from data.coverage import build_report

_RULES = {"1h": "1h", "4h": "4h", "1d": "1D"}


class FrameProvider:
    def __init__(self, bars):
        self.bars = bars
        self.step = bars.index[1] - bars.index[0]
        self.calls = []

    def fetch_ohlcv(self, symbol, timeframe, start_date, end_date, exchange):
        import pandas as pd

        self.calls.append((symbol, timeframe, start_date, end_date))
        out = self.bars[(self.bars.index >= start_date) & (self.bars.index <= end_date)]
        if pd.Timedelta(_RULES[timeframe]) < self.step:
            raise ValueError(f"source bars are coarser than {timeframe}")
        agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        return out.resample(_RULES[timeframe], label="left", closed="left").agg(agg).dropna()

    def assess_coverage(self, exchange, symbol, start_date, end_date):
        inside = self.bars[(self.bars.index >= start_date) & (self.bars.index < end_date)]
        share = len(inside) * self.step.total_seconds() / (end_date - start_date).total_seconds()
        report = build_report(table_name="fake", exchange=exchange, symbol=symbol, start=start_date,
                              end=end_date, table_exists=True, actual_bars=0)
        report.actual_bars = int(share * report.expected_bars)
        report.coverage = min(1.0, share)
        report.reason = None if share >= 0.95 else "insufficient_coverage"
        return report
