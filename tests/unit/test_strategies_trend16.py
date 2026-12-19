"""File 16 trend batch: TR-03 momentum_20, TR-08 ma_single/ma_dual/ma_triple, TR-23 keltner_trend,
TR-16 macd_cross. AT-S (a)-(f) plus each entry's check; AT-16.1 / AT-16.2."""
import numpy as np
import pytest

from execution_sim.simulate import decision_trace, run_model
from strategies.signals import keltner_trend, ma_pruitt
from strategies.signals.registry import SIGNAL_REGISTRY, create, grid
from tests.helpers.synth import bars_from_closes, gbm_bars

TREND16_IDS = ["momentum_20", "ma_single", "ma_dual", "ma_triple", "keltner_trend", "macd_cross"]


def model(name, params=None, tf="1d"):
    return create(name, params or {}, "binance", tf, unchecked=True)


def trace(name, params, bars, tf="1d"):
    return decision_trace(model(name, params, tf), bars).tolist()


# --- (a) fixtures and entry checks ---

def test_momentum_20_tr04_fixture():
    assert trace("momentum_20", {"lookback_days": 3},
                 bars_from_closes([10, 11, 12, 11, 13, 14, 13, 12, 11, 15])) == [0, 0, 0, 1, 1, 1, 1, 0, 0, 1]


def test_ma_single_fixture():
    # sma3 = -, -, 11, 11.33, 12, 12.67, 13.33, 13, 12, 12.67
    assert trace("ma_single", {"n_days": 3},
                 bars_from_closes([10, 11, 12, 11, 13, 14, 13, 12, 11, 15])) == [0, 0, 1, 0, 1, 1, 0, 0, 0, 1]


def test_ma_dual_fixture(monkeypatch):
    monkeypatch.setattr(ma_pruitt, "DUAL_PAIRS", ((2, 4),))
    closes = [10, 11, 12, 13, 14, 13, 12, 11, 10, 11, 12, 13]
    assert trace("ma_dual", {"fast_days": 2, "slow_days": 4}, bars_from_closes(closes)) == \
        [0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 1, 1]


TRIPLE_CLOSES = [20, 19, 18, 17, 16, 15, 14, 15, 16, 17, 18, 19, 20, 18, 21, 22]


def test_ma_triple_enters_only_on_the_cross_bar_with_both_conditions(monkeypatch):
    # (2,3,5): S crosses M on bar 8 but M (15) < L (15.2): no entry, and no entry later while S
    # stays above M. S dips under M on bar 14 and crosses back on bar 15 with S 21.5, M 20.33 > L 20.
    monkeypatch.setattr(ma_pruitt, "TRIPLE_SETS", ((2, 3, 5),))
    params = {"short_days": 2, "mid_days": 3, "long_days": 5}
    ind = model("ma_triple", params).prepare(bars_from_closes(TRIPLE_CLOSES))
    assert ind["s"][8] > ind["m"][8] and ind["prev_s"][8] <= ind["prev_m"][8] and ind["m"][8] < ind["l"][8]
    assert trace("ma_triple", params, bars_from_closes(TRIPLE_CLOSES)) == [0] * 15 + [1]
    assert trace("ma_triple", params, bars_from_closes(TRIPLE_CLOSES + [15])) == [0] * 15 + [1, 0]


def test_ma_triple_atr_stop(monkeypatch):
    # bar 16 closes 21.5: S 21.75 > M 21.5, so only the stop (0.1 x ATR2 at entry) can exit
    monkeypatch.setattr(ma_pruitt, "TRIPLE_SETS", ((2, 3, 5),))
    params = {"short_days": 2, "mid_days": 3, "long_days": 5, "atr_days": 2}
    bars = bars_from_closes(TRIPLE_CLOSES + [21.5])
    assert trace("ma_triple", dict(params, stop_atr=0.1), bars) == [0] * 15 + [1, 0]
    assert trace("ma_triple", dict(params, stop_atr=10.0), bars) == [0] * 15 + [1, 1]


def test_keltner_bands_and_fresh_cross():
    rng = np.random.default_rng(4)
    closes = np.concatenate([100 + rng.normal(0, 0.3, 30), [104, 106, 107, 106.5, 101, 99]])
    bars = bars_from_closes(closes, spread=0.2)
    params = {"ma_days": 10, "k": 1.0}
    ind = model("keltner_trend", params).prepare(bars)
    h, l, c = (bars[k].to_numpy() for k in ("high", "low", "close"))
    lo, mid, up = keltner_trend.keltner(h, l, c, 10, 1.0)
    np.testing.assert_allclose(ind["mid"], mid, equal_nan=True)
    np.testing.assert_allclose(up - mid, mid - lo, equal_nan=True)
    out = trace("keltner_trend", params, bars)
    fresh = [i for i in range(1, len(c)) if c[i] > up[i] and c[i - 1] <= up[i - 1]]
    first = out.index(1)
    assert first in fresh and first >= 30                 # enters on a fresh cross of the upper band
    exit_bar = next(i for i in range(first + 1, len(c)) if c[i] < mid[i])
    assert out[first:exit_bar] == [1] * (exit_bar - first) and out[exit_bar] == 0


def test_macd_sign_follows_histogram():
    bars = gbm_bars(400, seed=7, freq="1D")
    ind = model("macd_cross").prepare(bars)
    out = np.array(trace("macd_cross", {}, bars))
    ok = ~np.isnan(ind["hist"])
    np.testing.assert_array_equal(out[ok], (ind["hist"][ok] > 0).astype(int))
    assert out[ok].min() == 0 and out[ok].max() == 1


# --- (d) invalid parameters ---

@pytest.mark.parametrize("name,params", [
    ("momentum_20", {"lookback_days": 21}),
    ("ma_single", {"n_days": 201}),
    ("ma_dual", {"fast_days": 9, "slow_days": 49}),          # not a book pair
    ("ma_dual", {"fast_days": 49, "slow_days": 19}),
    ("ma_triple", {"short_days": 9, "mid_days": 199, "long_days": 399}),
    ("keltner_trend", {"ma_days": 59}),
    ("macd_cross", {"slow_days": 30}),
])
def test_invalid_parameters(name, params):
    with pytest.raises(ValueError):
        create(name, params, "binance", "1d")


def test_grids_are_the_book_sets():
    assert [len(grid(SIGNAL_REGISTRY[n])) for n in TREND16_IDS] == [1, 4, 3, 2, 1, 1]


# --- (b) causality ---

@pytest.mark.parametrize("name", TREND16_IDS)
def test_causality(name):
    fresh = lambda: create(name, {}, "binance", "4h")
    bars = gbm_bars(5000, seed=1, freq="4h")
    full = decision_trace(fresh(), bars)
    np.testing.assert_array_equal(decision_trace(fresh(), bars.iloc[:3000]), full[:3000])
    altered = bars.copy()
    altered.iloc[3000:] = altered.iloc[3000:] * 3.0
    np.testing.assert_array_equal(decision_trace(fresh(), altered)[:3000], full[:3000])
    ind, partial = fresh().prepare(bars), fresh().prepare(bars.iloc[:3000])
    for key in ind:
        np.testing.assert_allclose(partial[key], ind[key][:3000], rtol=1e-12, atol=1e-9, equal_nan=True)
    from validation.manifest import record_pass
    record_pass(name)


# --- (c) reference/backtrader parity ---

@pytest.mark.parametrize("name", TREND16_IDS)
def test_parity(name):
    bars = gbm_bars(6000, seed=3, freq="4h")
    built = lambda: create(name, {}, "binance", "4h")
    start = bars.index[max(1500, built().n(SIGNAL_REGISTRY[name].warmup_days) + 10)]
    a = run_model(built(), bars, engine="reference", trade_start=start)
    b = run_model(built(), bars, engine="backtrader", trade_start=start)
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert b.final == pytest.approx(a.final, rel=1e-6)
    assert a.trades, "parity must compare real trades"


@pytest.mark.parametrize("name", TREND16_IDS)
def test_constructs_within_warmup(name):
    meta = SIGNAL_REGISTRY[name]
    built = create(name, {}, "binance", "1h")
    assert built.warmup_days() == meta.warmup_days
    ind = built.prepare(gbm_bars((meta.warmup_days + 2) * 24, seed=1))
    for key, values in ind.items():
        assert not np.isnan(values[-1]), (name, key)


# --- AT-16.1 / AT-16.2 ---

def test_at_16_1_built_ids_carry_catalogue_ids():
    expected = {"momentum_20": "TR-03", "ma_single": "TR-08", "ma_dual": "TR-08", "ma_triple": "TR-08",
                "keltner_trend": "TR-23", "macd_cross": "TR-16"}
    assert {n: SIGNAL_REGISTRY[n].catalogue_id for n in TREND16_IDS} == expected


def test_at_16_2_unbuilt_ids_are_absent():
    for unbuilt in ("donchian_pct_stop", "momentum_blend", "momentum_12_1", "vol_breakout_1d", "cci_trend"):
        assert unbuilt not in SIGNAL_REGISTRY
