import inspect
import re

import pytest
from sqlalchemy import text

from tests.helpers.db import sqlite_sessions
from validation import ledger, profiles
from validation.profiles import (BASELINE_ID, HARD_GATES, ProfileError, baseline_profile, clone,
                                 ensure_baseline, get_profile, promote, save, validate_settings)
from validation.recording import record_optimisation
from validation.store import ValidationAudit


@pytest.fixture
def session():
    return sqlite_sessions()()


def record(session, strategy="tsmom", params=None, **over):
    args = dict(strategy=strategy, symbol="BTCUSDT", exchange="binance", timeframe="1d",
                params=params or {}, context="manual")
    args.update(over)
    return ledger.record_trial(session, **args)


def test_at_06_1_deduplicated_with_defaults(session):
    assert record(session) is True
    assert record(session, params={"lookback_days": 126}, symbol="btcusdt", context="wfa_is") is False
    assert ledger.count_trials(session, "btcusdt") == 1
    assert ledger.list_trials(session, "BTCUSDT")[0].context == "manual"  # first writer stays


def test_at_06_2_number_normalisation():
    a = ledger.params_hash(ledger.canonical_params("tsmom", {"lookback_days": 126}))
    b = ledger.params_hash(ledger.canonical_params("tsmom", {"lookback_days": 126.0}))
    assert a == b == ledger.params_hash({"lookback_days": 126.0})


def test_at_06_3_timeframe_is_part_of_the_trial(session):
    record(session)
    assert record(session, timeframe="4h") is True


def test_at_06_4_count_spans_strategies(session):
    record(session)
    record(session, strategy="rsi", params={"position_size": 3, "printlog": True})
    record(session, symbol="ETHUSDT")
    assert ledger.count_trials(session, "BTCUSDT") == 2
    assert ledger.list_trials(session, "BTCUSDT")[1].params == {"overbought": 70, "oversold": 30, "rsi_period": 14}


def test_canonical_rejects_unknown(session):
    with pytest.raises(ValueError):
        ledger.canonical_params("tsmom", {"nope": 1})
    with pytest.raises(ValueError):
        record(session, strategy="nope")
    with pytest.raises(ValueError):
        record(session, context="other")
    assert ledger.count_trials(session, "BTCUSDT") == 0


def test_at_06_5_no_update_or_delete_path():
    public = [n for n in dir(ledger) if not n.startswith("_")]
    assert not [n for n in public if re.search("update|delete|remove|purge", n, re.I)]
    assert not re.search(r"\.delete\(|\bupdate\(|on_conflict_do_update", inspect.getsource(ledger))


def test_optimisation_records_each_combination(session):
    rows = [{"parameters": {"rsi_period": p}} for p in (10, 14, 20)]
    record_optimisation(session, strategy="rsi", symbol="BTCUSDT", exchange="binance", timeframe="1h",
                        optimisation={"all_results": rows}, run_id="o1")
    assert ledger.count_trials(session, "BTCUSDT") == 3


EXPECTED = {
    "dof.max_ratio": 0.10, "dof.sample_basis": "closes", "dsr.min": 0.95, "wfa.wfe_min": 0.50,
    "wfa.oos_pf_min": 1.0, "wfa.trade_floor": {"1m": 100, "1h": 40, "4h": 20, "1d": 10},
    "wfa.expected_trade_fraction": 0.5, "wfa.is_years_min": 2, "wfa.oos_months": 6, "wfa.grid_cap": 25,
    "wfa.runtime_ceiling_s": 14400, "benchmark.alpha_min": 0.0, "benchmark.t_min": 2.0,
    "benchmark.ir_report_floor": 0.2, "mc.n_iter": 10000, "mc.seed": 42, "mc.pnl_p05_min": 0.0,
    "timescale.frames": ["1h", "4h", "1d"], "timescale.min_positive": 2, "timescale.mdd_ratio_max": 2.0,
    "regime.min_trades": 5, "regime.min_trades_1d": 3, "regime.pf_best_min": 1.0, "regime.pf_worst_min": 0.3,
    "regime.require_both": True, "single_trade.max_share": 0.50, "costs.pf_min": 1.0,
    "costs.max_cost_share": 0.50, "trade_sample.min": 30, "sizing.risk_per_trade": 0.01,
    "sizing.kelly_fraction": 0.5, "sizing.dd_budget": 0.25, "sizing.leverage_cap": 1.0,
    "costs.profile_overrides": {}, "gates.hard": HARD_GATES,
}


def test_at_06_7_baseline_values(session):
    assert baseline_profile().settings == EXPECTED
    assert validate_settings(EXPECTED, "baseline") == []
    ensure_baseline(session)
    assert ensure_baseline(session).settings == EXPECTED
    assert len(profiles.list_profiles(session)) == 1


def exploratory(session, changes, name="p1"):
    ensure_baseline(session)
    return save(session, clone(get_profile(session, BASELINE_ID), changes, name, "owner"))


def test_at_06_8_and_9_loosened_rule(session):
    made = exploratory(session, {"dsr.min": 0.5, "sizing.risk_per_trade": 0.05})
    assert made.status == "exploratory" and made.parent_id == BASELINE_ID
    with pytest.raises(ProfileError) as err:
        promote(session, made.id, "owner", "because I want to")
    assert any("sizing.risk_per_trade" in v for v in err.value.violations)
    assert get_profile(session, made.id).status == "exploratory"


def test_at_06_10_promote_judgement_change(session):
    made = exploratory(session, {"dsr.min": 0.90})
    done = promote(session, made.id, "owner", "lower bar for a documented reason")
    assert done.status == "official" and done.promoted_by == "owner"
    audit = session.query(ValidationAudit).one()
    assert (audit.profile_id, audit.after) == (made.id, {"status": "official"})
    with pytest.raises(ProfileError):
        promote(session, made.id, "owner", "a second promotion attempt")


def test_at_06_11_short_reason(session):
    made = exploratory(session, {"dsr.min": 0.90})
    with pytest.raises(ProfileError):
        promote(session, made.id, "owner", "abc")


@pytest.mark.parametrize("changes", [
    {"nope": 1}, {"dsr.min": "high"}, {"mc.n_iter": 999}, {"wfa.trade_floor": {"1d": 1}},
    {"timescale.frames": ["1w"]}, {"gates.hard": ["nope"]}, {"regime.require_both": 1},
    {"costs.profile_overrides": {"binance:spot": {"slippage_bps": -1}}}, {"wfa.grid_cap": 40},
])
def test_invalid_settings(session, changes):
    with pytest.raises(ProfileError):
        clone(baseline_profile(), changes, "x", "owner")


@pytest.mark.parametrize("changes", [
    {"mc.n_iter": 5000}, {"dof.max_ratio": 0.2}, {"timescale.frames": ["1d"]},
    {"timescale.min_positive": 1}, {"regime.require_both": False}, {"sizing.kelly_fraction": 1.0},
])
def test_rules_may_only_tighten_when_official(session, changes):
    made = exploratory(session, changes)
    with pytest.raises(ProfileError):
        promote(session, made.id, "owner", "a long enough reason")


def test_tighter_rules_can_be_official(session):
    made = exploratory(session, {"mc.n_iter": 20000, "dof.max_ratio": 0.05})
    assert promote(session, made.id, "owner", "a long enough reason").status == "official"


def test_profile_values_cannot_be_mutated_through_get():
    profile = baseline_profile()
    profile.get("wfa.trade_floor")["1d"] = 0
    assert profile.settings["wfa.trade_floor"]["1d"] == 10
    with pytest.raises(Exception):
        profile.status = "official"


def test_duplicate_profile_name(session):
    exploratory(session, {})
    with pytest.raises(ProfileError):
        exploratory(session, {})
