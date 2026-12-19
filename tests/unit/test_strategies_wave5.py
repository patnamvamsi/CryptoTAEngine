"""File 15 (wave 5): statistical arbitrage and relative value on two legs.

AT-15.1-15.9, plus the engine pieces they rely on: funding on legs, reversals as separate
trades, pair symbols through the registry, ledger, API and validation pipeline.
"""
import json

import numpy as np
import pandas as pd
import pytest

from execution_sim.costs import PreflightError, resolve_cost_profile
from execution_sim.multi import simulate_multi
from strategies.signals.registry import MULTI_IDS, SIGNAL_REGISTRY, TARGET_IDS, create, grid, order_level
from strategies.signals.statarb import (build_spread, fit_pair, half_life, legs_from_symbol, sigma_changes)

WAVE5_IDS = ["statarb_pairs", "rv_stretch_100", "rv_stoch", "rv_rsi"]
FREE = resolve_cost_profile("binance", "perp", {"commission_bps": 0, "slippage_bps": 0, "funding_bps_per_day": 0})
PERP = resolve_cost_profile("binance", "perp")


def frame(log_close, start="2018-01-01"):
    close = np.exp(np.asarray(log_close, dtype="float64"))
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "volume": 1.0},
                        index=pd.date_range(start, periods=len(close), name="timestamp"))


def cointegrated(n=2000, seed=3, hl=5.0, noise=0.02):
    """ln a = 0.5 + 1.5 ln b + OU(half-life hl days); b a random walk (AT-15.1)."""
    rng = np.random.default_rng(seed)
    lb = np.log(100) + np.cumsum(rng.normal(0, noise, n))
    k = np.log(2) / hl
    ou = np.zeros(n)
    for t in range(1, n):
        ou[t] = ou[t - 1] * (1 - k) + rng.normal(0, noise)
    return 0.5 + 1.5 * lb + ou, lb


def pair_frames(n=2000, seed=3):
    la, lb = cointegrated(n, seed)
    return {"A": frame(la), "B": frame(lb)}


def model(name, params=None, legs=("A", "B")):
    return create(name, params, "binance", "1d", legs=legs)


# --- registry ------------------------------------------------------------------------------
def test_wave5_registered_as_two_leg_market_neutral():
    assert MULTI_IDS == sorted(WAVE5_IDS)
    for name in WAVE5_IDS:
        meta = SIGNAL_REGISTRY[name]
        assert meta.legs == 2 and meta.market_neutral and not meta.long_only
        assert meta.venue_fit == ("binance",)
        assert name not in TARGET_IDS and not order_level(meta)
    assert [SIGNAL_REGISTRY[i].dof_used for i in WAVE5_IDS] == [258, 103, 18, 16]
    assert [len(grid(SIGNAL_REGISTRY[i])) for i in WAVE5_IDS] == [6, 1, 1, 1]


def test_legs_are_required_and_ordered():
    assert legs_from_symbol("ethusdt|BTCUSDT") == ("ETHUSDT", "BTCUSDT")
    for bad in ("BTCUSDT", "A|A", "A|B|C", "|B"):
        with pytest.raises(ValueError):
            legs_from_symbol(bad)
    with pytest.raises(ValueError):
        create("rv_rsi", None, "binance", "1d")                      # no legs
    with pytest.raises(ValueError):
        create("tsmom", None, "binance", "1d", legs=("A", "B"))      # one-series strategy
    with pytest.raises(ValueError):
        create("rv_rsi", None, "zerodha", "1d", legs=("A", "B"))     # no NSE short costing yet
    with pytest.raises(ValueError):
        model("statarb_pairs", {"entry_z": 1.5, "exit_z": 1.5})      # exit must be below entry


def test_perp_profile_has_owner_defaults():
    assert (PERP.commission_bps, PERP.slippage_bps, PERP.funding_bps_per_day) == (10, 5, 3)


# --- spread machinery ------------------------------------------------------------------------
def test_spreads_and_sigma_of_changes():
    a, b = np.array([2.0, 4.0, 8.0]), np.array([1.0, 1.0, 2.0])
    assert np.allclose(build_spread(a, b, "log_ratio"), np.log(a / b))
    assert np.allclose(build_spread(a, b, "regression", 1.5, 0.1), np.log(a) - 1.5 * np.log(b) - 0.1)
    with pytest.raises(ValueError):
        build_spread(a, b, "regression")
    x = np.cumsum(np.random.default_rng(1).normal(size=300))
    got = sigma_changes(x, 100)
    assert np.isnan(got[99]) and got[100] == pytest.approx(np.std(np.diff(x)[:100], ddof=1))


# --- AT-15.1 / 15.2: fit and screen ------------------------------------------------------------
def test_at_15_1_synthetic_pair_fit():
    la, lb = cointegrated()
    fit = fit_pair(la, lb, 1)
    assert fit["beta"] == pytest.approx(1.5, abs=0.05)
    assert fit["screen"] == "pass" and fit["coint_p"] < 0.05
    assert 3 <= fit["half_life_days"] <= 8


def test_at_15_2_random_walk_pairs_rarely_pass():
    rng = np.random.default_rng(15)
    passes = 0
    for _ in range(100):
        la = np.cumsum(rng.normal(0, 0.02, 252))
        lb = np.cumsum(rng.normal(0, 0.02, 252))
        passes += fit_pair(la, lb, 1)["screen"] == "pass"
    assert passes <= 12


def test_half_life_of_ou():
    la, lb = cointegrated(n=5000, seed=8, hl=10)
    k, hl = half_life(la - 1.5 * lb - 0.5)
    assert k < 0 and 7 < hl < 14


# --- AT-15.3: coefficients frozen on training data ---------------------------------------------
def test_at_15_3_frozen_coefficients():
    frames = pair_frames()
    start = frames["A"].index[600]
    base = model("statarb_pairs")
    simulate_multi(base, frames, trade_start=start, cost=FREE)
    altered = {k: v.copy() for k, v in frames.items()}
    altered["A"].iloc[600:, :4] *= np.random.default_rng(2).uniform(0.7, 1.3, (len(altered["A"]) - 600, 1))
    other = model("statarb_pairs")
    simulate_multi(other, altered, trade_start=start, cost=FREE)
    for key in ("beta", "c", "mu", "sd", "coint_p"):
        assert base.run_report[key] == other.run_report[key]
    assert base.run_report["train_end"] < str(start)


# --- AT-15.4: positive at zero cost; exits by the rule -------------------------------------------
def test_at_15_4_pairs_profit_and_exit_rule():
    frames = pair_frames()
    total, exits = 0.0, 0
    for start in range(252, 2000 - 182, 182):           # 6-month segments after a 252-day fit
        seg = {k: v.iloc[start - 252:start + 182] for k, v in frames.items()}
        m = model("statarb_pairs")
        result = simulate_multi(m, seg, trade_start=seg["A"].index[252], cost=FREE)
        assert m.run_report["screen"] == "pass"
        total += result.final - result.initial
        z = pd.Series(build_spread(seg["A"]["close"], seg["B"]["close"], "regression",
                                   m.run_report["beta"], m.run_report["c"]) - m.run_report["mu"],
                      index=seg["A"].index) / m.run_report["sd"]
        for t in result.trades:
            decided = seg["A"].index[seg["A"].index.get_loc(pd.Timestamp(t.exit_ts)) - 1]
            if decided >= seg["A"].index[-3]:
                continue                                   # segment-end close
            exits += 1
            assert abs(z[decided]) < 0.5 or np.sign(z[decided]) == t.side or z[decided] == 0
    assert total > 0 and exits > 10


# --- AT-15.5: failed screen ---------------------------------------------------------------------
def test_at_15_5_failed_screen_no_trades():
    rng = np.random.default_rng(21)
    frames = {"A": frame(np.log(100) + np.cumsum(rng.normal(0, 0.03, 700))),
              "B": frame(np.log(50) + np.cumsum(rng.normal(0, 0.03, 700)))}
    m = model("statarb_pairs")
    result = simulate_multi(m, frames, trade_start=frames["A"].index[300], cost=PERP)
    assert m.run_report["screen"] == "fail" and m.run_report["reason"]
    assert result.trades == [] and result.diagnostics["model"]["screen"] == "fail"
    short = model("statarb_pairs")
    simulate_multi(short, frames, trade_start=frames["A"].index[10], cost=PERP)
    assert short.run_report["screen"] == "fail" and "training bars" in short.run_report["reason"]


# --- AT-15.6: rv_stretch on one injected excursion ---------------------------------------------------
def test_at_15_6_rv_stretch_one_excursion():
    rng = np.random.default_rng(5)
    n = 400
    lb = np.log(100) + np.cumsum(rng.normal(0, 0.01, n))
    x = rng.normal(0, 0.001, n)                     # log ratio: tiny noise around 0
    x[250:256] = [-0.02, -0.03, -0.03, -0.02, -0.01, 0.0]
    frames = {"A": frame(lb + x), "B": frame(lb)}
    result = simulate_multi(model("rv_stretch_100"), frames, trade_start=frames["A"].index[150], cost=FREE)
    assert len(result.trades) == 1
    t = result.trades[0]
    assert t.side == 1 and pd.Timestamp(t.entry_ts) == frames["A"].index[251]   # signal at 250, next open
    assert pd.Timestamp(frames["A"].index[252]) < pd.Timestamp(t.exit_ts) <= frames["A"].index[258]


# --- AT-15.7: rv_rsi reversal sequence ------------------------------------------------------------
def test_at_15_7_rv_rsi_reversals():
    n = 300
    lb = np.full(n, np.log(100.0))
    x = np.zeros(n)
    x[30:60] = -0.002 * np.arange(1, 31)          # falling ratio: RSI low -> long
    x[60:120] = x[59] + 0.002 * np.arange(1, 61)  # rising: RSI high -> short
    x[120:200] = x[119] - 0.002 * np.arange(1, 81)  # falling again -> long
    x[200:] = x[199]
    frames = {"A": frame(lb + x), "B": frame(lb)}
    result = simulate_multi(model("rv_rsi"), frames, trade_start=frames["A"].index[20], cost=FREE)
    assert [t.side for t in result.trades] == [1, -1, 1]
    for prev, nxt in zip(result.trades, result.trades[1:]):
        assert prev.exit_ts == nxt.entry_ts         # reverse only: no flat gap


# --- AT-15.8: leg accounting --------------------------------------------------------------------------
@pytest.mark.parametrize("name", WAVE5_IDS)
def test_at_15_8_leg_accounting(name):
    frames = pair_frames()
    result = simulate_multi(model(name), frames, trade_start=frames["A"].index[400], cost=PERP)
    assert result.trades
    assert result.final - result.initial == pytest.approx(sum(t.net_pnl for t in result.trades), rel=1e-9, abs=1e-6)
    funding = sum(t.funding for t in result.trades)
    assert funding == pytest.approx(result.diagnostics["funding_paid"], rel=1e-9) and funding > 0
    m = model(name)
    detail = simulate_multi(m, frames, trade_start=frames["A"].index[400], cost=PERP)
    for t in detail.trades:
        assert t.net_pnl == pytest.approx(t.gross_pnl - t.slippage_cost - t.commission - t.funding, abs=1e-9)


def test_four_fills_per_round_trip_and_reversal_splits_trades():
    from execution_sim.multi import _Group
    frames = pair_frames(n=900)
    seen = []
    original = _Group.trade

    def spy(self):
        seen.append(len(self.fills))
        return original(self)
    _Group.trade = spy
    try:
        stretch = simulate_multi(model("rv_stretch_100"), frames, trade_start=frames["A"].index[200], cost=PERP)
        stretch_fills, seen[:] = list(seen), []
        stoch = simulate_multi(model("rv_stoch"), frames, trade_start=frames["A"].index[200], cost=PERP)
    finally:
        _Group.trade = original
    # rv_stretch goes flat between trades: 2 legs in + 2 legs out
    assert stretch.trades and stretch_fills == [4] * len(stretch.trades)
    # rv_stoch reverses: each reversal ends one trade and opens the next, still 4 fills each
    assert len(stoch.trades) > 3 and seen == [4] * len(stoch.trades)
    for prev, nxt in zip(stoch.trades, stoch.trades[1:]):
        assert prev.exit_ts == nxt.entry_ts and prev.side == -nxt.side


def test_funding_is_charged_on_the_short_leg_only():
    frames = {"A": frame(np.full(40, np.log(100.0))), "B": frame(np.full(40, np.log(50.0)))}

    class Hold(SIGNAL_REGISTRY["rv_rsi"].cls):
        def side(self, i, ind, held, state):
            return 1 if 5 <= i < 15 else 0
    cost = resolve_cost_profile("binance", "perp", {"commission_bps": 0, "slippage_bps": 0,
                                                    "funding_bps_per_day": 10})
    m = Hold(None, "binance", "1d")
    m.legs = ("A", "B")
    result = simulate_multi(m, frames, cost=cost)
    t = result.trades[0]
    held_days = t.bars_held
    assert held_days == 10
    # owner 2026-12-20: only the short leg (0.5 x equity) pays, 10 bps/day
    assert t.funding == pytest.approx(0.5 * 10_000 * 10 / 1e4 * held_days, rel=1e-3)
    assert result.final == pytest.approx(10_000 - t.funding, rel=1e-9)


# --- AT-15.9: causality -------------------------------------------------------------------------------
@pytest.mark.parametrize("name", WAVE5_IDS)
def test_at_15_9_causality(name):
    frames = pair_frames(n=1200, seed=4)
    start, cut = frames["A"].index[400], 900
    base = simulate_multi(model(name), frames, trade_start=start, cost=PERP)
    future = {k: v.copy() for k, v in frames.items()}
    rng = np.random.default_rng(9)
    for v in future.values():
        v.iloc[cut:, :4] = v.iloc[cut:, :4].to_numpy() * rng.uniform(0.5, 2.0, (len(v) - cut, 1))
    changed = simulate_multi(model(name), future, trade_start=start, cost=PERP)
    truncated = simulate_multi(model(name), {k: v.iloc[:cut + 5] for k, v in frames.items()},
                               trade_start=start, cost=PERP)
    upto = frames["A"].index[cut - 1]
    for other in (changed, truncated):
        assert np.allclose(base.equity[:upto].to_numpy(), other.equity[:upto].to_numpy(), rtol=0, atol=1e-9)
        before = [(t.entry_ts, t.side) for t in base.trades if pd.Timestamp(t.entry_ts) <= upto]
        assert before == [(t.entry_ts, t.side) for t in other.trades if pd.Timestamp(t.entry_ts) <= upto]
    assert any(pd.Timestamp(t.entry_ts) <= upto for t in base.trades), "the trace must contain trades"
    from validation.manifest import record_pass
    record_pass(name)


# --- ledger: a pair run counts trials on both legs -------------------------------------------------------
def test_pair_ledger_symbol_keeps_order_and_counts_both_legs():
    from tests.helpers.db import sqlite_sessions
    from validation import ledger
    session = sqlite_sessions()()
    for symbol in ("ETHUSDT|BTCUSDT", "BTCUSDT", "ETHUSDT", "XRPUSDT"):
        ledger.record_trial(session, strategy="tsmom", symbol=symbol, exchange="binance", timeframe="1d",
                            params={}, context="manual")
    assert ledger.count_trials(session, "ETHUSDT|BTCUSDT") == 3
    assert ledger.count_trials(session, "XRPUSDT") == 1
    assert {t.symbol for t in ledger.list_trials(session, "BTCUSDT")} == {"ETHUSDT|BTCUSDT", "BTCUSDT"}


# --- validation pipeline with two legs -------------------------------------------------------------------
class PairProvider:
    """Daily frames per symbol; serves the timeframe asked only when it is 1d."""

    def __init__(self, frames):
        self.frames = {k.upper(): v for k, v in frames.items()}
        self.calls = []

    def fetch_ohlcv(self, symbol, timeframe, start_date, end_date, exchange):
        self.calls.append((symbol, timeframe))
        if timeframe != "1d":
            raise ValueError(f"source bars are coarser than {timeframe}")
        bars = self.frames[symbol.upper()]
        return bars[(bars.index >= start_date) & (bars.index <= end_date)]

    def assess_coverage(self, exchange, symbol, start_date, end_date):
        from data.coverage import build_report
        bars = self.frames.get(symbol.upper())
        inside = 0 if bars is None else len(bars[(bars.index >= start_date) & (bars.index < end_date)])
        report = build_report(table_name=f"fake_{symbol}", exchange=exchange, symbol=symbol, start=start_date,
                              end=end_date, table_exists=bars is not None, actual_bars=0)
        share = inside / max((end_date - start_date).days, 1)
        report.actual_bars, report.coverage = int(share * report.expected_bars), min(1.0, share)
        report.reason = None if share >= 0.95 else "insufficient_coverage"
        return report


def pair_provider(seed=3):
    la, lb = cointegrated(n=2600, seed=seed)
    btc = frame(lb, start="2017-06-01")
    eth = frame(la - 4.0, start="2017-06-01")
    return PairProvider({"ETHUSDT": eth, "BTCUSDT": btc})


@pytest.fixture(autouse=True)
def _fresh_bar_cache():
    from market import bars as bars_module
    bars_module.clear_cache()
    yield


def run_pair_validation(strategy, symbol="ETHUSDT|BTCUSDT", monkeypatch=None, profile_changes=None, **over):
    from tests.helpers.db import sqlite_sessions
    from tests.helpers.validation_setup import queued_run, short_profile
    from validation import pipeline
    sessions = sqlite_sessions()
    session = sessions()
    profile = short_profile(session, **(profile_changes or {}))
    if monkeypatch:
        monkeypatch.setattr(pipeline, "causality_status", lambda s: None)
    run_id = queued_run(session, profile, strategy=strategy, symbol=symbol, **over)
    provider = pair_provider()
    report = pipeline.run_validation(run_id, sessions, provider, engine="reference")
    return report, sessions, provider


def test_pair_validation_runs_end_to_end(monkeypatch):
    report, sessions, provider = run_pair_validation("rv_rsi", monkeypatch=monkeypatch,
                                                     start="2019-01-01", end="2023-12-31")
    assert report["status"] == "completed", report["error_message"]
    legs = report["sample_disclosure"]["legs"]
    assert legs["legs"] == ["ETHUSDT", "BTCUSDT"] and legs["cost_profile"] == "binance:perp"
    assert legs["funding_bps_per_day"] == 3 and legs["funding_paid"] > 0
    assert legs["regime_series"] == "BTCUSDT"
    assert report["benchmark"]["beta"] == 0.0 and report["benchmark"]["bh_total_return"] == 0.0
    assert report["sample_disclosure"]["intrabar_replay"] is None
    gates = {g["gate"]: g["status"] for g in report["gates"]}
    assert gates["benchmark"] in ("PASS", "FAIL")
    from validation.store import TrialLedger
    symbols = {r.symbol for r in sessions().query(TrialLedger)}
    assert "ETHUSDT|BTCUSDT" in symbols and "ETHUSDT" in symbols     # strategy trials; breakout on leg a
    assert {s for s, _ in provider.calls} >= {"ETHUSDT", "BTCUSDT"}
    json.dumps(report, allow_nan=False)


def test_pairs_validation_reports_insufficient_span(monkeypatch):
    # baseline DoF rule (owner 2026-12-12: keep it): 258 dof needs ~7 years in sample
    report, _, _ = run_pair_validation("statarb_pairs", monkeypatch=monkeypatch,
                                       profile_changes={"dof.max_ratio": 0.10, "wfa.is_years_min": 2},
                                       start="2019-01-01", end="2023-12-31")
    assert report["status"] == "failed" and "window" in report["error_message"].lower()


@pytest.mark.parametrize("strategy,symbol", [("rv_rsi", "ETHUSDT"), ("tsmom", "ETHUSDT|BTCUSDT")])
def test_validation_preflight_checks_leg_count(strategy, symbol, monkeypatch):
    report, _, _ = run_pair_validation(strategy, symbol=symbol, monkeypatch=monkeypatch,
                                       start="2019-01-01", end="2023-12-31")
    assert report["status"] == "failed" and "symbol" in report["error_message"]


# --- D-05: stored funding rates ------------------------------------------------------------------
def _hold_model(days):
    class Hold(SIGNAL_REGISTRY["rv_rsi"].cls):
        def side(self, i, ind, held, state):
            return 1 if days[0] <= i < days[1] else 0
    m = Hold(None, "binance", "1d")
    m.legs = ("A", "B")
    return m


def test_short_leg_receives_stored_positive_funding_and_falls_back_before_the_series():
    frames = {"A": frame(np.full(40, np.log(100.0))), "B": frame(np.full(40, np.log(50.0)))}
    index = frames["A"].index
    # three events a day, 1 bp each, starting on bar 10 (bars 5-9 are before the series)
    events = pd.date_range(index[10], index[-1], freq="8h")
    funding = {"B": pd.Series(1e-4, index=events)}
    cost = resolve_cost_profile("binance", "perp", {"commission_bps": 0, "slippage_bps": 0,
                                                    "funding_bps_per_day": 10})
    result = simulate_multi(_hold_model((5, 15)), frames, cost=cost, funding=funding)
    t = result.trades[0]
    short_notional = 0.5 * 10_000
    flat = short_notional * 10 / 1e4 * 4          # bars 6-9 held before the series: flat 10 bps/day
    stored = short_notional * 3e-4 * 6            # bars 10-15: received 3 bp/day
    assert t.funding == pytest.approx(flat - stored, rel=1e-3)
    assert result.diagnostics["funding_source"] == {"A": "flat", "B": "stored"}
    assert result.diagnostics["funding_flat_bars"] == 4
    assert result.final == pytest.approx(10_000 - t.funding, rel=1e-9)


def test_events_are_assigned_to_the_bar_that_contains_them():
    from execution_sim.multi import _funding_by_bar
    index = pd.date_range("2024-01-01", periods=3, freq="1D")
    series = pd.Series([1.0, 2.0, 4.0, 8.0], index=pd.to_datetime(
        ["2024-01-01 00:00:00", "2024-01-01 16:00:00", "2024-01-02 08:00:00.002", "2024-01-05 00:00:00"], format="ISO8601"))
    summed, covered = _funding_by_bar({"X": series}, ["X"], index, 1)["X"]
    assert list(summed) == [3.0, 4.0, 0.0] and covered.all()


def test_pair_validation_uses_stored_funding(monkeypatch):
    provider = pair_provider()
    events = pd.date_range("2017-06-01", "2026-01-01", freq="8h")
    provider.fetch_funding = lambda symbol, start, end: pd.Series(
        1e-4, index=events[(events >= start) & (events < end)])
    from tests.helpers.db import sqlite_sessions
    from tests.helpers.validation_setup import queued_run, short_profile
    from validation import pipeline
    monkeypatch.setattr(pipeline, "causality_status", lambda s: None)
    sessions = sqlite_sessions()
    session = sessions()
    run_id = queued_run(session, short_profile(session), strategy="rv_rsi", symbol="ETHUSDT|BTCUSDT",
                        start="2019-01-01", end="2023-12-31")
    report = pipeline.run_validation(run_id, sessions, provider, engine="reference")
    assert report["status"] == "completed", report["error_message"]
    legs = report["sample_disclosure"]["legs"]
    assert set(legs["funding_source"].values()) == {"stored 8-hourly rates (D-05)"}
    assert legs["funding_flat_bars"] == 0 and legs["funding_paid"] < 0      # shorts received 3 bp/day
