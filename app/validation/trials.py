"""Daily Sharpe of every ledger trial over the gate span, for the deflated Sharpe ratio."""
from __future__ import annotations

import ast
import hashlib
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import List, Tuple

import backtrader as bt
import pandas as pd
from celery.exceptions import SoftTimeLimitExceeded

from backtesting.signal_run import warmup_calendar_days
from execution_sim.costs import CostProfile, instrument_class_for, resolve_cost_profile
from execution_sim.simulate import entry_quantity, run_model
from market.bars import BarPool, BarRequest, load_bars, normalise
from data.us_options import attach_plan, split_params
from market.daily import daily_returns, period_edge
from strategies.registry import STRATEGY_REGISTRY
from execution_sim.multi import simulate_multi
from strategies.signals.registry import SIGNAL_REGISTRY, create, is_multi, order_level
from strategies.signals.statarb import legs_from_symbol
from validation.ledger import list_trials
from validation.stats import CLUSTER_CORR_MIN, cluster_trials, daily_sharpe, robust_variance
from validation.store import TrialLedger, TrialSeriesCache, decode_returns, encode_returns
from market.timebase import SESSION_VENUES

APP = Path(__file__).resolve().parents[1]
_SOURCES = ("strategies", "execution_sim", "indicators")
_SHARED = ("execution_sim", "indicators")
# The registries import every strategy; a trial depends only on its own entry (_meta_text).
_REGISTRIES = {"strategies/registry.py", "strategies/signals/registry.py"}
LEGACY_WARMUP_DAYS = 120
MAX_UNRUNNABLE = 0.10
CAPITAL = 10_000.0


@lru_cache(maxsize=1)
def code_version() -> str:
    """Hash of every file in the spec 08 source folders (kept for reference and tests)."""
    digest = hashlib.sha256()
    for folder in _SOURCES:
        for path in sorted((APP / folder).rglob("*.py")):
            digest.update(path.relative_to(APP).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _module_files(module: str) -> List[Path]:
    """Source files run by importing ``module``: its file and its parent packages' __init__."""
    parts = module.split(".")
    out = []
    for i in range(1, len(parts) + 1):
        base = APP.joinpath(*parts[:i])
        for cand in (base / "__init__.py", base.with_suffix(".py")):
            if cand.is_file():
                out.append(cand)
    return out


def _strategy_imports(path: Path) -> List[Path]:
    """Files under strategies/ that ``path`` imports, lazy imports included."""
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        else:
            continue
        for name in names:
            if name == "strategies" or name.startswith("strategies."):
                found.extend(_module_files(name))
    return found


def _strategy_closure(roots) -> set:
    seen, todo = set(), list(roots)
    while todo:
        path = todo.pop()
        rel = path.relative_to(APP).as_posix()
        if path in seen or rel in _REGISTRIES:
            continue
        seen.add(path)
        todo.extend(_strategy_imports(path))
    return seen


def _meta_text(meta) -> str:
    """The registry entry fields that change a trial's series (constraints are skipped:
    trials run unchecked; dof and text fields do not move returns)."""
    return repr((meta.id, meta.cls.__module__, meta.cls.__qualname__, meta.params,
                 meta.warmup_days, meta.long_only, meta.legs, meta.window_unit))


@lru_cache(maxsize=None)
def trial_code_version(strategy: str) -> str:
    """Code version for one trial's cached series (owner decision 2026-12-20, a deviation
    from spec 08's single hash): the shared engine and indicator folders, the strategy's
    own module and what it imports under strategies/, and its registry entry. Adding or
    editing another strategy leaves this trial's cache valid."""
    base = strategy.split("+")[0]
    roots, text = [], ""
    if "+" in strategy:
        roots.append(APP / "strategies" / "signals" / "components.py")
    if base in SIGNAL_REGISTRY:
        meta = SIGNAL_REGISTRY[base]
        roots.extend(_module_files(meta.cls.__module__))
        text = _meta_text(meta)
    elif base in STRATEGY_REGISTRY:
        cls = STRATEGY_REGISTRY[base]
        roots.extend(_module_files(cls.__module__))
        text = f"{cls.__module__}.{cls.__qualname__}"
    else:
        return code_version()             # the trial fails as unrunnable anyway
    files = {p for folder in _SHARED for p in (APP / folder).rglob("*.py")}
    files |= _strategy_closure(roots)
    digest = hashlib.sha256(b"trial-code:v2\n")
    for path in sorted(files):
        digest.update(path.relative_to(APP).as_posix().encode())
        digest.update(path.read_bytes())
    digest.update(text.encode())
    return digest.hexdigest()


def cost_hash(cost: CostProfile, capital: float) -> str:
    text = f"{cost.key}:{cost.commission_bps}:{cost.slippage_bps}:{capital}"
    if cost.funding_bps_per_day is not None:
        text += f":{cost.funding_bps_per_day}"
    if cost.contract_cost_scale is not None:
        text += f":contract{cost.contract_cost_scale}"
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _all_in(strategy_class, trade_start, cost: CostProfile, lot_integer: bool):
    """The legacy signals with the fill and sizing model of 04 §4."""

    class AllIn(strategy_class):
        def __init__(self):
            super().__init__()
            self.want = None
            self.curve = []

        def next(self):
            self.curve.append((self.data.datetime.datetime(0), self.broker.getvalue()))
            self.want = None
            if self.data.datetime.datetime(0) >= trade_start:
                super().next()

        def execute_buy(self):
            self.want = 1

        def execute_sell(self):
            self.want = 0

        def next_open(self):
            if self.want == 1 and not self.position:
                price = self.data.open[0] * (1.0 + cost.slippage)
                size = entry_quantity(self.broker.getcash(), price, cost.commission, lot_integer)
                if size > 0:
                    self.buy(size=size)
            elif self.want == 0 and self.position:
                self.close()
            self.want = None

    return AllIn


def run_legacy(strategy: str, bars: pd.DataFrame, params: dict, trade_start, cost: CostProfile,
               capital: float, lot_integer: bool) -> pd.Series:
    """Per-bar equity from trade_start."""
    cerebro = bt.Cerebro(cheat_on_open=True, stdstats=False)
    cerebro.broker.setcash(capital)
    cerebro.broker.setcommission(commission=cost.commission)
    cerebro.broker.set_slippage_perc(perc=cost.slippage, slip_open=True, slip_limit=True,
                                     slip_match=True, slip_out=True)
    # The legacy base class needs a feed name when it records a trade.
    cerebro.adddata(bt.feeds.PandasData(dataname=bars, openinterest=None, name="trial"))
    cerebro.addstrategy(_all_in(STRATEGY_REGISTRY[strategy], trade_start, cost, lot_integer), **params)
    run = cerebro.run()[0]
    equity = pd.Series([v for _, v in run.curve], index=pd.DatetimeIndex([t for t, _ in run.curve]))
    return equity[equity.index >= trade_start]


def _bar_requests(row, span) -> List[BarRequest]:
    """The bar requests a signal-model trial makes (empty for legacy strategies)."""
    meta = SIGNAL_REGISTRY.get(row.strategy)
    if meta is None:
        return []
    start, end = span[0].to_pydatetime(), span[1].to_pydatetime()
    legs = legs_from_symbol(row.symbol) if is_multi(meta) else None
    model = create(row.strategy, split_params(row.params)[0], row.exchange, row.timeframe, unchecked=True, legs=legs)
    first = start - timedelta(days=warmup_calendar_days(row.exchange, model.warmup_days()))
    return [BarRequest(row.exchange, sym, row.timeframe, first, end) for sym in (legs or [row.symbol])]


def _trial_returns(row, span, cost, provider, engine, intrabar=None, funding=None, pool=None) -> pd.Series:
    start, end = span[0].to_pydatetime(), span[1].to_pydatetime()
    load = pool.load if pool is not None else (lambda req: load_bars(req, provider))
    if row.strategy in SIGNAL_REGISTRY and is_multi(SIGNAL_REGISTRY[row.strategy]):
        legs = legs_from_symbol(row.symbol)
        model = create(row.strategy, split_params(row.params)[0], row.exchange, row.timeframe, unchecked=True, legs=legs)
        first = start - timedelta(days=warmup_calendar_days(row.exchange, model.warmup_days()))
        frames = {leg: load(BarRequest(row.exchange, leg, row.timeframe, first, end)) for leg in legs}
        legs_funding = {leg: funding[leg] for leg in legs if funding and leg in funding} or None
        return simulate_multi(model, frames, trade_start=start, initial=CAPITAL, cost=cost,
                              funding=legs_funding).daily
    if row.strategy in SIGNAL_REGISTRY:
        params, plan = split_params(row.params)
        model = create(row.strategy, params, row.exchange, row.timeframe, unchecked=True)
        first = start - timedelta(days=warmup_calendar_days(row.exchange, model.warmup_days()))
        bars = load(BarRequest(row.exchange, row.symbol, row.timeframe, first, end))
        bars = bars[bars.index < period_edge(end, row.exchange)]      # whole sessions (us_futures)
        attach_plan(bars, plan)                                         # us_options structures
        return run_model(model, bars, trade_start=period_edge(start, row.exchange), initial=CAPITAL, cost=cost,
                         engine=engine, intrabar=intrabar).daily
    if row.strategy in STRATEGY_REGISTRY:
        first = start - timedelta(days=LEGACY_WARMUP_DAYS)
        raw = provider.fetch_ohlcv(symbol=row.symbol, timeframe=row.timeframe, start_date=first,
                                   end_date=end - timedelta(minutes=1), exchange=row.exchange)
        if raw is None or raw.empty:
            raise ValueError("no data")
        bars = normalise(raw)
        bars = bars[bars.index < end]
        equity = run_legacy(row.strategy, bars, dict(row.params), start, cost, CAPITAL, row.exchange in SESSION_VENUES)
        return daily_returns(equity, CAPITAL, row.exchange)
    raise ValueError(f"strategy {row.strategy} no longer exists")


def trial_sharpes(session, symbol: str, exchange: str, span, cost: CostProfile, provider,
                  engine: str = "backtrader", intrabar=None,
                  cost_for_class=None, funding=None) -> Tuple[List[float], int, List[str], list]:
    """(daily non-annualised Sharpes, N, notes, daily return series in the same order).
    Unrunnable trials count in N only. Cached rows written before the returns column are
    re-run once so every trial has its series (for the clustered count).

    ``intrabar`` (finer bars of this symbol on ``exchange``) is replayed for order-level trials
    on the same exchange; their cache key is marked so replayed and bar-only series never mix.
    ``cost_for_class(long_only)`` gives the run's costs for strategies that can short (file 15);
    without it every same-exchange trial uses ``cost``."""
    span = (pd.Timestamp(span[0]), pd.Timestamp(span[1]))
    sharpes, notes, series = [], [], []
    rows = [(r.id, r) for r in list_trials(session, symbol)]
    pending = []
    for trial_id, row in rows:
        meta = SIGNAL_REGISTRY.get(row.strategy)
        short_capable = meta is not None and not meta.long_only
        if row.exchange == exchange:
            used = cost_for_class(not short_capable) if cost_for_class else cost
        else:
            used = resolve_cost_profile(row.exchange, instrument_class_for(row.exchange, not short_capable))
        replay = intrabar if (intrabar is not None and row.exchange == exchange
                              and row.strategy in SIGNAL_REGISTRY
                              and order_level(SIGNAL_REGISTRY[row.strategy])) else None
        uses_funding = bool(funding) and row.exchange == exchange and meta is not None and meta.legs > 1
        chash = cost_hash(used, CAPITAL) + (":intrabar" if replay is not None else "") + \
            (":funding" if uses_funding else "")
        key = (trial_id, span[0].date(), span[1].date(), chash, trial_code_version(row.strategy))
        cached = session.get(TrialSeriesCache, key)
        if cached is not None and cached.returns is not None:
            sharpes.append(cached.daily_sharpe)
            series.append(decode_returns(cached.returns))
            continue
        pending.append((trial_id, row, used, replay, uses_funding, key))
    # Cache misses: load each shared series once (trials differ only in their warm-up start).
    pool = BarPool(provider)
    for _, row, *_ in pending:
        try:
            for req in _bar_requests(row, span):
                pool.plan(req)
        except Exception:
            pass                          # reported when the trial itself runs
    for trial_id, row, used, replay, uses_funding, key in pending:
        label = f"trial {trial_id} {row.strategy}/{row.timeframe}"
        try:
            returns = _trial_returns(row, span, used, provider, engine, replay,
                                     funding if uses_funding else None, pool)
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:
            notes.append(f"{label}: {type(exc).__name__}: {exc}")
            continue
        value = daily_sharpe(returns.to_numpy())
        _cache_insert(session, key, value, len(returns), encode_returns(returns))
        sharpes.append(value)
        series.append(returns)
    # N is the list re-run above: a parallel validation of the symbol can add trials meanwhile,
    # which would otherwise count as unrunnable (seen 2026-12-25, QQQ batch).
    return sharpes, len(rows), notes, series


def _cache_insert(session, key, value: float, n_days: int, returns: bytes) -> None:
    """Upsert one cached series. Two validations running at once can compute the same trial;
    the second write must not fail the trials stage (seen 2026-12-12). A row from before the
    returns column is completed in place."""
    from sqlalchemy.dialects import postgresql, sqlite
    insert = {"sqlite": sqlite.insert, "postgresql": postgresql.insert}[session.get_bind().dialect.name]
    session.execute(insert(TrialSeriesCache).values(
        trial_id=key[0], span_start=key[1], span_end=key[2], cost_hash=key[3], code_version=key[4],
        daily_sharpe=value, n_days=n_days, returns=returns).on_conflict_do_update(
        index_elements=["trial_id", "span_start", "span_end", "cost_hash", "code_version"],
        set_={"daily_sharpe": value, "n_days": n_days, "returns": returns}))
    session.commit()


def all_symbol_series(session) -> list:
    """The latest cached daily series of every ledger trial on any symbol, at the trial's
    current code version (the pool small ledgers borrow their Sharpe spread from)."""
    strategies = dict(session.query(TrialLedger.id, TrialLedger.strategy).all())
    best = {}
    rows = session.query(TrialSeriesCache.trial_id, TrialSeriesCache.code_version,
                         TrialSeriesCache.span_end, TrialSeriesCache.returns) \
        .filter(TrialSeriesCache.returns.isnot(None)).all()
    for trial_id, version, span_end, blob in rows:
        strategy = strategies.get(trial_id)
        if strategy is None or version != trial_code_version(strategy):
            continue
        if trial_id not in best or span_end > best[trial_id][0]:
            best[trial_id] = (span_end, blob)
    return [decode_returns(blob) for _, blob in best.values()]


def trials_summary(sharpes, N: int, notes, series=None, pooled=None) -> dict:
    """``N`` is the effective trial count the gate uses: clusters of correlated trials plus
    every trial that could not be re-run (each its own idea, the stricter choice). Without
    series (older callers) it stays the raw count.

    ``trial_variance`` is the robust spread of cluster Sharpes. N and the spread come from
    every symbol's clusters (``pooled()`` gives their series) when they outnumber this
    symbol's."""
    missing = N - len(sharpes)
    reason = None
    if N and missing > MAX_UNRUNNABLE * N:
        reason = f"{missing} of {N} trials could not be re-run (limit {MAX_UNRUNNABLE:.0%})"
    out = {"N": N, "N_raw": N, "sharpes": list(sharpes), "notes": list(notes), "na_reason": reason,
           "clusters": None, "cluster_sharpes": None, "cluster_corr_min": None,
           "trial_variance": None, "variance_source": None}
    if series and len(series) == len(sharpes):
        labels, cluster_sharpes = cluster_trials(series, CLUSTER_CORR_MIN)
        out.update(N=len(cluster_sharpes) + max(missing, 0), clusters=labels,
                   cluster_sharpes=cluster_sharpes, cluster_corr_min=CLUSTER_CORR_MIN)
        # Ideas reach a symbol after being tried on others, so the count and spread come from
        # whichever is larger: this symbol's clusters or every symbol's (owner-delegated
        # 2026-12-21; no small-ledger threshold, which made results hinge on 5 vs 6 clusters).
        pool = pooled() if pooled is not None else []
        _, pool_sharpes = cluster_trials(pool, CLUSTER_CORR_MIN) if pool else ([], [])
        if len(pool_sharpes) > len(cluster_sharpes):
            out.update(N=max(out["N"], len(pool_sharpes) + max(missing, 0)),
                       trial_variance=robust_variance(pool_sharpes),
                       variance_source=f"robust, {len(pool_sharpes)} clusters of all symbols "
                                       f"(this symbol has {len(cluster_sharpes)})")
        else:
            out.update(trial_variance=robust_variance(cluster_sharpes),
                       variance_source=f"robust, {len(cluster_sharpes)} clusters of this symbol")
    return out
