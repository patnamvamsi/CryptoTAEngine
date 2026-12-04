"""Statements every report carries, and the slippage diagnostic."""
from __future__ import annotations

from typing import List

import numpy as np
import pandas as pd

SURVIVORSHIP = "survivorship: universe = long-history listed instruments only; delisted instruments are not included (F-10)"
SLIPPAGE = "slippage is an assumed floor, not measured"
SEGMENTS = "walk-forward: each segment starts flat and is force-closed"


def bias_disclosures(*, full_span_years: float, regime_cycles, oos_trades: int,
                     walk_forward: bool = True) -> List[str]:
    cycles = "unknown" if regime_cycles is None else str(regime_cycles)
    out = [SURVIVORSHIP,
           f"sample: {full_span_years:.1f} years, {cycles} regime changes, {oos_trades} out-of-sample trades; "
           "the number of cycles and trades, not bars, is the effective sample",
           SLIPPAGE]
    if walk_forward:
        out.append(SEGMENTS)
    return out


def slippage_diagnostic(bars: pd.DataFrame, trades, charged_bps: float) -> dict:
    """Median |open[t+1]/close[t]-1| at the bars that produced fills. Diagnostic only."""
    opens, closes = bars["open"].to_numpy(), bars["close"].to_numpy()
    fills = [ts for t in trades for ts in (t.entry_ts, t.exit_ts)]
    positions = bars.index.get_indexer(pd.DatetimeIndex(fills)) if fills else []
    gaps = [abs(opens[i] / closes[i - 1] - 1.0) for i in positions if i > 0]
    return {"gap_bps_median": float(np.median(gaps)) * 1e4 if gaps else None,
            "charged_bps": charged_bps, "diagnostic_only": True}
