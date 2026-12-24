"""Spread estimators for 1-minute trade bars of one option contract over one session.

o, h, l, c, v: option bars on printed minutes; m: minute numbers; S: underlying minute bars
(c, h, l) aligned to the same minutes.
"""
import numpy as np


def hedged_pairs(m, c, Sc):
    """Adjacent printed minutes: option change, underlying change, minute index of the later."""
    adj = np.diff(m) == 1
    dO, dS = np.diff(c)[adj], np.diff(Sc)[adj]
    return dO, dS, m[1:][adj]


def delta(dO, dS):
    den = float(np.dot(dS, dS))
    return float(np.dot(dO, dS) / den) if den > 0 else 0.0


def roll_terms(m, c, Sc, beta):
    """Products e_t * e_{t-1} of hedged changes over three consecutive printed minutes."""
    dO, dS, mm = hedged_pairs(m, c, Sc)
    e = dO - beta * dS
    adj = np.diff(mm) == 1
    return (e[1:] * e[:-1])[adj]


def adjusted_range(h, l, Sh, Sl, v, beta, min_volume):
    busy = v >= min_volume
    return np.maximum((h - l)[busy] - abs(beta) * (Sh - Sl)[busy], 0.0)


def gap_to_minute_end(p_printed):
    """Expected time (minutes) from a printed minute's last trade to its end, for Poisson trades
    with the rate implied by the share of minutes that printed."""
    p = min(max(p_printed, 1e-6), 1 - 1e-9)
    lam = -np.log(1 - p)
    return 1 / lam - np.exp(-lam) / (1 - np.exp(-lam))


def intercept_spread(covs, xs, weights):
    """Weighted regression cov = a + b x; spread = 2 sqrt(-a)."""
    w = np.asarray(weights, float); x = np.asarray(xs, float); y = np.asarray(covs, float)
    W = w.sum(); xm, ym = (w * x).sum() / W, (w * y).sum() / W
    b = (w * (x - xm) * (y - ym)).sum() / (w * (x - xm) ** 2).sum()
    a = ym - b * xm
    return (2 * np.sqrt(-a) if a < 0 else 0.0), a, b
