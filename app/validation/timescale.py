"""The base-timeframe window parameters, unchanged, on other bar sizes."""
from __future__ import annotations

from typing import Callable, Dict

from celery.exceptions import SoftTimeLimitExceeded

from strategies.signals.registry import StrategyMeta
from validation.profiles import Profile, trade_floor
from validation.runner import DEFAULT_CAPITAL, cost_for, run_params, sharpe_of, stitch, summary, warmup_delta
from validation.wfa import WfaResult


def run_timescales(meta: StrategyMeta, wfa: WfaResult, load: Callable, exchange: str, timeframe: str,
                   profile: Profile, ledger_cb=None, engine: str = "backtrader",
                   initial: float = DEFAULT_CAPITAL, intrabar=None, funding=None) -> Dict[str, dict]:
    """load(frame, start, end) -> bars. A frame that cannot run reports an error."""
    cost = cost_for(exchange, profile, meta.long_only)
    floors = profile.get("wfa.trade_floor")
    first, last = wfa.windows[0]["oos_start"], wfa.windows[-1]["oos_end"]
    out = {}
    for frame in profile.get("timescale.frames"):
        try:
            if frame == timeframe:
                row = summary(wfa.gate, exchange)
            elif meta.window_unit == "bars":
                # file 14: parameters are bars of one timeframe; NA unless day-equivalents are pre-registered
                row = {"error": f"{meta.id} is defined in bars of {timeframe}; no day-equivalents pre-registered"}
                out[frame] = row
                continue
            else:
                bars = load(frame, first - warmup_delta(meta, exchange), last)
                results, scores = [], []
                for window in wfa.windows:
                    result = run_params(meta, bars, window["params"], exchange, frame, window["oos_start"],
                                        window["oos_end"], cost, initial, engine, intrabar, funding)
                    results.append(result)
                    scores.append((window["params"], sharpe_of(result, exchange)))
                row = summary(stitch(results, initial), exchange)
                if ledger_cb:
                    for params, score in scores:
                        ledger_cb(params, context="base_run", sharpe=score, timeframe=frame)
            row["floor_met"] = row["trades"] >= trade_floor(floors, frame)[0]
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:
            row = {"error": f"{type(exc).__name__}: {exc}"}
        out[frame] = row
    return out
