"""1-D float arrays in, same length out, NaN until defined."""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from shared import indicators as shared_indicators


def _array(x) -> np.ndarray:
    return np.asarray(x, dtype="float64")


def _nan(n: int) -> np.ndarray:
    return np.full(n, np.nan)


def _rolling(x, n: int, reducer) -> np.ndarray:
    """reducer(windows) -> one value per window, window = x[t-n+1..t]."""
    x = _array(x)
    if n < 1:
        raise ValueError("window must be >= 1")
    out = _nan(len(x))
    if len(x) >= n:
        out[n - 1:] = reducer(sliding_window_view(x, n))
    return out


def sma(x, n: int) -> np.ndarray:
    return _rolling(x, n, lambda w: w.mean(axis=1))


def std(x, n: int, ddof: int) -> np.ndarray:
    return _rolling(x, n, lambda w: w.std(axis=1, ddof=ddof))


def rolling_max(x, n: int) -> np.ndarray:
    return _rolling(x, n, lambda w: w.max(axis=1))


def rolling_min(x, n: int) -> np.ndarray:
    return _rolling(x, n, lambda w: w.min(axis=1))


def lag(x, n: int) -> np.ndarray:
    x = _array(x)
    if n < 0:
        raise ValueError("lag must be >= 0")
    out = _nan(len(x))
    if n < len(x):
        out[n:] = x[: len(x) - n]
    return out


def prior_max(x, n: int) -> np.ndarray:
    return lag(rolling_max(x, n), 1)


def prior_min(x, n: int) -> np.ndarray:
    return lag(rolling_min(x, n), 1)


def momentum(x, n: int) -> np.ndarray:
    return _array(x) - lag(x, n)


def simple_return(x, n: int) -> np.ndarray:
    return _array(x) / lag(x, n) - 1.0


def true_range(h, l, c) -> np.ndarray:
    h, l, c = _array(h), _array(l), _array(c)
    out = h - l
    if len(c) > 1:
        prev = c[:-1]
        out[1:] = np.maximum.reduce([out[1:], np.abs(h[1:] - prev), np.abs(l[1:] - prev)])
    return out


def _wilder(x: np.ndarray, n: int, first: int) -> np.ndarray:
    """Seed = mean of x[first..first+n-1] placed at first+n-1, then Wilder recursion."""
    out = _nan(len(x))
    seed_at = first + n - 1
    if seed_at >= len(x):
        return out
    value = x[first: seed_at + 1].mean()
    out[seed_at] = value
    for t in range(seed_at + 1, len(x)):
        value = (value * (n - 1) + x[t]) / n
        out[t] = value
    return out


def atr(h, l, c, n: int) -> np.ndarray:
    return _wilder(true_range(h, l, c), n, first=1)


def _from_shared(values) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in values], dtype="float64")


def _skip_leading_nan(x: np.ndarray, fn) -> np.ndarray:
    out = _nan(len(x))
    defined = np.flatnonzero(~np.isnan(x))
    if len(defined):
        start = defined[0]
        out[start:] = fn(x[start:].tolist())
    return out


def rsi(c, n: int) -> np.ndarray:
    return _skip_leading_nan(_array(c), lambda v: _from_shared(shared_indicators.rsi(v, n)))


def ema(x, n: int) -> np.ndarray:
    return _skip_leading_nan(_array(x), lambda v: _from_shared(shared_indicators.ema(v, n)))


def stoch(h, l, c, n: int, k_smooth: int, d_smooth: int):
    c = _array(c)
    low, high = rolling_min(l, n), rolling_max(h, n)
    span = high - low
    with np.errstate(invalid="ignore", divide="ignore"):
        raw = np.where(span == 0, 50.0, 100.0 * (c - low) / span)
    slow_k = sma(raw, k_smooth)
    return slow_k, sma(slow_k, d_smooth)


def _flat_window(x, n: int) -> np.ndarray:
    """True where all n values are identical (rounding must not invent a width)."""
    return rolling_max(x, n) == rolling_min(x, n)


def bollinger(x, n: int, k: float):
    mid = sma(x, n)
    sd = np.where(_flat_window(x, n), 0.0, std(x, n, ddof=0))
    return mid - k * sd, mid, mid + k * sd


def percent_b(x, n: int, k: float) -> np.ndarray:
    x = _array(x)
    lower, _, upper = bollinger(x, n, k)
    width = upper - lower
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(width == 0, 0.5, (x - lower) / width)


def adx(h, l, c, n: int):
    """Wilder ADX. Returns (adx, plus_di, minus_di)."""
    h, l = _array(h), _array(l)
    size = len(h)
    plus_dm, minus_dm = np.zeros(size), np.zeros(size)
    if size > 1:
        up, down = h[1:] - h[:-1], l[:-1] - l[1:]
        plus_dm[1:] = np.where((up > down) & (up > 0), up, 0.0)
        minus_dm[1:] = np.where((down > up) & (down > 0), down, 0.0)
    tr = _wilder(true_range(h, l, c), n, first=1)
    plus, minus = _wilder(plus_dm, n, first=1), _wilder(minus_dm, n, first=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        plus_di = np.where(tr == 0, 0.0, 100.0 * plus / tr)
        minus_di = np.where(tr == 0, 0.0, 100.0 * minus / tr)
        total = plus_di + minus_di
        dx = np.where(total == 0, 0.0, 100.0 * np.abs(plus_di - minus_di) / total)
    return _wilder(dx, n, first=n), plus_di, minus_di


def cci(h, l, c, n: int) -> np.ndarray:
    tp = (_array(h) + _array(l) + _array(c)) / 3.0
    mean = sma(tp, n)
    deviation = _rolling(tp, n, lambda w: np.abs(w - w.mean(axis=1, keepdims=True)).mean(axis=1))
    deviation = np.where(_flat_window(tp, n), 0.0, deviation)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(deviation == 0, 0.0, (tp - mean) / (0.015 * deviation))


def macd(c, fast: int, slow: int, signal: int):
    """Returns (macd, signal, hist)."""
    line = ema(c, fast) - ema(c, slow)
    sig = ema(line, signal)
    return line, sig, line - sig
