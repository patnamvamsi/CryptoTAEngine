"""One validation run: preflight, walk-forward, statistics, gates, sizing, verdict."""
from __future__ import annotations

import logging
import math
import os
import subprocess
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pandas as pd
from celery.exceptions import SoftTimeLimitExceeded

from backtesting.serialize import jsonable
from core.config import settings
from data import us_market, us_futures, us_options
from data.providers import index_provider
from execution_sim.order_sim import Intrabar
from market.bars import BarRequest, load_bars
from market.daily import to_daily
from market.timebase import PERIODS_PER_YEAR, bars_per_day
from strategies.signals.registry import SIGNAL_REGISTRY, grid, is_multi, order_level
from strategies.signals.statarb import legs_from_symbol
from validation import disclosures
from validation.benchmark import benchmark_vs_buyhold, buy_and_hold, correlation, with_interest, zero_benchmark
from validation.gates import GateContext, derive_verdict, evaluate_all
from validation.ledger import count_trials, record_trial
from validation.manifest import causality_status
from validation.montecarlo import block_bootstrap, block_len, shuffle_mdd
from validation.profiles import ALL_GATES, get_profile
from validation.regime import SMA_DAYS, split_by_regime
from validation.runner import cost_for, run_params, sharpe_of, stitch, summary, warmup_delta
from validation.schemas import to_jsonable
from validation.sizing import size_position
from validation.stats import annualised_sharpe, daily_sharpe
from validation.store import TrialLedger, ValidationRun
from validation.timescale import run_timescales
from validation.trials import all_symbol_series, trial_sharpes, trials_summary
from validation.wfa import walk_forward
from validation.windows import build_windows, is_months, require_windows

logger = logging.getLogger(__name__)

NSE_REGIME_INDEX = "Nifty 50"
US_REGIME_SYMBOL = "SPY"      # regime labels for us_equity runs (broad market; never traded here)
BREAKOUT = "donchian_breakout"
INTRABAR_FRAME = "1m"
REGIME_SYMBOL = {"binance": "BTCUSDT"}     # regime labels of multi-series runs (file 15 §4)
_STAGES_BY_KIND = {
    "wfa": (),
    "montecarlo": ("montecarlo",),
    "timescale": ("base_reference", "timescale"),
    "gates": ("base_reference", "timescale", "trials", "statistics", "gates"),
    "full": ("base_reference", "timescale", "trials", "statistics", "gates", "sizing", "verdict"),
}


class PreflightError(Exception):
    pass


def code_sha() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent,
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return os.environ.get("CODE_SHA") or settings.CODE_SHA or "unknown"


class _Run:
    """State shared by the stages of one run."""

    def __init__(self, session, row, provider, engine, progress):
        self.session, self.row, self.provider, self.engine, self.progress = session, row, provider, engine, progress
        self.timings = {}
        self.errors = {}          # gate -> reason
        self.notes = []
        request = row.request
        self.symbol, self.exchange, self.timeframe = row.symbol, row.exchange, row.timeframe
        self.capital = float(request.get("initial_capital", 10_000.0))
        self.start = pd.Timestamp(request["start"])
        self.end = pd.Timestamp(request["end"]) + pd.Timedelta(days=1)   # end date is inclusive
        self.parameters = request.get("parameters") or None
        self.profile = self.meta = self.cost = self.windows = self.bars = None
        self.intrabar = None      # 1m bars replayed by the order-level simulator (Intrabar)
        # two-leg strategies: symbol "A|B"; series = {leg: bars}; bars = the first leg
        self.legs = legs_from_symbol(self.symbol) if "|" in self.symbol else None
        self.series = None
        self.funding = None       # {leg: stored funding rates} for two-leg runs (D-05)
        self.wfa = None
        self.timescale = self.trials = self.bench = self.bootstrap = self.shuffle = None
        self.regime = self.sizing = None
        # us_options: what each underlying position is traded as (data/us_options.py); part of
        # every trial's parameters
        self.plan = (us_options.OptionsPlan.from_dict(request.get("options"))
                     if us_options.is_options(self.exchange) else None)

    # -- helpers
    def write(self, **fields):
        for key, value in fields.items():
            setattr(self.row, key, value)
        self.session.commit()

    @contextmanager
    def stage(self, name: str, gates=()):
        """Time and log a stage. With gates listed, a failure marks them NA and the run goes on."""
        began = time.time()
        self.write(stage=name, stage_note=None)
        if self.progress:
            self.progress(name, None)
        status = "ok"
        try:
            yield
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:
            status = "error"
            self.session.rollback()
            if gates is None:
                raise
            reason = f"{name}: {type(exc).__name__}: {exc}"
            logger.error("validation %s stage %s failed: %s", self.row.id, name, traceback.format_exc())
            self.notes.append(reason)
            for gate in gates:
                self.errors[gate] = reason
        finally:
            ms = int((time.time() - began) * 1000)
            self.timings[name] = self.timings.get(name, 0) + ms
            logger.info("validation stage", extra={"event": "validation.stage", "validation_id": self.row.id,
                                                   "stage": name, "ms": ms, "status": status})

    def load(self, timeframe: str, start, end, symbol: str = None) -> pd.DataFrame:
        symbol = symbol or (self.legs[0] if self.legs else self.symbol)
        bars = load_bars(BarRequest(self.exchange, symbol, timeframe, pd.Timestamp(start).to_pydatetime(),
                                    pd.Timestamp(end).to_pydatetime()), self.provider)
        return us_options.attach_plan(bars, self.plan) if self.plan is not None else bars

    def load_series(self, timeframe: str, start, end):
        """What the strategy runs on: one frame, or {leg: frame} in leg order."""
        if self.legs:
            return {leg: self.load(timeframe, start, end, leg) for leg in self.legs}
        return self.load(timeframe, start, end)

    def ledger(self, strategy: str, symbol: str = None):
        def write(params, context, sharpe=None, timeframe=None):
            if self.plan is not None:
                params = {**dict(params or {}), **self.plan.as_params()}
            record_trial(self.session, strategy=strategy, symbol=symbol or self.symbol, exchange=self.exchange,
                         timeframe=timeframe or self.timeframe, params=params, context=context,
                         sharpe_net=sharpe, validation_id=self.row.id)
        return write


def _preflight(run: _Run):
    row = run.row
    run.meta = SIGNAL_REGISTRY.get(row.strategy)
    if run.meta is None:
        raise PreflightError(f"unknown_strategy: {row.strategy}")
    run.profile = get_profile(run.session, row.profile_id)
    if run.profile is None:
        raise PreflightError(f"unknown_profile: {row.profile_id}")
    bars_per_day(run.exchange, run.timeframe)
    if is_multi(run.meta) != bool(run.legs):
        raise PreflightError(f"{run.meta.id} needs symbol " + ("'A|B'" if is_multi(run.meta) else "of one series")
                             + f", got {run.symbol}")
    run.cost = cost_for(run.exchange, run.profile, run.meta.long_only)
    warmup = warmup_delta(run.meta, run.exchange)
    run.windows = require_windows(build_windows(
        run.start, run.end, is_months(run.meta.dof_used, run.profile), run.profile.get("wfa.oos_months"),
        warmup.days))
    needed = run.windows[0].is_start - warmup
    for symbol in run.legs or (run.symbol,):
        report = run.provider.assess_coverage(run.exchange, symbol, needed.to_pydatetime(), run.end.to_pydatetime())
        if not report.ok:
            raise PreflightError(f"coverage: {report.reason} ({report.coverage:.4f} of {report.table_name})")
    run.series = run.load_series(run.timeframe, needed, run.end)
    run.bars = run.series[run.legs[0]] if run.legs else run.series
    if us_market.is_us(run.exchange):
        daily = run.bars if run.timeframe == "1d" else run.load("1d", needed, run.end)
        splits = us_market.probable_splits(daily)
        if splits:
            listed = ", ".join(f"{s['date']} {s['kind']} ~{s['ratio']:g}:1" for s in splits[:5])
            raise PreflightError(f"unadjusted_corporate_action: the window contains probable splits with no "
                                 f"recorded corporate action ({listed}); refresh US corporate actions in the "
                                 f"market-data service or choose a window without them")
    if us_futures.is_futures(run.exchange):
        terms = run.bars.attrs.get("futures")
        if terms is None:
            raise PreflightError("us_futures bars carry no contract terms; load them through the market-data provider")
        notional = float(run.bars["close"].max()) * terms.spec.multiplier
        if run.capital * terms.leverage < notional:
            raise PreflightError(
                f"capital: one {terms.spec.symbol} contract is up to ${notional:,.0f} of notional in this window, "
                f"more than capital x leverage (${run.capital * terms.leverage:,.0f}); raise initial capital "
                f"or use the micro contract (MES, MNQ)")
        if not terms.rates:
            run.notes.append("no US3M rates loaded in market-data (us_rates): no interest credited on collateral")
    fetch_funding = getattr(run.provider, "fetch_funding", None)
    if run.legs and fetch_funding is not None and run.exchange == "binance":
        run.funding = {leg: fetch_funding(leg, needed.to_pydatetime(), run.end.to_pydatetime())
                       for leg in run.legs}
    # futures daily bars open at 18:00 ET, not at a UTC midnight, so 1m replay windows would not
    # line up; ambiguous bars take the worst case there (counted in diagnostics)
    # options fill against their own prints; the underlying's intrabar path does not apply
    if us_options.is_options(run.exchange):
        terms = run.bars.attrs.get("options")
        if terms is None:
            raise PreflightError("us_options bars carry no options terms; load them through the market-data provider")
        if run.windows[0].is_start < pd.Timestamp(us_options.FIRST_DATE):
            raise PreflightError(f"coverage: option prints start {us_options.FIRST_DATE}; the first in-sample window "
                                 f"starts {run.windows[0].is_start.date()} - choose a later start")
        if terms.splits:
            raise PreflightError(f"us_options: {run.symbol} split in the window ({terms.splits[0]}); "
                                 "option strikes across splits are not mapped yet")
        if not terms.rates:
            run.notes.append("no US3M rates loaded in market-data (us_rates): no interest credited on cash")
    elif order_level(run.meta) and run.timeframe != INTRABAR_FRAME and not us_futures.is_futures(run.exchange):
        # Bars where a stop and a target (or an entry and its exit) could both have filled are
        # settled from the 1m path instead of the worst case. Coverage above is measured on 1m.
        run.intrabar = Intrabar(run.load(INTRABAR_FRAME, needed, run.end))

    first = run.windows[0]
    combos = grid(run.meta)
    began = time.time()
    run_params(run.meta, run.series, combos[0], run.exchange, run.timeframe, first.is_start, first.is_end,
               run.cost, run.capital, run.engine, run.intrabar, run.funding)
    t1 = time.time() - began
    known = count_trials(run.session, run.symbol) + len(combos)
    estimate = t1 * len(combos) * len(run.windows) * 2 + t1 * known
    probe = {"one_run_s": round(t1, 4), "combos": len(combos), "windows": len(run.windows),
             "estimate_s": round(estimate, 1)}
    ceiling = run.profile.get("wfa.runtime_ceiling_s")
    if estimate > ceiling:
        raise PreflightError(f"runtime: estimated {estimate:.0f}s exceeds the ceiling of {ceiling}s ({probe})")
    return probe


def _base_reference(run: _Run):
    first, span_end = run.windows[0], run.end
    result = run_params(run.meta, run.series, run.parameters, run.exchange, run.timeframe, first.is_start,
                        span_end, run.cost, run.capital, run.engine, run.intrabar, run.funding)
    run.ledger(run.meta.id)(result.params, context="base_run", sharpe=sharpe_of(result, run.exchange))
    reference = summary(stitch([result], run.capital), run.exchange)
    run.write(base_reference=jsonable({**reference, "params": result.params, "start": first.is_start,
                                       "end": span_end, "gated": False}))


def _timescale(run: _Run):
    run.timescale = run_timescales(run.meta, run.wfa, run.load_series, run.exchange, run.timeframe, run.profile,
                                   run.ledger(run.meta.id), run.engine, run.capital, run.intrabar,
                                   run.funding)
    run.write(timescale_result=jsonable(run.timescale))


def _trials(run: _Run):
    span = (run.windows[0].oos_start, run.windows[-1].oos_end)
    run.trials = trials_summary(*trial_sharpes(run.session, run.symbol, run.exchange, span, run.cost,
                                               run.provider, run.engine, run.intrabar,
                                               lambda long_only: cost_for(run.exchange, run.profile, long_only),
                                               run.funding),
                                  pooled=lambda: all_symbol_series(run.session))


def _span(run: _Run):
    return run.windows[0].oos_start, run.windows[-1].oos_end


def _multiple_testing_report(run: _Run, records):
    daily = run.wfa.gate.daily
    gate = next((r for r in records if r.gate == "multiple_testing"), None)
    dof = next((r for r in records if r.gate == "dof"), None)
    cross = run.session.query(TrialLedger).count()
    return jsonable({
        "N": run.trials["N"] if run.trials else None,
        "N_raw": run.trials.get("N_raw") if run.trials else None,
        "cluster_corr_min": run.trials.get("cluster_corr_min") if run.trials else None,
        "trial_variance": run.trials.get("trial_variance") if run.trials else None,
        "variance_source": run.trials.get("variance_source") if run.trials else None,
        "cluster_sizes": (sorted([run.trials["clusters"].count(c) for c in set(run.trials["clusters"])],
                                 reverse=True) if run.trials and run.trials.get("clusters") else None),
        "sharpes_measured": len(run.trials["sharpes"]) if run.trials else None,
        "notes": run.trials["notes"] if run.trials else None,
        "sr_hat": daily_sharpe(daily.to_numpy()), "T": len(daily),
        "dsr": gate.actual if gate else None, "detail": gate.detail if gate else None,
        "dof_ratio": dof.actual if dof else None, "pbo": None, "cross_symbol_trials": cross,
    })


def _benchmark(run: _Run):
    span = _span(run)
    daily_bars = to_daily(run.bars, run.exchange)
    ppy = PERIODS_PER_YEAR[run.exchange]
    if run.meta.market_neutral:
        result = zero_benchmark(run.wfa.gate.daily, run.wfa.gate.trades, ppy)
    else:
        hold = buy_and_hold(daily_bars, span, run.cost)
        if us_futures.is_futures(run.exchange):
            # F7: the roll-adjusted future held long at 1x notional, collateral earning T-bills
            hold = with_interest(hold, run.bars.attrs["futures"])
        result = benchmark_vs_buyhold(run.wfa.gate.daily, hold, run.wfa.gate.trades, ppy)
    other = SIGNAL_REGISTRY[BREAKOUT]
    first_leg = run.legs[0] if run.legs else run.symbol
    try:
        breakout = run_params(other, run.bars, None, run.exchange, run.timeframe, span[0], span[1],
                              cost_for(run.exchange, run.profile), run.capital, run.engine)
        corr = correlation(run.wfa.gate.daily, breakout.daily)
        # The comparison run is an evaluated combination like any other (on the first leg).
        run.ledger(BREAKOUT, first_leg)(breakout.params, context="base_run", sharpe=sharpe_of(breakout, run.exchange))
    except Exception as exc:
        corr = None
        run.notes.append(f"breakout correlation unavailable: {exc}")
    run.bench = type(result)(**{**result.__dict__, "corr_to_breakout": corr})
    run.write(benchmark_result=jsonable({**result.__dict__, "corr_to_breakout": corr}))


def _montecarlo(run: _Run):
    trades = run.wfa.gate.trades
    daily = run.wfa.gate.daily.to_numpy()
    iterations, seed = run.profile.get("mc.n_iter"), run.profile.get("mc.seed")
    bpd = bars_per_day(run.exchange, run.timeframe)
    block = block_len([t.bars_held / bpd for t in trades], len(daily))
    shuffle = shuffle_mdd([t.ret for t in trades], iterations, seed)
    bootstrap = block_bootstrap(daily, block, iterations, seed, run.capital)
    run.shuffle, run.bootstrap = shuffle, bootstrap
    run.write(montecarlo_result=jsonable({"shuffle": run.shuffle, "bootstrap": run.bootstrap}))


def _regime(run: _Run):
    span = _span(run)
    if run.exchange == "zerodha":
        reach = timedelta(days=SMA_DAYS * 2)
        closes = index_provider.fetch_index_daily(NSE_REGIME_INDEX, (span[0] - reach).date(), span[1].date())
    elif us_market.is_us(run.exchange):
        reach = timedelta(days=SMA_DAYS * 2)
        closes = run.load("1d", span[0] - reach, run.end, US_REGIME_SYMBOL)["close"]
    elif run.legs:
        regime_symbol = REGIME_SYMBOL.get(run.exchange, run.legs[0])
        source = run.series[regime_symbol] if regime_symbol in run.series else \
            run.load(run.timeframe, run.bars.index[0], run.end, regime_symbol)
        closes = to_daily(source)["close"]
    else:
        closes = to_daily(run.bars, run.exchange)["close"]
    run.regime = split_by_regime(closes, span, run.wfa.gate.trades, run.exchange)


def _context(run: _Run) -> GateContext:
    return GateContext(
        strategy=run.meta.id, exchange=run.exchange, timeframe=run.timeframe, dof_used=run.meta.dof_used,
        initial=run.capital, cost=run.cost, daily=run.wfa.gate.daily, trades=run.wfa.gate.trades,
        windows=run.wfa.windows, bench=run.bench, bootstrap=run.bootstrap, timescale=run.timescale,
        regime=run.regime, trials=run.trials, causality_failure=causality_status(run.meta.id),
        survivorship=disclosures.SURVIVORSHIP, ledger_rows=count_trials(run.session, run.symbol),
        sizing=run.sizing, errors=run.errors)


def _sizing(run: _Run):
    if run.shuffle is None:
        raise ValueError(run.errors.get("montecarlo", "no Monte Carlo drawdown"))
    trades = run.wfa.gate.trades
    terms = run.bars.attrs.get("futures") if us_futures.is_futures(run.exchange) else None
    price, multiplier = float(run.bars["close"].iloc[-1]), (terms.spec.multiplier if terms else 1.0)
    unit = None
    if us_options.is_options(run.exchange) and trades:
        # a structure's "price" is its max loss per contract (trade notional / contracts)
        price, unit = sum(t.notional for t in trades) / sum(t.qty for t in trades), "contracts"
    run.sizing = size_position([t.ret for t in trades], run.shuffle["mdd_p95"], run.capital,
                               price, run.profile, run.exchange, multiplier=multiplier, unit=unit)
    run.write(sizing=jsonable(run.sizing))


def _legs_disclosure(run: _Run):
    """Two-leg runs: legs, funding paid, and each OOS segment's model report (pairs screen)."""
    if not run.legs:
        return None
    diags = [r.diagnostics for r in run.wfa.oos_results]
    return {
        "legs": list(run.legs), "market_neutral": run.meta.market_neutral, "cost_profile": run.cost.key,
        "funding_bps_per_day": run.cost.funding_bps_per_day,
        "funding_paid": sum(float(d.get("funding_paid", 0.0)) for d in diags),
        "funding_source": {leg: ("stored 8-hourly rates (D-05)" if run.funding and len(run.funding.get(leg, ()))
                                 else "flat profile rate") for leg in run.legs},
        "funding_flat_bars": sum(int(d.get("funding_flat_bars", 0)) for d in diags),
        "skipped_bars": sum(int(d.get("skipped_bars", 0)) for d in diags),
        "segments": [{"oos_start": w["oos_start"], **d["model"]} for w, d in zip(run.wfa.windows, diags)
                     if d.get("model")],
        "regime_series": REGIME_SYMBOL.get(run.exchange, run.legs[0]),
    }


def _replay_disclosure(run: _Run):
    """How bars with competing fills were settled in the gate series (order-level models only)."""
    if not order_level(run.meta):
        return None
    diags = [r.diagnostics for r in run.wfa.oos_results]
    return {
        "frame": INTRABAR_FRAME if run.intrabar is not None else None,
        "minute_bars": len(run.intrabar) if run.intrabar is not None else 0,
        # still unresolved after replay (e.g. inside one minute): settled worst case
        "ambiguous_bars": sum(int(d.get("ambiguous_bars", 0)) for d in diags),
        # bars with orders but no 1m bars in the store: settled from the bar alone
        "unreplayed_bars": sum(int(d.get("unreplayed_bars", 0)) for d in diags),
        "note": ("ambiguous bars replayed on 1m; any still ambiguous take the worst case"
                 if run.intrabar is not None else "1m replay not used (base timeframe is 1m)"),
    }


def _disclose(run: _Run):
    cycles = None if run.regime is None or run.regime.na_reason else run.regime.regime_cycles
    years = (run.end - run.bars.index[0]).days / 365.25
    oos_trades = len(run.wfa.gate.trades)
    seen = {r.profile_id for r in run.session.query(ValidationRun)
            .filter(ValidationRun.symbol == run.symbol, ValidationRun.status == "completed")}
    run.write(
        bias_disclosures=disclosures.bias_disclosures(full_span_years=years, regime_cycles=cycles,
                                                      oos_trades=oos_trades),
        sample_disclosure=jsonable({
            "full_span_years": round(years, 2), "gate_series_bars": run.wfa.gate.total_bars,
            "gate_series_days": len(run.wfa.gate.daily),
            "gate_series_note": "stitched out-of-sample walk-forward result; every gate evaluates it",
            "gate_series_sharpe": annualised_sharpe(run.wfa.gate.daily.to_numpy(), PERIODS_PER_YEAR[run.exchange]),
            "regime_cycles": cycles, "oos_trades": oos_trades, "gap_bars": run.bars.attrs.get("gap_bars"),
            "slippage_diagnostic": disclosures.slippage_diagnostic(run.bars, run.wfa.gate.trades,
                                                                   run.cost.slippage_bps),
            "intrabar_replay": _replay_disclosure(run),
            "legs": _legs_disclosure(run),
            "notes": run.notes, "timings": run.timings,
        }),
        profiles_seen=len(seen | {run.row.profile_id}),
    )


def _execute(run: _Run):
    stages = _STAGES_BY_KIND[run.row.kind]
    with run.stage("preflight", gates=None):
        probe = _preflight(run)
    with run.stage("wfa", gates=None):
        run.wfa = walk_forward(run.meta, run.series, run.windows, run.exchange, run.timeframe, run.profile,
                               run.ledger(run.meta.id), run.engine, run.capital, run.intrabar,
                               run.funding)
        run.wfa.timing_probe = probe
        run.write(wfa_result=run.wfa.to_dict(), variants_tested=run.wfa.variants_tested)
    with run.stage("gate_series", gates=None):
        if not len(run.wfa.gate.daily):
            raise PreflightError("empty gate series")

    if "base_reference" in stages:
        with run.stage("base_reference"):
            _base_reference(run)
    if "timescale" in stages:
        with run.stage("timescale", ("timescale", "timescale_consistency")):
            _timescale(run)
    # Benchmark first records its comparison run, so every ledger insert precedes the trial count.
    if "statistics" in stages:
        with run.stage("statistics", ("benchmark", "benchmark_significance")):
            _benchmark(run)
    if "trials" in stages:
        with run.stage("trials", ("multiple_testing",)):
            _trials(run)
    if "statistics" in stages or "montecarlo" in stages:
        with run.stage("statistics", ("montecarlo",)):
            _montecarlo(run)
    if "statistics" in stages:
        with run.stage("statistics", ("regime",)):
            _regime(run)

    records = []
    if "gates" in stages:
        with run.stage("gates", gates=None):
            records = evaluate_all(_context(run), run.profile, [g for g in ALL_GATES if g != "sizing"])
            run.write(gate_report=[to_jsonable(r) for r in records],
                      multiple_testing=_multiple_testing_report(run, records))
    if "sizing" in stages:
        with run.stage("sizing", ("sizing",)):
            _sizing(run)
        records += evaluate_all(_context(run), run.profile, ["sizing"])
        records.sort(key=lambda r: ALL_GATES.index(r.gate))
        run.write(gate_report=[to_jsonable(r) for r in records])
    with run.stage("disclosures", gates=()):
        _disclose(run)

    final = {"status": "completed", "finished_at": datetime.utcnow(), "stage": "done"}
    if "verdict" in stages:
        verdict, reason = derive_verdict(records, run.row.run_class)
        final.update(verdict=verdict.value, verdict_reason=reason)
    run.write(**final)


def run_validation(validation_id: str, session_factory, provider, *, engine: str = "backtrader",
                   progress=None) -> dict:
    session = session_factory()
    try:
        row = session.get(ValidationRun, validation_id)
        if row is None:
            raise KeyError(validation_id)
        row.status, row.error_message, row.code_sha = "running", None, code_sha()
        session.commit()
        run = _Run(session, row, provider, engine, progress)
        try:
            _execute(run)
        except Exception as exc:
            session.rollback()
            logger.error("validation %s failed: %s", validation_id, exc, exc_info=True)
            message = str(exc) if isinstance(exc, (PreflightError, ValueError)) else traceback.format_exc()
            run.write(status="failed", finished_at=datetime.utcnow(), error_message=message[-4000:])
        return build_report(session.get(ValidationRun, validation_id))
    finally:
        session.close()


def new_run(session, *, strategy, symbol, exchange, timeframe, start, end, profile, kind="full",
            initial_capital=10_000.0, parameters=None, options=None) -> ValidationRun:
    """A queued run. The run class is fixed now, from the profile's status."""
    row = ValidationRun(
        id=uuid4().hex, strategy=strategy, symbol=symbol.upper(), exchange=exchange, timeframe=timeframe,
        kind=kind, status="queued", profile_id=profile.id, run_class=profile.status,
        request={"start": str(start), "end": str(end), "initial_capital": initial_capital,
                 "parameters": parameters, **({"options": options} if options is not None else {})},
        bias_disclosures=[])
    session.add(row)
    session.commit()
    return row


def build_report(row: ValidationRun) -> dict:
    sample = dict(row.sample_disclosure or {})
    wfa = row.wfa_result or {}
    return jsonable({
        "validation_id": row.id, "strategy": row.strategy, "symbol": row.symbol, "exchange": row.exchange,
        "timeframe": row.timeframe, "backtest_run_id": row.backtest_run_id, "kind": row.kind,
        "status": row.status, "error_message": row.error_message,
        "verdict": row.verdict, "verdict_by": row.verdict_by, "verdict_reason": row.verdict_reason,
        "created_at": row.created_at, "finished_at": row.finished_at, "generated_at": datetime.utcnow(),
        "code_sha": row.code_sha, "profile_id": row.profile_id, "run_class": row.run_class,
        "profiles_seen": row.profiles_seen, "variants_tested": row.variants_tested,
        "options": (row.request or {}).get("options"),
        "gates": row.gate_report, "wfa": row.wfa_result, "benchmark": row.benchmark_result,
        "montecarlo": row.montecarlo_result, "timescale": row.timescale_result,
        "multiple_testing": row.multiple_testing, "sizing": row.sizing,
        "bias_disclosures": row.bias_disclosures, "sample_disclosure": row.sample_disclosure,
        "candidate_params": wfa.get("candidate_params"), "base_reference": row.base_reference,
        "slippage_diagnostic": sample.get("slippage_diagnostic"),
    })
