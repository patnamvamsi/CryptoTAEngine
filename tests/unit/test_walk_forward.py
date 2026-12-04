import dataclasses

import numpy as np
import pandas as pd
import pytest

from market import bars as bars_module
from strategies.signals.registry import SIGNAL_REGISTRY, ParamSpec, grid
from tests.helpers.db import sqlite_sessions
from tests.helpers.synth import gbm_bars, regime_bars
from validation import wfa as wfa_module
from validation.ledger import count_trials, list_trials, record_trial
from validation.profiles import baseline_profile, clone
from validation.windows import InsufficientSpan, build_windows, is_months, require_windows
from validation.wfa import walk_forward

BASE = baseline_profile()
SHORT = clone(BASE, {"wfa.is_years_min": 1, "dof.max_ratio": 0.2}, "short", "test")
DONCHIAN = SIGNAL_REGISTRY["donchian_breakout"]
DATA_START, END = "2017-08-17", "2026-01-01"


@pytest.fixture(autouse=True)
def _fresh_cache():
    bars_module.clear_cache()
    yield


def test_at_08_1_in_sample_length():
    assert [is_months(d, BASE) for d in (64, 129, 105, 207)] == [24, 48, 36, 72]


@pytest.mark.parametrize("name,months,count,first", [
    ("donchian_breakout", 24, 12, "2020-01-01"), ("ma_cross", 24, 12, "2020-01-01"),
    ("tsmom", 48, 8, "2022-01-01"), ("kestner_volume_reversal", 36, 10, "2021-01-01"),
    ("oscillator_regime", 72, 3, "2024-07-01"),
])
def test_at_08_2_and_3_window_table(name, months, count, first):
    meta = SIGNAL_REGISTRY[name]
    assert is_months(meta.dof_used, BASE) == months
    windows = build_windows(DATA_START, END, months, 6, meta.warmup_days)
    assert len(windows) == count and windows[0].oos_start == pd.Timestamp(first)
    assert windows[-1].oos_end == pd.Timestamp(END)
    for a, b in zip(windows, windows[1:]):
        assert a.oos_end == b.oos_start
    for w in windows:
        assert w.is_end == w.oos_start and w.is_start == w.is_end - pd.DateOffset(months=months)
        assert w.is_start - pd.Timedelta(days=meta.warmup_days) >= pd.Timestamp(DATA_START)


def test_at_08_4_one_window_is_not_enough():
    windows = build_windows("2023-04-01", END, 24, 6, 60)
    assert len(windows) == 1
    with pytest.raises(InsufficientSpan, match="insufficient_span"):
        require_windows(windows)


def make_bars(seed=5):
    return regime_bars([(250, 0.004, 0.03), (150, -0.004, 0.03)] * 3, seed=seed)


WINDOWS = build_windows("2020-01-01", "2023-04-01", 12, 6, 60)


def run(bars, windows=WINDOWS, meta=DONCHIAN, ledger=None):
    return walk_forward(meta, bars, windows, "binance", "1d", SHORT, ledger, engine="reference")


@pytest.fixture(scope="module")
def baseline_run():
    return run(make_bars())


def perturbed(bars, mask, seed):
    out = bars.copy()
    noise = np.random.default_rng(seed).uniform(0.5, 2.0, int(mask.sum()))
    for column in ("open", "high", "low", "close"):
        out.loc[mask, column] = out.loc[mask, column] * noise
    return out


@pytest.mark.parametrize("i", [0, 1, 2])
def test_at_08_5_oos_never_influences_its_parameters(baseline_run, i):
    bars = make_bars()
    window = WINDOWS[i]
    mask = (bars.index >= window.oos_start) & (bars.index < window.oos_end)
    changed = run(perturbed(bars, mask, i))
    for k in range(i + 1):
        assert changed.windows[k]["params"] == baseline_run.windows[k]["params"]
        assert changed.windows[k]["is_sharpe"] == baseline_run.windows[k]["is_sharpe"]


def test_at_08_6_later_bars_change_nothing_earlier(baseline_run):
    bars = make_bars()
    changed = run(perturbed(bars, bars.index >= WINDOWS[1].oos_end, 9))
    for k in (0, 1):
        assert changed.windows[k] == baseline_run.windows[k]
    assert changed.windows[3] != baseline_run.windows[3]


def test_at_08_7_stitched_series(baseline_run):
    gate = baseline_run.gate
    assert len(gate.daily) == sum(w.oos_days for w in WINDOWS)
    assert gate.daily.index.is_unique and gate.daily.index.is_monotonic_increasing
    for result, window in zip(baseline_run.oos_results, WINDOWS):
        assert result.equity.index[0] == window.oos_start
        assert result.daily.index[-1] == window.oos_end - pd.Timedelta(days=1)
        # starts flat: unless a position was opened at the first open, day one is untouched
        if not (result.trades and result.trades[0].entry_ts == window.oos_start):
            assert result.equity.iloc[0] == result.initial
        for t in result.trades:
            assert window.oos_start <= t.entry_ts < t.exit_ts < window.oos_end
    assert len(gate.trades) == sum(len(r.trades) for r in baseline_run.oos_results) > 0
    assert gate.equity.iloc[-1] == pytest.approx(10_000 * np.prod(1 + gate.daily))


def test_at_08_8_each_segment_uses_its_own_best(baseline_run):
    for result, record in zip(baseline_run.oos_results, baseline_run.windows):
        assert result.params == record["params"]
    assert baseline_run.param_stability["entry_days"]["bests"] == [r["params"]["entry_days"]
                                                                   for r in baseline_run.windows]
    assert baseline_run.variants_tested == 25 and baseline_run.preset == "IS 12m / OOS 6m"
    assert baseline_run.candidate_params in grid(DONCHIAN)


def test_at_08_9_tie_takes_first_grid_combo(monkeypatch):
    monkeypatch.setattr(wfa_module, "sharpe_of", lambda result, exchange: 1.0)
    assert run(make_bars(), WINDOWS[:2]).windows[0]["params"] == grid(DONCHIAN)[0]


def test_no_in_sample_trades_falls_back_to_defaults():
    flat = make_bars()
    flat[["open", "high", "low", "close"]] = 100.0
    out = run(flat, WINDOWS[:2])
    assert out.windows[0]["flags"] == ["no_is_trades"]
    assert out.windows[0]["params"] == {"entry_days": 40, "exit_days": 20}
    assert out.wfe is None and out.gate.trades == []


def test_at_08_10_grid_limit():
    big = dataclasses.replace(DONCHIAN, params=(ParamSpec("entry_days", 40, tuple(range(20, 50)), "days"),
                                                ParamSpec("exit_days", 20, (20,), "days")))
    with pytest.raises(ValueError, match="30"):
        run(make_bars(), meta=big)
    with pytest.raises(ValueError):
        walk_forward(DONCHIAN, make_bars(), WINDOWS, "binance", "1d",
                     clone(BASE, {"wfa.grid_cap": 10}, "cap", "x"), engine="reference")


def test_at_08_11_ledger_rows():
    session = sqlite_sessions()()

    def write(params, context, sharpe):
        record_trial(session, strategy=DONCHIAN.id, symbol="BTCUSDT", exchange="binance", timeframe="1d",
                     params=params, context=context, sharpe_net=sharpe)

    run(make_bars(), ledger=write)
    assert count_trials(session, "BTCUSDT") == 25
    assert {t.context for t in list_trials(session, "BTCUSDT")} == {"wfa_is"}
    run(make_bars(), ledger=write)
    assert count_trials(session, "BTCUSDT") == 25


def test_backtrader_and_reference_walk_forward_agree():
    bars = gbm_bars(900, seed=8, freq="1D", drift_daily=0.001)
    windows = build_windows("2020-01-01", "2022-06-01", 12, 6, 126)
    meta = SIGNAL_REGISTRY["tsmom"]
    a = walk_forward(meta, bars, windows, "binance", "1d", SHORT, engine="reference")
    b = walk_forward(meta, bars, windows, "binance", "1d", SHORT, engine="backtrader")
    assert [w["params"] for w in a.windows] == [w["params"] for w in b.windows]
    np.testing.assert_allclose(a.gate.daily.values, b.gate.daily.values, atol=1e-8)


def test_window_records_carry_profit_factor(baseline_run):
    for result, record in zip(baseline_run.oos_results, baseline_run.windows):
        gains = sum(t.ret for t in result.trades if t.ret > 0)
        losses = -sum(t.ret for t in result.trades if t.ret < 0)
        if losses:
            assert record["oos_pf"] == pytest.approx(gains / losses)
