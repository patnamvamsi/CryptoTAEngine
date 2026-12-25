"""Pre-registered holdout (README.md): momentum_20 on MNQ, 2026-01-01 to the last bar. No ledger write."""
import os, sys
from datetime import datetime
_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import numpy as np
import pandas as pd
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from market.bars import BarRequest, load_bars
from strategies.signals.registry import SIGNAL_REGISTRY
from validation.profiles import baseline_profile
from validation.runner import cost_for, run_params, stitch, summary
from validation.stats import profit_factor

START, END, CAPITAL = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-10-21"), 100_000.0
meta = SIGNAL_REGISTRY["momentum_20"]
bars = load_bars(BarRequest("us_futures", "MNQ", "1d", datetime(2025, 6, 1), END.to_pydatetime()),
                 SharedTimescaleProvider())
cost = cost_for("us_futures", baseline_profile(), meta.long_only)
r = run_params(meta, bars, {"lookback_days": 20}, "us_futures", "1d", START, END, cost, CAPITAL)
s = summary(stitch([r], CAPITAL), "us_futures")
pnl = [t.net_pnl for t in r.trades]
span = bars[(bars.index >= START) & (bars.index < END)]
print("bars", len(span), span.index[0], "->", span.index[-1])
print("params", r.params, "cost", cost.key)
print(f"net P&L ${r.final - r.initial:,.0f}  return {r.final / r.initial - 1:.2%}  sharpe {s['sharpe']:.2f}  "
      f"max DD {s['mdd']:.2%}  exposure {s.get('exposure', float('nan')):.2f}")
print(f"trades {len(pnl)}  winners {sum(p > 0 for p in pnl)}  net PF {profit_factor(np.array([t.ret for t in r.trades])):.2f}")
for t in r.trades:
    print(f"  {t.entry_ts:%Y-%m-%d} -> {t.exit_ts:%Y-%m-%d}  qty {t.qty:g}  net ${t.net_pnl:,.0f}  ret {t.ret:.2%}  costs ${t.slippage_cost + t.commission:,.0f}")
c0, c1 = float(span["close"].iloc[0]), float(span["close"].iloc[-1])
print(f"MNQ hold (adjusted closes): {c1 / c0 - 1:.2%}; one contract ${(c1 - c0) * 2:,.0f}")
print("trade P&L sum", round(sum(pnl)), "dollar PF", round(sum(p for p in pnl if p > 0) / -sum(p for p in pnl if p < 0), 3), "diagnostics", {k: v for k, v in (r.diagnostics or {}).items() if not isinstance(v, (dict, list))})
print("PASS" if (r.final - r.initial) > 0 and profit_factor(np.array([t.ret for t in r.trades])) > 1 else "FAIL")
