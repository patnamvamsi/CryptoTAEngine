"""Hand-built gate inputs."""
import numpy as np
import pandas as pd

from execution_sim.costs import resolve_cost_profile
from execution_sim.records import Trade
from validation.benchmark import BenchResult
from validation.gates import GateContext
from validation.regime import RegimeStats


def trade(ret, cost_ret=0.003, ts="2021-01-02"):
    when = pd.Timestamp(ts).to_pydatetime()
    return Trade(entry_ts=when, exit_ts=when, side=1, qty=1.0, entry_ref=100.0, exit_ref=100.0,
                 entry_fill=100.0, exit_fill=100.0, notional=100.0, gross_pnl=(ret + cost_ret) * 100,
                 slippage_cost=0.0, commission=cost_ret * 100, net_pnl=ret * 100, ret=ret,
                 gross_ret=ret + cost_ret, cost_ret=cost_ret, bars_held=5)


def bench(**over):
    values = dict(beta=0.5, alpha_ann=0.1, t_alpha=3.0, ir_ann=1.0, n_days=1000, n_trades=40,
                  bh_total_return=1.0, bh_sharpe_ann=1.0, bh_mdd=0.5, strategy_total_return=1.0,
                  strategy_sharpe_ann=1.2, strategy_mdd=0.2)
    values.update(over)
    return BenchResult(**values)


def regime(**over):
    values = dict(bull_days=600, bear_days=400, bull_trades=30, bear_trades=10, bull_pf=1.8, bear_pf=0.9,
                  regime_cycles=6)
    values.update(over)
    return RegimeStats(**values)


def window(is_ret=0.40, oos_ret=0.06, is_days=730, oos_days=182.5, is_trades=20):
    return dict(is_days=is_days, oos_days=oos_days, is_net_return=is_ret, oos_net_return=oos_ret,
                is_trades=is_trades, oos_trades=10)


def passing_context(**over):
    """Every gate passes, except pbo which is always NA."""
    rng = np.random.default_rng(1)
    daily = pd.Series(rng.normal(0.004, 0.01, 1000), index=pd.date_range("2021-01-01", periods=1000))
    trades = [trade(0.02 if i % 3 else -0.01) for i in range(60)]
    values = dict(
        strategy="donchian_breakout", exchange="binance", timeframe="1d", dof_used=64, initial=10_000.0,
        cost=resolve_cost_profile("binance"), daily=daily, trades=trades,
        windows=[window(), window()],
        bench=bench(),
        bootstrap=dict(pnl_p05=100.0, n_iter=10_000, seed=42, block_len=5, prob_profit=0.99, initial=10_000.0),
        timescale={f: dict(sharpe=1.0, mdd=0.2, trades=60) for f in ("1h", "4h", "1d")},
        regime=regime(), trials=dict(N=5, sharpes=[0.0, 0.01, 0.02, -0.01, 0.005], notes=[], na_reason=None),
        causality_failure=None, survivorship="disclosed", ledger_rows=5,
        sizing=dict(f=0.2, qty=1.0, binding="risk", kill_line=0.05),
    )
    values.update(over)
    return GateContext(**values)
