"""Rolling walk-forward: optimise in sample, run the winner out of sample, stitch."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional

import pandas as pd

from market.daily import day_labels, period_edge

from backtesting.serialize import jsonable
from strategies.signals.registry import StrategyMeta, grid
from validation.gates import expected_oos_trades, walk_forward_efficiency
from validation.profiles import Profile
from validation.runner import DEFAULT_CAPITAL, Stitched, cost_for, run_params, series_index, sharpe_of, stitch
from validation.stats import profit_factor
from validation.windows import Window, require_windows


@dataclass
class WfaResult:
    preset: str
    windows: List[dict]
    candidate_params: dict
    param_stability: dict
    variants_tested: int
    gate: Stitched                       # stitched out-of-sample result
    mode: str = "rolling"
    wfe: Optional[float] = None
    oos_trades_total: int = 0
    expected_trades: float = 0.0
    timing_probe: Optional[dict] = None
    oos_results: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return jsonable({
            "mode": self.mode, "preset": self.preset, "windows": self.windows, "wfe": self.wfe,
            "oos_trades_total": self.oos_trades_total, "expected_trades": self.expected_trades,
            "variants_tested": self.variants_tested, "candidate_params": self.candidate_params,
            "param_stability": self.param_stability, "timing_probe": self.timing_probe,
        })


def _key(params: dict) -> tuple:
    return tuple(sorted(params.items()))


def _default_params(meta: StrategyMeta) -> dict:
    return {p.name: p.kind(p.default) for p in meta.params}


def optimise(meta, combos, bars, start, end, exchange, timeframe, cost, initial, engine, on_trial,
             intrabar=None, funding=None):
    """(params, result, sharpe, no_trades). Ties go to the first combination in grid order."""
    best = None
    traded = False
    for params in combos:
        result = run_params(meta, bars, params, exchange, timeframe, start, end, cost, initial, engine,
                            intrabar, funding)
        score = sharpe_of(result, exchange)
        on_trial(params, score)
        traded = traded or bool(result.trades)
        if best is None or score > best[2]:
            best = (params, result, score)
    if not traded:
        params = _default_params(meta)
        result = run_params(meta, bars, params, exchange, timeframe, start, end, cost, initial, engine,
                            intrabar, funding)
        return params, result, 0.0, True
    return (*best, False)


def walk_forward(meta: StrategyMeta, bars: pd.DataFrame, windows: List[Window], exchange: str, timeframe: str,
                 profile: Profile, ledger_cb: Optional[Callable] = None, engine: str = "backtrader",
                 initial: float = DEFAULT_CAPITAL, intrabar=None, funding=None) -> WfaResult:
    require_windows(windows)
    combos = grid(meta)
    cap = profile.get("wfa.grid_cap")
    if len(combos) > cap:
        raise ValueError(f"{meta.id}: grid of {len(combos)} exceeds the profile cap of {cap}")
    cost = cost_for(exchange, profile, meta.long_only)
    seen = set()

    def on_trial(params, score):
        if _key(params) not in seen:
            seen.add(_key(params))
            if ledger_cb:
                ledger_cb(params, context="wfa_is", sharpe=score)

    records, oos_results = [], []
    for window in windows:
        params, in_sample, is_score, no_trades = optimise(
            meta, combos, bars, window.is_start, window.is_end, exchange, timeframe, cost, initial, engine,
            on_trial, intrabar, funding)
        out = run_params(meta, bars, params, exchange, timeframe, window.oos_start, window.oos_end, cost,
                         initial, engine, intrabar, funding)
        oos_results.append(out)
        records.append({
            "is_start": window.is_start, "is_end": window.is_end,
            "oos_start": window.oos_start, "oos_end": window.oos_end,
            "is_days": window.is_days, "oos_days": window.oos_days, "params": dict(params),
            "is_sharpe": is_score, "oos_sharpe": sharpe_of(out, exchange),
            "is_net_return": in_sample.final / in_sample.initial - 1.0,
            "oos_net_return": out.final / out.initial - 1.0,
            "is_pf": profit_factor([t.ret for t in in_sample.trades]),
            "oos_pf": profit_factor([t.ret for t in out.trades]),
            "is_trades": len(in_sample.trades), "oos_trades": len(out.trades),
            "flags": ["no_is_trades"] if no_trades else [],
        })

    gate = stitch(oos_results, initial)
    index = series_index(bars)
    inside = index[(index >= period_edge(windows[0].oos_start, exchange)) & (index < period_edge(windows[-1].oos_end, exchange))]
    days = day_labels(inside, exchange).unique()
    if not gate.daily.index.equals(pd.DatetimeIndex(days)):
        raise ValueError("stitched series does not match the days present in the bars")

    # One more optimisation on the latest in-sample span: the candidate, never part of the gate series.
    last = windows[-1]
    span_months = pd.DateOffset(months=_months(last.is_start, last.is_end))
    candidate, _, _, _ = optimise(meta, combos, bars, last.oos_end - span_months, last.oos_end, exchange,
                                  timeframe, cost, initial, engine, on_trial, intrabar, funding)

    names = [p.name for p in meta.params]
    stability = {n: {"n_distinct": len({r["params"][n] for r in records}),
                     "bests": [r["params"][n] for r in records]} for n in names}
    return WfaResult(
        preset=f"IS {_months(last.is_start, last.is_end)}m / OOS {_months(last.oos_start, last.oos_end)}m",
        windows=records, candidate_params=dict(candidate), param_stability=stability,
        variants_tested=len(seen), gate=gate, wfe=walk_forward_efficiency(records)[0],
        oos_trades_total=len(gate.trades), expected_trades=expected_oos_trades(records),
        oos_results=oos_results,
    )


def _months(start: pd.Timestamp, end: pd.Timestamp) -> int:
    return (end.year - start.year) * 12 + end.month - start.month
