import numpy as np
import pytest

from indicators import core
from indicators.rolling_daily import apply_daily, rolling_daily_ohlcv
from tests.helpers.synth import bars_from_closes, gbm_bars

NAN = np.nan


def close_to(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-9, equal_nan=True)


def test_at_03_1_rsi():
    close_to(core.rsi([1, 2, 3, 2, 3, 4], 3), [NAN, NAN, NAN, 66.6666666667, 77.7777777778, 85.1851851852])


def test_at_03_2_prior_max():
    close_to(core.prior_max([1, 5, 2, 3], 2), [NAN, NAN, 5, 5])


def test_at_03_3_and_4_percent_b():
    close_to(core.percent_b([10, 10, 10, 10, 9], 5, 2)[-1], 0.0)
    close_to(core.percent_b([10, 10, 10, 10, 11], 5, 2)[-1], 1.0)


def test_at_03_5_atr():
    c = np.full(30, 100.0)
    out = core.atr(c + 1, c - 1, c, 14)
    assert np.isnan(out[:14]).all()
    close_to(out[14:], 2.0)


def test_at_03_6_adx_rising():
    c = np.arange(60.0) + 100
    adx, plus, minus = core.adx(c + 1, c - 1, c, 14)
    assert (plus[40:] > minus[40:]).all()
    close_to(minus[40:], 0.0)
    close_to(adx[40:], 100.0)
    assert np.isnan(adx[:27]).all() and not np.isnan(adx[27])


@pytest.mark.parametrize("level", [5.0, 0.1, 1234.567])
def test_at_03_7_flat_series(level):
    x = np.full(40, level)
    close_to(core.stoch(x, x, x, 14, 3, 3)[0][-1], 50.0)
    close_to(core.cci(x, x, x, 20)[-1], 0.0)
    close_to(core.percent_b(x, 20, 2)[-1], 0.5)


def test_hand_values():
    x = [1.0, 2.0, 4.0, 8.0]
    close_to(core.sma(x, 2), [NAN, 1.5, 3, 6])
    close_to(core.std(x, 2, ddof=0), [NAN, 0.5, 1, 2])
    close_to(core.rolling_min(x, 2), [NAN, 1, 2, 4])
    close_to(core.prior_min(x, 2), [NAN, NAN, 1, 2])
    close_to(core.lag(x, 1), [NAN, 1, 2, 4])
    close_to(core.momentum(x, 2), [NAN, NAN, 3, 6])
    close_to(core.simple_return(x, 1), [NAN, 1, 1, 1])
    close_to(core.true_range([10, 15], [8, 14], [9, 14.5]), [2, 6])
    close_to(core.ema([1, 2, 3, 4], 2), [NAN, 1.5, 2.5, 3.5])
    line, sig, hist = core.macd(np.arange(1.0, 11.0), 2, 4, 3)
    assert np.isnan(line[:3]).all() and np.isnan(sig[:5]).all() and not np.isnan(sig[5])
    close_to(hist, line - sig)


def test_at_03_8_apply_daily_identity():
    bars = gbm_bars(50, seed=2, freq="1D")
    close_to(apply_daily(lambda d: core.sma(d.close.values, 3), bars, 1), core.sma(bars.close.values, 3))


def test_at_03_9_apply_daily_phase():
    bars = gbm_bars(24 * 40, seed=3, freq="1h")
    out = apply_daily(lambda d: core.rsi(d.close.values, 14), bars, 24)
    for i in (700, 913, 959):
        phase = [k for k in range(23, i + 1) if k % 24 == i % 24]
        close_to(out[i], core.rsi(bars.close.values[phase], 14)[-1])
    assert np.isnan(out[:23]).all()


def test_rolling_daily_row():
    bars = bars_from_closes(np.arange(1.0, 11.0), freq="4h", spread=0.5)
    rd = rolling_daily_ohlcv(bars, 6)
    assert rd.iloc[4].isna().all()
    window = bars.iloc[2:8]
    assert rd.iloc[7].tolist() == [window.open.iloc[0], window.high.max(), window.low.min(), window.close.iloc[-1], 6.0]


def test_apply_daily_tuple_and_short_input():
    fn = lambda d: core.stoch(d.high.values, d.low.values, d.close.values, 2, 1, 1)
    k, d = apply_daily(fn, gbm_bars(100, seed=4), 24)
    assert len(k) == len(d) == 100
    k, d = apply_daily(fn, gbm_bars(10, seed=4), 24)
    assert np.isnan(k).all() and np.isnan(d).all()


def _all_functions(b):
    o, h, l, c, v = (b[k].to_numpy() for k in ("open", "high", "low", "close", "volume"))
    out = {
        "sma": core.sma(c, 20), "std": core.std(c, 20, ddof=1),
        "prior_max": core.prior_max(c, 20), "prior_min": core.prior_min(c, 20),
        "rolling_max": core.rolling_max(c, 20), "rolling_min": core.rolling_min(c, 20),
        "lag": core.lag(c, 5), "momentum": core.momentum(c, 5), "simple_return": core.simple_return(c, 5),
        "true_range": core.true_range(h, l, c), "atr": core.atr(h, l, c, 14),
        "rsi": core.rsi(c, 14), "ema": core.ema(c, 12),
        "percent_b": core.percent_b(c, 20, 2), "cci": core.cci(h, l, c, 20),
    }
    for name, values in (("stoch", core.stoch(h, l, c, 14, 3, 3)), ("bollinger", core.bollinger(c, 20, 2)),
                         ("adx", core.adx(h, l, c, 14)), ("macd", core.macd(c, 12, 26, 9))):
        out.update({f"{name}{i}": part for i, part in enumerate(values)})
    rd = rolling_daily_ohlcv(b, 24)
    out.update({f"rd_{col}": rd[col].to_numpy() for col in rd})
    out["apply_daily"] = apply_daily(lambda d: core.rsi(d.close.values, 14), b, 24)
    return out


def test_at_03_10_causality():
    bars = gbm_bars(600, seed=11)
    full, part = _all_functions(bars), _all_functions(bars.iloc[:400])
    for name, values in part.items():
        np.testing.assert_allclose(values, full[name][:400], rtol=1e-12, atol=1e-9, equal_nan=True, err_msg=name)
        assert (np.isnan(values) == np.isnan(full[name][:400])).all(), name
