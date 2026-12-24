import dataclasses

import numpy as np
import pandas as pd
import pytest

from tests.helpers.gate_fixtures import bench, passing_context, regime, trade, window
from validation.gates import (GATES, derive_verdict, evaluate_all, evaluate_gate, expected_oos_trades,
                              walk_forward_efficiency)
from validation.profiles import ALL_GATES, HARD_GATES, baseline_profile, clone
from validation.schemas import GateStatus, Verdict

PASS, FAIL, NA = GateStatus.PASS, GateStatus.FAIL, GateStatus.NA
BASE = baseline_profile()


def gate(name, profile=BASE, **over):
    return evaluate_gate(name, passing_context(**over), profile)


def test_passing_context_passes_everything_but_pbo():
    records = evaluate_all(passing_context(), BASE)
    assert [r.gate for r in records] == ALL_GATES and set(ALL_GATES) == set(GATES) and len(records) == 16
    assert {r.gate: r.status for r in records if r.status != PASS} == {"pbo": NA}
    assert [r.gate for r in records if r.hard] == HARD_GATES
    assert derive_verdict(records, "baseline") == (Verdict.approved, None)       # pbo NA alone
    assert derive_verdict(records, "official")[0] == Verdict.approved


def test_at_07_18_dof():
    failing = gate("dof", dof_used=57, windows=[window(is_days=400)])
    assert failing.status == FAIL and failing.actual == pytest.approx(0.1425)
    assert gate("dof", dof_used=64, windows=[window(is_days=730)]).status == PASS
    loose = clone(BASE, {"dof.sample_basis": "ohlc"}, "ohlc", "x")
    assert gate("dof", loose, dof_used=57, windows=[window(is_days=400)]).status == PASS


def test_at_07_19_wfe():
    good = [window(0.40, 0.06), window(0.20, 0.04)]
    assert walk_forward_efficiency(good)[0] == pytest.approx(2 / 3)
    assert gate("wfa", windows=good).status == PASS
    weak = [window(0.40, 0.03), window(0.20, 0.02)]
    assert walk_forward_efficiency(weak)[0] == pytest.approx(1 / 3)
    assert gate("wfa", windows=weak).status == FAIL
    lost = gate("wfa", windows=[window(-0.4, 0.06)])
    assert lost.status == FAIL and lost.actual is None


def test_at_07_20_expected_trades():
    windows = [window(oos_days=182), window(oos_days=182)]
    assert expected_oos_trades(windows) == pytest.approx(9.9726, abs=1e-4)
    profile = clone(BASE, {"wfa.trade_floor": {"1m": 0, "1h": 0, "4h": 0, "1d": 0}}, "nofloor", "x")
    for n, status in ((5, PASS), (4, FAIL)):
        got = gate("wfa", profile, windows=windows, trades=[trade(0.02) for _ in range(n)])
        assert got.status == status, got.detail


def daily_with(alpha):
    return pd.Series([alpha] * 1000, index=pd.date_range("2021-01-01", periods=1000))


def wfa_trades(wins, losses, win=0.02, loss=-0.01):
    return [trade(win) for _ in range(wins)] + [trade(loss) for _ in range(losses)]


def boot(pnl):
    return dict(pnl_p05=pnl, n_iter=10_000, seed=42, block_len=5, prob_profit=0.5, initial=10_000.0)


def frames(sharpes, mdds=(0.2, 0.2, 0.2), trades=(40, 20, 10)):
    return {f: dict(sharpe=s, mdd=m, trades=t) for f, s, m, t in zip(("1h", "4h", "1d"), sharpes, mdds, trades)}


T10 = [window(is_trades=0)]
# AT-07.21: (gate, context at the threshold, status there, context just failing, context just passing)
BOUNDARIES = [
    ("wfa", {"windows": [window(0.4, 0.05, 730, 182.5, 0)]}, PASS,                    # WFE == 0.50
     {"windows": [window(0.4, 0.0499, 730, 182.5, 0)]}, {"windows": [window(0.4, 0.0501, 730, 182.5, 0)]}),
    ("wfa", {"trades": wfa_trades(10, 20), "windows": T10}, FAIL,                     # PF == 1
     {"trades": wfa_trades(9, 21), "windows": T10}, {"trades": wfa_trades(11, 19), "windows": T10}),
    ("wfa", {"trades": wfa_trades(8, 2), "windows": T10}, PASS,                       # trades == floor
     {"trades": wfa_trades(7, 2), "windows": T10}, {"trades": wfa_trades(9, 2), "windows": T10}),
    ("benchmark", {"bench": bench(alpha_ann=0.0)}, FAIL,
     {"bench": bench(alpha_ann=-1e-9)}, {"bench": bench(alpha_ann=1e-9)}),
    ("benchmark_significance", {"bench": bench(t_alpha=2.0)}, PASS,
     {"bench": bench(t_alpha=1.999999)}, {"bench": bench(t_alpha=2.000001)}),
    ("montecarlo", {"bootstrap": boot(0.0)}, FAIL, {"bootstrap": boot(-1e-6)}, {"bootstrap": boot(1e-6)}),
    ("timescale", {"timescale": frames((1, 1, -1))}, PASS,
     {"timescale": frames((1, 0, -1))}, {"timescale": frames((1, 1, 1))}),
    ("timescale_consistency", {"timescale": frames((1, 1, 1), (0.2, 0.4, 0.3))}, PASS,
     {"timescale": frames((1, 1, 1), (0.2, 0.4000001, 0.3))}, {"timescale": frames((1, 1, 1), (0.2, 0.39, 0.3))}),
    ("timescale_consistency", {"timescale": frames((1, 1, 1))}, PASS,
     {"timescale": frames((1, 1, 1), trades=(39, 20, 10))}, {"timescale": frames((1, 1, 1), trades=(41, 20, 10))}),
    ("regime", {"regime": regime(bull_trades=3, bear_trades=3)}, PASS,                # 1d minimum
     {"regime": regime(bear_trades=2)}, {"regime": regime(bear_trades=4)}),
    ("regime", {"regime": regime(bull_pf=1.0)}, FAIL,
     {"regime": regime(bull_pf=0.999)}, {"regime": regime(bull_pf=1.001)}),
    ("regime", {"regime": regime(bear_pf=0.3)}, PASS,
     {"regime": regime(bear_pf=0.2999)}, {"regime": regime(bear_pf=0.3001)}),
    ("single_trade", {"trades": [trade(0.1), trade(0.1)]}, FAIL,
     {"trades": [trade(0.11), trade(0.09)]}, {"trades": [trade(0.1), trade(0.1), trade(0.001)]}),
    ("costs", {"trades": [trade(0.05, 0.05)]}, FAIL,                                  # cost share == 0.50
     {"trades": [trade(0.0499, 0.0501)]}, {"trades": [trade(0.0501, 0.0499)]}),
    ("trade_sample", {"trades": wfa_trades(30, 0)}, PASS,
     {"trades": wfa_trades(29, 0)}, {"trades": wfa_trades(31, 0)}),
    ("sizing", {"sizing": dict(f=1.0, qty=1, binding="x", kill_line=0)}, PASS,
     {"sizing": dict(f=1.0001, qty=1, binding="x", kill_line=0)},
     {"sizing": dict(f=0.9999, qty=1, binding="x", kill_line=0)}),
]


@pytest.mark.parametrize("name,at,status,failing,passing", BOUNDARIES)
def test_at_07_21_boundaries(name, at, status, failing, passing):
    assert gate(name, **at).status == status, gate(name, **at).detail
    assert gate(name, **failing).status == FAIL, gate(name, **failing).detail
    assert gate(name, **passing).status == PASS, gate(name, **passing).detail


def test_at_07_21_dof_and_dsr_boundaries():
    assert gate("dof", dof_used=73, windows=[window(is_days=730)]).status == FAIL   # exactly 0.10
    assert gate("dof", dof_used=72, windows=[window(is_days=730)]).status == PASS
    dsr = gate("multiple_testing").actual
    for limit, status in ((dsr, PASS), (min(1.0, dsr + 1e-9), FAIL)):
        if limit < 1.0:
            assert gate("multiple_testing", clone(BASE, {"dsr.min": limit}, "d", "x")).status == status


def test_thresholds_come_from_the_profile():
    profile = clone(BASE, {"benchmark.t_min": 3.5, "trade_sample.min": 61, "single_trade.max_share": 0.001},
                    "strict", "x")
    for name in ("benchmark_significance", "trade_sample", "single_trade"):
        assert gate(name).status == PASS and gate(name, profile).status == FAIL


def test_at_07_1_gate_fails_below_bar():
    rng = np.random.default_rng(0)
    r = rng.normal(0, 0.01, 1000)
    r += 0.12 * r.std(ddof=1) - r.mean()
    got = gate("multiple_testing", daily=pd.Series(r),
               trials=dict(N=100, sharpes=list(np.linspace(-0.05, 0.05, 100)), notes=[], na_reason=None))
    assert got.status == FAIL
    for key in ("N=100", "var_trial", "S0", "sr_hat", "T=1000"):
        assert key in got.detail


def test_at_07_9_single_trade():
    got = gate("single_trade", trades=[trade(r) for r in [.05, -.02, .03, -.01, .10, -.04]])
    assert got.status == FAIL and got.actual == pytest.approx(0.9090909091, abs=1e-9)
    assert gate("single_trade", trades=[trade(-0.1)]).status == FAIL


def test_at_07_13_montecarlo_ignores_drawdown():
    assert gate("montecarlo", bootstrap={**boot(5.0), "mdd_p95": 0.9}).status == PASS


def test_montecarlo_requires_profile_iterations():
    with pytest.raises(ValueError):
        gate("montecarlo", bootstrap={**boot(5.0), "n_iter": 9999})


def test_at_07_22_no_bear_days():
    assert gate("regime", regime=regime(bear_days=0, bear_trades=0, bear_pf=0.0)).status == FAIL
    relaxed = clone(BASE, {"regime.require_both": False}, "r", "x")
    assert gate("regime", relaxed, regime=regime(bear_days=0, bear_trades=0, bear_pf=0.0)).status == PASS


@pytest.mark.parametrize("name,over", [
    ("dof", {"windows": None}), ("wfa", {"trades": None}), ("multiple_testing", {"trials": None}),
    ("multiple_testing", {"daily": pd.Series([0.0] * 100)}),
    ("multiple_testing", {"trials": dict(N=9, sharpes=[0.1], notes=[], na_reason="too many missing")}),
    ("benchmark", {"bench": bench(na_reason="beta <= 0")}),
    ("benchmark_significance", {"bench": None}), ("montecarlo", {"bootstrap": None}),
    ("timescale", {"timescale": {"1d": dict(sharpe=1, mdd=0.1, trades=20)}}),
    ("timescale_consistency", {"timescale": {**frames((1, 1, 1)), "1h": {"error": "no data"}}}),
    ("regime", {"regime": regime(na_reason="no labels")}), ("tail", {"daily": None}), ("sizing", {"sizing": None}),
])
def test_missing_inputs_give_na(name, over):
    got = gate(name, **over)
    assert got.status == NA and got.na_reason


def test_empty_trade_list():
    assert gate("wfa", trades=[]).status == FAIL
    assert gate("costs", trades=[]).status == FAIL


def test_biases():
    for over in ({"causality_failure": "stale"}, {"survivorship": None}, {"ledger_rows": 0}):
        assert gate("biases", **over).status == FAIL


def test_stage_error_and_broken_gate_become_na():
    ctx = passing_context(errors={"montecarlo": "boom"})
    ctx.bench = dataclasses.replace(ctx.bench, beta=None)  # makes the benchmark gate itself raise
    records = {r.gate: r for r in evaluate_all(ctx, BASE)}
    assert records["montecarlo"].na_reason == "boom"
    assert records["benchmark"].status == NA and "TypeError" in records["benchmark"].na_reason


def with_status(records, name, status):
    return [dataclasses.replace(r, status=status, na_reason="x" if status == NA else None)
            if r.gate == name else r for r in records]


@pytest.mark.parametrize("name", ALL_GATES)
@pytest.mark.parametrize("status", [PASS, FAIL, NA])
def test_at_07_24_verdict_matrix(name, status):
    records = evaluate_all(passing_context(), BASE)
    verdict, _ = derive_verdict(with_status(records, name, status), "baseline")
    hard = name in HARD_GATES
    if status == FAIL:
        assert verdict == (Verdict.rejected if hard else Verdict.needs_review)
    elif status == NA:
        assert verdict == (Verdict.needs_review if hard else Verdict.approved)
    else:
        assert verdict == Verdict.approved


def test_at_07_25_exploratory_never_approves():
    records = evaluate_all(passing_context(), BASE)
    assert derive_verdict(records, "exploratory") == (Verdict.needs_review, "exploratory profile")
    assert derive_verdict(with_status(records, "dof", FAIL), "exploratory")[0] == Verdict.rejected
    assert derive_verdict(records[:-1], "baseline")[0] == Verdict.needs_review


# --- file 14 frames (30m, 5m) have no floor of their own: the 1m floor applies -------------
def test_trade_floor_falls_back_to_nearest_finer_frame():
    from validation.profiles import trade_floor
    floors = BASE.get("wfa.trade_floor")
    assert trade_floor(floors, "1h") == (floors["1h"], "1h")
    assert trade_floor(floors, "30m") == (floors["1m"], "1m")
    assert trade_floor(floors, "5m") == (floors["1m"], "1m")
    with pytest.raises(KeyError):
        trade_floor({"1h": 40}, "30m")


@pytest.mark.parametrize("frame", ["30m", "5m"])
def test_wfa_gate_runs_on_sub_hour_frames(frame):
    floor = BASE.get("wfa.trade_floor")["1m"]
    windows = [window(0.40, 0.06), window(0.20, 0.04)]
    ok = gate("wfa", windows=windows, timeframe=frame, trades=[trade(0.02) for _ in range(floor)])
    assert ok.status == PASS, ok.detail
    assert "1m floor; none set for" in ok.detail
    short = gate("wfa", windows=windows, timeframe=frame, trades=[trade(0.02) for _ in range(floor - 1)])
    assert short.status == FAIL


def test_wfe_flags_a_near_zero_in_sample_rate_without_changing_the_verdict():
    tiny = [window(0.002, 0.06), window(0.001, 0.04)]
    got = gate("wfa", windows=tiny)
    assert got.status == PASS and "WFE unstable" in got.detail
    assert "WFE unstable" not in gate("wfa", windows=[window(0.40, 0.06), window(0.20, 0.04)]).detail


def test_options_costs_need_a_profit_at_double_costs():
    trades = [trade(0.06, 0.02), trade(-0.04, 0.01)]          # PF 1.5; at x2 costs 0.04 / 0.05
    assert gate("costs", trades=trades).status == PASS
    got = gate("costs", trades=trades, exchange="us_options")
    assert got.status == FAIL and "net PF at costs x2: 0.8000" in got.detail
    assert gate("costs", trades=[trade(0.06, 0.01), trade(-0.02, 0.01)], exchange="us_options").status == PASS
