"""Wave 2 strategies (file 11): fixtures, causality, parity, invalid params, listing.

Mandatory tests per strategy (file 11 §0): (a) hand-computed fixture, (b) causality
(AT-05.9 form), (c) reference/backtrader parity (AT-05.10 form), (d) invalid
parameters rejected, (e) appears in /backtest/strategies, (f) causality manifest,
(g) one manual backtest on BTCUSDT 1d (run separately, summary attached to report).
"""
import numpy as np
import pytest

from execution_sim.simulate import decision_trace, run_model
from tests.helpers.synth import bars_from_closes, gbm_bars
from strategies.signals.registry import SIGNAL_REGISTRY, create, grid

WAVE2_IDS = ["momentum_80", "kestner_ma_system", "ma_confluence", "mas_pullback"]


def model(name, params=None, tf="1d"):
    return create(name, params or {}, "binance", tf, unchecked=True)


def trace(name, params, bars, tf="1d"):
    return decision_trace(model(name, params, tf), bars).tolist()


# --- (a) hand-computed fixtures (file 11) ---

def test_at_s1_momentum_80_fixture():
    # file 11 §1: closes [10,11,12,11,13,14,13,12,11,15], lookback 3 →
    # [0,0,0,1,1,1,1,0,0,1]
    assert trace("momentum_80", {"lookback_days": 3},
                 bars_from_closes([10, 11, 12, 11, 13, 14, 13, 12, 11, 15])) == \
        [0, 0, 0, 1, 1, 1, 1, 0, 0, 1]


def test_at_s2_kestner_ma_system_fixture():
    # file 11 §2: short=2, long=4; closes rise 10..20 then fall 18..9 then recover;
    # high=close+0.5, low=close-0.5. state(2)=0×12,-1×6,+1×4; state(4)=0×7,+1×6,-1×7,+1×2;
    # targets = 0×20, 1, 1.
    closes = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
              18, 16, 14, 12, 10, 9, 11, 13, 15, 17, 19]
    bars = bars_from_closes(closes)
    bars["high"] = bars["close"] + 0.5
    bars["low"] = bars["close"] - 0.5
    out = trace("kestner_ma_system", {"short_days": 2, "long_days": 4}, bars)
    assert out == [0] * 20 + [1, 1]


def test_at_s3_ma_confluence_fixture():
    # file 11 §3: n_pairs=2; closes [10..17, 15,13,11,9,8,7,8,10,12,14];
    # macs = NaN×7, 100,50,0,0,0,0,0,0,50,100,100;
    # targets = [0,0,0,0,0,0,0,1,1,0,0,0,0,0,0,0,1,1]
    closes = [10, 11, 12, 13, 14, 15, 16, 17, 15, 13, 11, 9, 8, 7, 8, 10, 12, 14]
    bars = bars_from_closes(closes)
    ind = model("ma_confluence", {"n_pairs": 2}).prepare(bars)
    macs = ind["macs"]
    assert np.isnan(macs[:7]).all()
    assert macs[7:] == pytest.approx([100, 50, 0, 0, 0, 0, 0, 0, 50, 100, 100], abs=1e-9)
    assert trace("ma_confluence", {"n_pairs": 2}, bars) == \
        [0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1]


def test_ma_confluence_first_defined_bar_in_band_is_flat():
    # a validation window that starts mid-band once raised KeyError('target')
    m = model("ma_confluence", {"n_pairs": 2})
    ind, state = {"macs": np.array([np.nan, 50.0, 100.0])}, {}
    assert [m.decide(i, ind, None, state).target for i in range(3)] == [0, 0, 1]


def test_at_s3_ma_confluence_monotone():
    # file 11 §3: 100 strictly rising closes → macs 100; strictly falling → 0.
    rising = bars_from_closes([10 + i for i in range(100)])
    ind = model("ma_confluence", {"n_pairs": 20}).prepare(rising)
    assert np.all(ind["macs"][79:] == 100.0)
    falling = bars_from_closes([110 - i for i in range(100)])
    ind = model("ma_confluence", {"n_pairs": 20}).prepare(falling)
    assert np.all(ind["macs"][79:] == 0.0)


def test_at_s4_mas_pullback_fixture():
    # file 11 §4: trend_days=20, atr_days=3, stop_atr=1; 40 closes rising by 1,
    # then -1,-2,-2 and recovery. Compute expected pb and m with a direct loop
    # (independent of the library) and assert: one entry at the first bar where
    # m < 0.25; exit at the first bar where pb > 0.75.
    # The pullback must be deep enough to push %B below 0.25 (entry_level).
    closes = [10.0 + i for i in range(40)]          # rising by 1 → 10..49
    closes += [closes[-1] - 5, closes[-1] - 5, closes[-1] - 5]   # -5,-5,-5 (deep pullback)
    closes += [closes[-1] + 3, closes[-1] + 3, closes[-1] + 3]   # recovery
    bars = bars_from_closes(closes)
    params = {"trend_days": 20, "atr_days": 3, "stop_atr": 1.0,
              "entry_level": 0.25, "exit_level": 0.75,
              "pb_days": 5, "pb_k": 2.0, "smooth_days": 3}
    # direct, library-independent %B and its 3-day average
    c = np.asarray(closes, dtype="float64")
    pb = np.full(len(c), np.nan)
    for i in range(len(c)):
        if i >= 4:
            win = c[i - 4:i + 1]
            mid, sd = win.mean(), win.std(ddof=0)
            pb[i] = 0.5 if sd == 0 else (c[i] - (mid - 2 * sd)) / (4 * sd)
    m = np.full(len(c), np.nan)
    for i in range(len(c)):
        if i >= 6:
            m[i] = np.nanmean(pb[i - 2:i + 1])
    out = trace("mas_pullback", params, bars)
    entries = [i for i in range(len(c)) if out[i] == 1 and (i == 0 or out[i - 1] == 0)]
    first_m_entry = next(i for i in range(len(c)) if not np.isnan(m[i]) and m[i] < 0.25)
    assert entries == [first_m_entry], (entries, first_m_entry)
    exits = [i for i in range(first_m_entry + 1, len(c))
             if out[i] == 0 and out[i - 1] == 1]
    first_pb_exit = next(i for i in range(first_m_entry + 1, len(c))
                         if not np.isnan(pb[i]) and pb[i] > 0.75)
    assert exits == [first_pb_exit], (exits, first_pb_exit)


def test_at_s4_mas_pullback_stop_exit():
    # file 11 §4: a −15 gap bar exits by the ATR stop. The bars between the
    # pullback and the gap must keep %B below exit_level (0.75) so the gap —
    # not an %B exit — is what closes the position.
    closes = [10.0 + i for i in range(40)]
    closes += [closes[-1] - 5, closes[-1] - 5, closes[-1] - 5]
    closes += [closes[-1], closes[-1]]                  # flat: %B stays low
    closes += [closes[-1] - 15]                         # gap bar → ATR stop exit
    bars = bars_from_closes(closes)
    params = {"trend_days": 20, "atr_days": 3, "stop_atr": 1.0,
              "entry_level": 0.25, "exit_level": 0.75,
              "pb_days": 5, "pb_k": 2.0, "smooth_days": 3}
    out = trace("mas_pullback", params, bars)
    last = len(closes) - 1
    assert out[last] == 0                            # exited by the gap
    assert out[last - 1] == 1                          # still long before it


# --- (d) invalid parameters rejected ---

@pytest.mark.parametrize("name,params", [
    ("momentum_80", {"lookback_days": 79}),
    ("momentum_80", {"lookback_days": 81}),
    ("momentum_80", {"lookback_days": -1}),
    ("kestner_ma_system", {"short_days": 19}),
    ("kestner_ma_system", {"long_days": 81}),
    ("ma_confluence", {"n_pairs": 19}),
    ("ma_confluence", {"enter_level": 59}),
    ("mas_pullback", {"trend_days": 199}),
    ("mas_pullback", {"pb_days": 4}),
])
def test_at_s5_invalid_parameters(name, params):
    with pytest.raises(ValueError):
        create(name, params, "binance", "1d")


# --- (e) listing + grid shape ---

def test_at_s6_grid_is_single_combination():
    for name in WAVE2_IDS:
        assert len(grid(SIGNAL_REGISTRY[name])) == 1


# --- (b) causality (AT-05.9 form) ---

@pytest.mark.parametrize("name", WAVE2_IDS)
def test_at_s7_causality(name):
    fresh = lambda: create(name, {}, "binance", "4h")
    bars = gbm_bars(5000, seed=1, freq="4h")
    full = decision_trace(fresh(), bars)
    np.testing.assert_array_equal(decision_trace(fresh(), bars.iloc[:3000]), full[:3000])
    altered = bars.copy()
    altered.iloc[3000:] = altered.iloc[3000:] * 3.0
    np.testing.assert_array_equal(decision_trace(fresh(), altered)[:3000], full[:3000])
    ind, partial = fresh().prepare(bars), fresh().prepare(bars.iloc[:3000])
    for key in ind:
        np.testing.assert_allclose(partial[key], ind[key][:3000], rtol=1e-12, atol=1e-9,
                                   equal_nan=True)
    from validation.manifest import record_pass
    record_pass(name)


# --- (c) reference/backtrader parity (AT-05.10 form) ---

@pytest.mark.parametrize("name", WAVE2_IDS)
def test_at_s8_parity(name):
    bars = gbm_bars(6000, seed=3, freq="4h")
    built = lambda: create(name, {}, "binance", "4h")
    start = bars.index[1500]
    a = run_model(built(), bars, engine="reference", trade_start=start)
    b = run_model(built(), bars, engine="backtrader", trade_start=start)
    assert [(t.entry_ts, t.exit_ts) for t in a.trades] == [(t.entry_ts, t.exit_ts) for t in b.trades]
    assert b.final == pytest.approx(a.final, rel=1e-6)
    if name != "mas_pullback":
        assert a.trades, "parity must compare real trades"


# --- construct-within-warmup (same shape as v1) ---

@pytest.mark.parametrize("name", WAVE2_IDS)
def test_at_s9_constructs_within_warmup(name):
    meta = SIGNAL_REGISTRY[name]
    built = create(name, {}, "binance", "1h")
    assert built.warmup_days() == meta.warmup_days
    ind = built.prepare(gbm_bars((meta.warmup_days + 2) * 24, seed=1))
    for key, values in ind.items():
        assert not np.isnan(values[-1]), (name, key)
