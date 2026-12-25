"""Forward test (README.md): the frozen candidates on bars nobody had seen at the freeze. No ledger write.

Run any time; it reports what forward data exists. The verdict is read only at VERDICT_AFTER.
"""
import json, os, sys
from datetime import datetime
_here = os.path.dirname(os.path.abspath(__file__))
_root = os.path.abspath(os.path.join(_here, "../../.."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import numpy as np
import pandas as pd
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from market.bars import BarRequest, load_bars
from strategies.signals.registry import SIGNAL_REGISTRY
from validation.profiles import baseline_profile
from validation.runner import cost_for, run_params

# First bar after the last bar anyone had seen when the list was frozen (2026-12-25).
FORWARD_START = {"us_futures": pd.Timestamp("2026-10-22")}  # the 10-21 1d bar holds minutes of 10-20 already loaded
VERDICT_AFTER = {"us_futures": pd.Timestamp("2027-10-22")}     # 12 months of forward data
WARMUP = pd.Timedelta(days=800)


def main():
    cands = json.load(open(os.path.join(_here, "candidates.json")))
    provider, profile = SharedTimescaleProvider(), baseline_profile()
    now = datetime.utcnow()
    for c in cands:
        ex, start = c["exchange"], FORWARD_START[c["exchange"]]
        meta = SIGNAL_REGISTRY[c["strategy"]]
        label = f"{c['strategy']} {c['symbol']} {c['timeframe']} {c['params']} ({c['id'][:8]})"
        try:
            bars = load_bars(BarRequest(ex, c["symbol"], c["timeframe"], (start - WARMUP).to_pydatetime(), now), provider)
        except Exception as e:                       # no data at all after the start is an error here
            print(f"{label}: no forward data ({type(e).__name__}: {e})")
            continue
        fwd = bars[bars.index >= start]
        if fwd.empty:
            print(f"{label}: no forward data yet (last bar {bars.index[-1]})")
            continue
        end = fwd.index[-1] + (fwd.index[-1] - fwd.index[-2] if len(fwd) > 1 else pd.Timedelta(days=1))
        cost = cost_for(ex, profile, meta.long_only)
        r = run_params(meta, bars, c["params"], ex, c["timeframe"], start, end, cost, float(c["capital"] or 100_000))
        pnl = [t.net_pnl for t in r.trades]
        wins, losses = sum(p for p in pnl if p > 0), -sum(p for p in pnl if p < 0)
        pf = wins / losses if losses > 0 else float("inf") if wins > 0 else float("nan")
        c0, c1 = float(fwd["close"].iloc[0]), float(fwd["close"].iloc[-1])
        final = fwd.index[-1] >= VERDICT_AFTER[ex]
        print(f"{label}: {fwd.index[0]} -> {fwd.index[-1]} ({len(fwd)} bars)")
        print(f"  account {r.final / r.initial - 1:+.2%} (with interest)   trades {len(pnl)}   "
              f"trade P&L ${sum(pnl):,.0f}   dollar PF {pf:.2f}   hold {c1 / c0 - 1:+.2%}")
        if final:
            print("  VERDICT:", "PASS" if sum(pnl) > 0 and pf > 1 else "FAIL")
        else:
            print(f"  interim only: verdict after {VERDICT_AFTER[ex].date()}")


if __name__ == "__main__":
    main()
