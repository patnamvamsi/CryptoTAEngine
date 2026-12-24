"""The gate battery and the verdict. Thresholds come from the profile only."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, skew

from execution_sim.costs import CostProfile
from data.us_options import COST_STRESS, US_OPTIONS
from validation.benchmark import BenchResult
from validation.profiles import ALL_GATES, Profile, trade_floor
from validation.regime import RegimeStats
from validation.schemas import GateRecord, GateStatus, Verdict
from validation.stats import InsufficientSample, daily_sharpe, deflated_sharpe, profit_factor, var_cvar

DAYS_PER_YEAR = 365.25


@dataclass
class GateContext:
    """Everything the gates read, assembled by the pipeline. Missing parts give NA."""

    strategy: str
    exchange: str
    timeframe: str
    dof_used: int
    initial: float
    cost: CostProfile
    daily: Optional[pd.Series] = None            # gate series
    trades: Optional[list] = None                # gate-series trades
    windows: Optional[List[dict]] = None         # is_days, oos_days, is_net_return, oos_net_return, is_trades
    bench: Optional[BenchResult] = None
    bootstrap: Optional[dict] = None
    timescale: Optional[Dict[str, dict]] = None  # frame -> sharpe, mdd, trades | error
    regime: Optional[RegimeStats] = None
    trials: Optional[dict] = None                # N, sharpes, notes, na_reason
    causality_failure: Optional[str] = "causality not checked"
    survivorship: Optional[str] = None
    ledger_rows: int = 0
    sizing: Optional[dict] = None
    errors: Dict[str, str] = field(default_factory=dict)   # gate -> why it could not be computed


class _Missing(Exception):
    pass


def _need(value, what: str):
    if value is None:
        raise _Missing(f"{what} not available")
    return value


def _rets(ctx) -> np.ndarray:
    return np.array([t.ret for t in _need(ctx.trades, "gate-series trades")], dtype="float64")


def _result(passed, metric, actual, threshold, detail):
    status = GateStatus.PASS if passed else GateStatus.FAIL
    return status, metric, actual, threshold, detail


def _number(value) -> Optional[float]:
    return None if value is None else float(value)


def _dof(ctx, profile):
    windows = _need(ctx.windows or None, "walk-forward windows")
    factor = 4 if profile.get("dof.sample_basis") == "ohlc" else 1
    ratio = max(ctx.dof_used / (factor * w["is_days"]) for w in windows)
    limit = profile.get("dof.max_ratio")
    return _result(ratio < limit, "dof_ratio", ratio, limit,
                   f"dof_used={ctx.dof_used}, basis={profile.get('dof.sample_basis')}, "
                   f"shortest IS={min(w['is_days'] for w in windows)} days")


def _multiple_testing(ctx, profile):
    trials = _need(ctx.trials, "trial Sharpe ratios")
    if trials.get("na_reason"):
        raise _Missing(trials["na_reason"])
    daily = np.asarray(_need(ctx.daily, "gate series"), dtype="float64")
    sr_hat, T = daily_sharpe(daily), len(daily)
    flat = T < 2 or np.ptp(daily) == 0
    g3 = math.nan if flat else float(skew(daily))
    g4 = math.nan if flat else float(kurtosis(daily, fisher=False))
    # Clustered count (owner decision 2026-12-20): N = effective trials, variance across
    # cluster Sharpes. Summaries without clusters fall back to every trial.
    clustered = trials.get("cluster_sharpes") is not None
    sharpes = np.asarray(trials["cluster_sharpes"] if clustered else trials["sharpes"], dtype="float64")
    variance = trials.get("trial_variance") if clustered else None
    S0, dsr = deflated_sharpe(sr_hat, T, g3, g4, sharpes, n_trials=trials["N"], variance=variance)
    limit = profile.get("dsr.min")
    detail = (f"N={trials['N']}" + (f" effective (clusters at rho>={trials['cluster_corr_min']} of "
                                     f"{trials.get('N_raw', trials['N'])} trials)" if clustered else "")
              + f", var_trial={(variance if variance is not None else sharpes.var(ddof=0)):.8g}"
              + (f" ({trials.get('variance_source')})" if variance is not None else "")
              + f", S0={S0:.8g}, sr_hat={sr_hat:.8g}, T={T}")
    if trials.get("notes"):
        detail += f"; {len(trials['notes'])} trials could not be re-run"
    return _result(dsr >= limit, "dsr", dsr, limit, detail)


WFE_UNSTABLE_IS_RATE = 0.01  # annual; below this the WFE ratio is flagged, not failed


def walk_forward_efficiency(windows) -> tuple:
    """(wfe or None, pooled IS net return)."""
    is_ret = sum(w["is_net_return"] for w in windows)
    if not is_ret > 0:
        return None, is_ret
    is_rate = is_ret / (sum(w["is_days"] for w in windows) / DAYS_PER_YEAR)
    oos_rate = sum(w["oos_net_return"] for w in windows) / (sum(w["oos_days"] for w in windows) / DAYS_PER_YEAR)
    return oos_rate / is_rate, is_ret


def expected_oos_trades(windows) -> float:
    """OOS trades at the rate seen in sample (DEC-03)."""
    return sum(w["is_trades"] / w["is_days"] * w["oos_days"] for w in windows)


def _wfa(ctx, profile):
    windows = _need(ctx.windows or None, "walk-forward windows")
    rets = _rets(ctx)
    wfe, is_ret = walk_forward_efficiency(windows)
    pf, n = profit_factor(rets), len(rets)
    expected = expected_oos_trades(windows)
    floor, source = trade_floor(profile.get("wfa.trade_floor"), ctx.timeframe)
    floor_note = "" if source == ctx.timeframe else f" ({source} floor; none set for {ctx.timeframe})"
    fraction = profile.get("wfa.expected_trade_fraction")
    checks = [
        (f"pooled IS return {is_ret:.4f} > 0", is_ret > 0),
        (f"WFE {'undefined' if wfe is None else f'{wfe:.4f}'} >= {profile.get('wfa.wfe_min')}",
         wfe is not None and wfe >= profile.get("wfa.wfe_min")),
        (f"OOS profit factor {pf:.4f} > {profile.get('wfa.oos_pf_min')}", pf > profile.get("wfa.oos_pf_min")),
        (f"OOS trades {n} >= {floor}{floor_note}", n >= floor),
        (f"OOS trades {n} >= {fraction} x expected {expected:.2f}", n >= fraction * expected),
    ]
    detail = "; ".join(f"{text}: {'ok' if ok else 'FAIL'}" for text, ok in checks)
    is_rate = is_ret / (sum(w["is_days"] for w in windows) / DAYS_PER_YEAR)
    if wfe is not None and is_rate < WFE_UNSTABLE_IS_RATE:
        detail += (f"; WARNING: WFE unstable, pooled IS annual rate {is_rate:.4%} is below "
                   f"{WFE_UNSTABLE_IS_RATE:.0%} (flag only; no minimum IS return is set)")
    return _result(all(ok for _, ok in checks), "wfe", wfe, profile.get("wfa.wfe_min"), detail)


def _bench(ctx) -> BenchResult:
    bench = _need(ctx.bench, "benchmark")
    if bench.na_reason:
        raise _Missing(bench.na_reason)
    return bench


def _benchmark(ctx, profile):
    b, limit = _bench(ctx), profile.get("benchmark.alpha_min")
    floor = profile.get("benchmark.ir_report_floor")
    return _result(b.alpha_ann > limit, "alpha_ann", b.alpha_ann, limit,
                   f"beta={b.beta:.4f}, ir_ann={b.ir_ann:.4f} (reported floor {floor}), t={b.t_alpha:.4f}")


def _benchmark_significance(ctx, profile):
    b, limit = _bench(ctx), profile.get("benchmark.t_min")
    return _result(b.t_alpha >= limit, "t_alpha", b.t_alpha, limit, f"ir_ann={b.ir_ann:.4f}, T={b.n_days}")


def _montecarlo(ctx, profile):
    boot = _need(ctx.bootstrap, "block bootstrap")
    if boot["n_iter"] < profile.get("mc.n_iter"):
        raise ValueError(f"bootstrap used {boot['n_iter']} iterations; profile requires {profile.get('mc.n_iter')}")
    limit = profile.get("mc.pnl_p05_min") * boot["initial"]
    return _result(boot["pnl_p05"] > limit, "pnl_p05", boot["pnl_p05"], limit,
                   f"block={boot['block_len']} days, n_iter={boot['n_iter']}, seed={boot['seed']}, "
                   f"prob_profit={boot['prob_profit']:.4f}")


def _frames(ctx, profile) -> Dict[str, dict]:
    results = _need(ctx.timescale, "timescale results")
    out = {}
    for frame in profile.get("timescale.frames"):
        row = results.get(frame)
        if row is None or row.get("error"):
            raise _Missing(f"frame {frame} could not run: {(row or {}).get('error', 'no result')}")
        out[frame] = row
    return out


def _timescale(ctx, profile):
    frames = _frames(ctx, profile)
    positive = sum(1 for row in frames.values() if row["sharpe"] > 0)
    limit = profile.get("timescale.min_positive")
    detail = ", ".join(f"{k}: sharpe={v['sharpe']:.3f}" for k, v in frames.items())
    return _result(positive >= limit, "positive_frames", float(positive), float(limit), detail)


def _timescale_consistency(ctx, profile):
    frames = _frames(ctx, profile)
    floors, limit = profile.get("wfa.trade_floor"), profile.get("timescale.mdd_ratio_max")
    mdds = [row["mdd"] for row in frames.values()]
    ratio = max(mdds) / min(mdds) if min(mdds) > 0 else None
    positive = all(row["sharpe"] > 0 for row in frames.values())
    short = [k for k, row in frames.items() if row["trades"] < trade_floor(floors, k)[0]]
    passed = positive and ratio is not None and ratio <= limit and not short
    detail = (f"all positive: {positive}; mdd ratio: {'undefined' if ratio is None else f'{ratio:.3f}'}; "
              f"below trade floor: {short or 'none'}")
    return _result(passed, "mdd_ratio", ratio, limit, detail)


def _regime(ctx, profile):
    s = _need(ctx.regime, "regime split")
    if s.na_reason:
        raise _Missing(s.na_reason)
    minimum = profile.get("regime.min_trades_1d" if ctx.timeframe == "1d" else "regime.min_trades")
    sides = {"bull": (s.bull_days, s.bull_trades, s.bull_pf), "bear": (s.bear_days, s.bear_trades, s.bear_pf)}
    failures = []
    if profile.get("regime.require_both"):
        failures += [f"no {name} days" for name, (days, _, _) in sides.items() if days == 0]
    present = {name: v for name, v in sides.items() if v[0] > 0}
    failures += [f"{name} trades {v[1]} < {minimum}" for name, v in present.items() if v[1] < minimum]
    pfs = [v[2] for v in present.values()]
    if not pfs or not max(pfs) > profile.get("regime.pf_best_min"):
        failures.append(f"best regime PF not above {profile.get('regime.pf_best_min')}")
    if pfs and min(pfs) < profile.get("regime.pf_worst_min"):
        failures.append(f"worst regime PF below {profile.get('regime.pf_worst_min')}")
    detail = (f"bull: {s.bull_days} days, {s.bull_trades} trades, PF {_fmt(s.bull_pf)}; "
              f"bear: {s.bear_days} days, {s.bear_trades} trades, PF {_fmt(s.bear_pf)}; "
              f"failures: {failures or 'none'}")
    return _result(not failures, "worst_regime_pf", _number(min(pfs) if pfs else None),
                   profile.get("regime.pf_worst_min"), detail)


def _fmt(value) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _single_trade(ctx, profile):
    rets = _rets(ctx)
    total = float(rets.sum())
    share = float(rets.max() / total) if total > 0 else None
    limit = profile.get("single_trade.max_share")
    return _result(share is not None and share < limit, "max_trade_share", share, limit,
                   f"sum of trade returns {total:.4f}, {len(rets)} trades")


def _costs(ctx, profile):
    trades = _need(ctx.trades, "gate-series trades")
    rets = _rets(ctx)
    gains = sum(t.gross_ret for t in trades if t.gross_ret > 0)
    share = float(sum(t.cost_ret for t in trades) / gains) if gains > 0 else None
    charged = ctx.cost.charged
    pf = profit_factor(rets)
    limit = profile.get("costs.max_cost_share")
    passed = charged and share is not None and share < limit and pf > profile.get("costs.pf_min")
    stress = ""
    if ctx.exchange == US_OPTIONS:
        pf_x = profit_factor(rets - (COST_STRESS - 1) * np.array([t.cost_ret for t in trades]))
        passed = passed and pf_x > profile.get("costs.pf_min")
        stress = f"; net PF at costs x{COST_STRESS:g}: {pf_x:.4f}"
    basis = (f"per-contract costs x{ctx.cost.contract_cost_scale:g}" if ctx.cost.per_contract else
             f"commission {ctx.cost.commission_bps:g} bps, slippage {ctx.cost.slippage_bps:g} bps")
    detail = (f"{ctx.cost.key}: {basis}; "
              f"charged: {charged}; net PF {pf:.4f} (> {profile.get('costs.pf_min')})" + stress
              + ("" if gains > 0 else "; no trade with a gross profit"))
    return _result(passed, "cost_share", share, limit, detail)


def _biases(ctx, profile):
    problems = []
    if ctx.causality_failure:
        problems.append(ctx.causality_failure)
    if not ctx.survivorship:
        problems.append("no survivorship disclosure")
    if ctx.ledger_rows < 1:
        problems.append("no trial ledger rows for the symbol")
    return _result(not problems, "bias_checks_failed", float(len(problems)), 0.0,
                   "; ".join(problems) or f"causality passed, survivorship disclosed, {ctx.ledger_rows} ledger rows")


def _trade_sample(ctx, profile):
    n, limit = len(_rets(ctx)), profile.get("trade_sample.min")
    return _result(n >= limit, "oos_trades", float(n), float(limit), f"{n} out-of-sample trades")


def _pbo(ctx, profile):
    raise _Missing("not implemented in v1")


def _tail(ctx, profile):
    daily = np.asarray(_need(ctx.daily, "gate series"), dtype="float64")
    if not len(daily):
        raise _Missing("gate series is empty")
    var95, cvar95 = var_cvar(daily, 0.95)
    var99, cvar99 = var_cvar(daily, 0.99)
    passed = all(math.isfinite(v) for v in (var95, var99, cvar95, cvar99)) and cvar99 <= cvar95
    return _result(passed, "cvar_99", cvar99, cvar95,
                   f"var_95={var95:.5f}, var_99={var99:.5f}, cvar_95={cvar95:.5f}, cvar_99={cvar99:.5f}")


def _sizing(ctx, profile):
    s = _need(ctx.sizing, "sizing")
    cap = profile.get("sizing.leverage_cap")
    passed = 0 < s["f"] <= cap and s["qty"] > 0
    return _result(passed, "position_fraction", s["f"], cap,
                   f"binding={s['binding']}, qty={s['qty']:.8g}, kill_line={s['kill_line']:.4f}")


# gate -> (function, firm rule, display name, source)
GATES: Dict[str, tuple] = {
    "dof": (_dof, "F-04", "Degrees of freedom", "Pardo Ch.13"),
    "multiple_testing": (_multiple_testing, "F-04/F-09/F-10", "Deflated Sharpe (multiple-testing corrected)",
                         "Bailey & Lopez de Prado 2014 (external); Pardo Ch.13"),
    "wfa": (_wfa, "F-05/F-09/F-17", "Walk-forward", "Pardo Ch.11"),
    "benchmark": (_benchmark, "F-01/F-09", "Value beyond beta-matched buy and hold", ""),
    "montecarlo": (_montecarlo, "F-07/F-09", "Edge survives block bootstrap", ""),
    "timescale": (_timescale, "F-06", "Works on more than one timescale", ""),
    "regime": (_regime, "F-08", "Works in bull and bear regimes", ""),
    "single_trade": (_single_trade, "F-09", "No dependence on one big win", ""),
    "costs": (_costs, "F-11/F-17", "Survives costs", ""),
    "biases": (_biases, "F-10", "Bias checks", ""),
    "benchmark_significance": (_benchmark_significance, "F-09", "Excess return t-statistic", ""),
    "timescale_consistency": (_timescale_consistency, "F-06", "Consistent across timescales", ""),
    "trade_sample": (_trade_sample, "F-09", "Trade sample size", "Pardo Ch.6/10"),
    "pbo": (_pbo, "F-09", "Probability of backtest overfitting", "Bailey et al. 2015 (external)"),
    "tail": (_tail, "F-16", "Tail risk reported", ""),
    "sizing": (_sizing, "F-12/F-13", "Position size", ""),
}


def evaluate_gate(name: str, ctx: GateContext, profile: Profile) -> GateRecord:
    function, rule, title, book = GATES[name]
    hard = name in profile.get("gates.hard")
    base = dict(gate=name, rule=rule, hard=hard, name=title, book_ref=book)

    def unavailable(reason):
        return GateRecord(status=GateStatus.NA, metric="", actual=None, threshold=None, detail=reason,
                          na_reason=reason, **base)

    if name in ctx.errors:
        return unavailable(ctx.errors[name])
    try:
        status, metric, actual, threshold, detail = function(ctx, profile)
    except (_Missing, InsufficientSample) as exc:
        return unavailable(str(exc))
    return GateRecord(status=status, metric=metric, actual=_number(actual), threshold=_number(threshold),
                      detail=detail, **base)


def evaluate_all(ctx: GateContext, profile: Profile, names=None) -> List[GateRecord]:
    out = []
    for name in names or ALL_GATES:
        try:
            out.append(evaluate_gate(name, ctx, profile))
        except Exception as exc:  # one broken gate must not hide the others
            ctx.errors[name] = f"{type(exc).__name__}: {exc}"
            out.append(evaluate_gate(name, ctx, profile))
    return out


def derive_verdict(records, run_class: str) -> tuple:
    """(Verdict, reason). A pure function of the gate records and run class."""
    hard_fail = [r.gate for r in records if r.hard and r.status == GateStatus.FAIL]
    if hard_fail:
        return Verdict.rejected, f"hard gate failed: {', '.join(hard_fail)}"
    review = [r.gate for r in records
              if (not r.hard and r.status == GateStatus.FAIL) or (r.hard and r.status == GateStatus.NA)]
    if review:
        return Verdict.needs_review, f"review: {', '.join(review)}"
    missing = {r.gate for r in records} ^ set(ALL_GATES)
    if missing:
        return Verdict.needs_review, f"incomplete gate list: {', '.join(sorted(missing))}"
    if run_class == "exploratory":
        return Verdict.needs_review, "exploratory profile"
    return Verdict.approved, None
