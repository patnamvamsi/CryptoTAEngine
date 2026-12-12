"""Wave 5 (file 15): statistical arbitrage and relative value on two series.

Every model here is a ``MultiSignalModel`` over two legs ``(a, b)``; legs come from the
request ("A|B", in that order). Position +1 = long the spread = long ``a``, short ``b``.
Indicators on a spread use closes only (high = low = close).

Owner decisions 2026-12-12 (DEC-13, wave 5):
- log-ratio spreads trade each leg at 0.5 of equity, dollar neutral (ADAPT);
- the pairs hedge ratio is fitted by OLS on log prices (ADAPT; Chan uses prices).
Short legs cost the ``binance:perp`` profile (3 bps/day funding, owner 2026-12-12).
"""
from __future__ import annotations

import math
from typing import Mapping, Optional

import numpy as np
import pandas as pd

from execution_sim.multi import MultiSignalModel
from indicators import core
from strategies.signals.base import ParamSpec, defaults_of

LOG_RATIO_WEIGHT = 0.5

# SA-01 fixed values (15 §1)
TRAIN_DAYS = 252
ADF_P = 0.05
HALF_LIFE_MAX_DAYS = 20


# --- spread construction (15 §0) -------------------------------------------------------
def build_spread(a, b, kind: str, beta: Optional[float] = None, c: Optional[float] = None) -> np.ndarray:
    """``log_ratio``: ln(a/b). ``regression``: ln a - beta*ln b - c (logs: ADAPT, approved)."""
    a = np.asarray(a, dtype="float64")
    b = np.asarray(b, dtype="float64")
    if kind == "log_ratio":
        return np.log(a / b)
    if kind == "regression":
        if beta is None or c is None:
            raise ValueError("regression spread needs beta and c from training data")
        return np.log(a) - beta * np.log(b) - c
    raise ValueError(f"unknown spread kind {kind!r}")


def sigma_changes(x, n: int) -> np.ndarray:
    """Standard deviation of the last ``n`` one-bar changes of ``x`` (``sigma100`` for n=100)."""
    x = np.asarray(x, dtype="float64")
    change = np.full(len(x), np.nan)
    change[1:] = np.diff(x)
    return core.std(change, n, ddof=1)


def half_life(s) -> tuple:
    """(k, half-life in bars) from Δs regressed on s[-1] with an intercept. hl = -ln2 / k."""
    s = np.asarray(s, dtype="float64")
    lagged, delta = s[:-1], np.diff(s)
    design = np.column_stack([np.ones_like(lagged), lagged])
    k = float(np.linalg.lstsq(design, delta, rcond=None)[0][1])
    return k, (-math.log(2) / k if k < 0 else math.inf)


def fit_pair(log_a, log_b, bars_per_day: float) -> dict:
    """OLS log a = c + beta log b on training data, cointegration and half-life screen."""
    from statsmodels.tsa.stattools import coint

    log_a = np.asarray(log_a, dtype="float64")
    log_b = np.asarray(log_b, dtype="float64")
    design = np.column_stack([np.ones_like(log_b), log_b])
    c, beta = (float(v) for v in np.linalg.lstsq(design, log_a, rcond=None)[0])
    resid = log_a - beta * log_b - c
    p_value = float(coint(log_a, log_b)[1])
    k, hl_bars = half_life(resid)
    hl_days = hl_bars / bars_per_day
    fit = {"beta": beta, "c": c, "mu": float(resid.mean()), "sd": float(resid.std(ddof=1)),
           "coint_p": p_value, "k": k, "half_life_days": hl_days if math.isfinite(hl_days) else None,
           "train_bars": int(len(log_a))}
    reasons = []
    if not p_value < ADF_P:
        reasons.append(f"cointegration p {p_value:.4f} >= {ADF_P}")
    if not (k < 0 and hl_days < HALF_LIFE_MAX_DAYS):
        reasons.append(f"half-life {fit['half_life_days']} days not < {HALF_LIFE_MAX_DAYS} (k={k:.5f})")
    if not fit["sd"] > 0:
        reasons.append("residual standard deviation is zero")
    fit["screen"] = "fail" if reasons else "pass"
    fit["reason"] = "; ".join(reasons) or None
    return fit


# --- common machinery -----------------------------------------------------------------
class SpreadModel(MultiSignalModel):
    """Two legs; subclasses return the spread side (+1, 0, -1) wanted after the next open."""

    market_neutral = True
    legs = ("A", "B")

    def closes(self, frames):
        a, b = self.legs
        return (frames[a]["close"].to_numpy(dtype="float64"),
                frames[b]["close"].to_numpy(dtype="float64"))

    @staticmethod
    def held_side(weights: Mapping[str, float], first_leg: str) -> int:
        w = weights.get(first_leg, 0.0)
        return 0 if abs(w) < 1e-12 else (1 if w > 0 else -1)

    def leg_weights(self, side: int, ind) -> dict:
        a, b = self.legs
        if side == 0:
            return {a: 0.0, b: 0.0}
        return {a: side * LOG_RATIO_WEIGHT, b: -side * LOG_RATIO_WEIGHT}

    def decide(self, i, ind, weights, state):
        held = self.held_side(weights, self.legs[0])
        side = self.side(i, ind, held, state)
        return self.leg_weights(side, ind)

    def side(self, i, ind, held: int, state) -> int:
        raise NotImplementedError


# --- SA-01 statarb_pairs --------------------------------------------------------------
PAIRS_PARAMS = (ParamSpec("entry_z", 2.0, (1.5, 2.0, 2.5), "sd", float),
                ParamSpec("exit_z", 0.5, (0.5, 1.0), "sd", float))


def exit_below_entry(params) -> bool:
    return params["exit_z"] < params["entry_z"]


class StatArbPairs(SpreadModel):
    """Chan Ch.3/7, Wilmott Ch.13. Coefficients are fitted on the ``train_days`` before the
    first traded bar and frozen for the segment; a failed screen means no trades (recorded)."""

    id = "statarb_pairs"
    defaults = defaults_of(PAIRS_PARAMS)

    def validate(self):
        if not exit_below_entry(self.params):
            raise ValueError(f"{self.id}: exit_z must be below entry_z")

    def warmup_days(self):
        return TRAIN_DAYS

    def prepare(self, frames):
        a, b = self.closes(frames)
        start = int(getattr(self, "run_start_index", 0) or 0)
        first = max(0, start - self.n(TRAIN_DAYS))
        if start - first < 30:
            self.run_report = {"screen": "fail", "reason": f"only {start - first} training bars before the "
                               "first traded bar", "train_bars": start - first}
            return {"active": False}
        fit = fit_pair(np.log(a[first:start]), np.log(b[first:start]), self.bpd)
        index = getattr(self, "run_index", None)
        if index is not None:
            fit["train_start"], fit["train_end"] = str(index[first]), str(index[start - 1])
        self.run_report = fit
        if fit["screen"] != "pass":
            return {"active": False, "fit": fit}
        spread = build_spread(a, b, "regression", fit["beta"], fit["c"])
        return {"active": True, "fit": fit, "z": (spread - fit["mu"]) / fit["sd"]}

    def leg_weights(self, side, ind):
        a, b = self.legs
        if side == 0:
            return {a: 0.0, b: 0.0}
        # log regression: $1 of a is hedged by $beta of b; scaled to gross 1 (15 §0, logs)
        beta = ind["fit"]["beta"]
        gross = 1.0 + abs(beta)
        return {a: side / gross, b: -side * beta / gross}

    def side(self, i, ind, held, state):
        if not ind["active"]:
            return 0
        z = ind["z"][i]
        entry, exit_ = self.params["entry_z"], self.params["exit_z"]
        if np.isnan(z):
            return held
        if held == 0:
            return 1 if z < -entry else (-1 if z > entry else 0)
        if abs(z) < exit_ or (held == 1 and z >= 0) or (held == -1 and z <= 0):
            return 0
        return held


# --- SA-03 rv_stretch_100 ---------------------------------------------------------------
STRETCH_PARAMS = (ParamSpec("lookback_days", 100, (100,), "days"),
                  ParamSpec("entry_s", 2.5, (2.5,), "sigma", float))
STRETCH_WARMUP = 101


class RvStretch100(SpreadModel):
    """Kestner Ch.9: log-ratio stretch from its 100-day mean in units of sigma100."""

    id = "rv_stretch_100"
    defaults = defaults_of(STRETCH_PARAMS)

    def warmup_days(self):
        return STRETCH_WARMUP

    def prepare(self, frames):
        a, b = self.closes(frames)
        x = build_spread(a, b, "log_ratio")
        n = self.n(self.params["lookback_days"])
        sigma = sigma_changes(x, n)
        with np.errstate(invalid="ignore", divide="ignore"):
            s = (x - core.sma(x, n)) / np.where(sigma > 0, sigma, np.nan)
        return {"s": s}

    def side(self, i, ind, held, state):
        s, entry = ind["s"][i], self.params["entry_s"]
        if np.isnan(s):
            return held
        if held == 0:
            return 1 if s < -entry else (-1 if s > entry else 0)
        if (held == 1 and s >= 0) or (held == -1 and s <= 0):
            return 0
        return held


# --- SA-04 rv_oscillator: rv_stoch, rv_rsi ----------------------------------------------
STOCH_PARAMS = (ParamSpec("k_len", 14, (14,), "days"), ParamSpec("k_smooth", 3, (3,), "days"),
                ParamSpec("lower", 20, (20,), "level"), ParamSpec("upper", 80, (80,), "level"))
RSI_PARAMS = (ParamSpec("rsi_len", 14, (14,), "days"), ParamSpec("lower", 35, (35,), "level"),
              ParamSpec("upper", 65, (65,), "level"))
OSC_WARMUP = 60


class RvStoch(SpreadModel):
    """Kestner Ch.9: slow %K(14,3) on the log ratio. Long when %K crosses back above 20,
    short when it crosses back below 80; always in the market once started (reverse only)."""

    id = "rv_stoch"
    defaults = defaults_of(STOCH_PARAMS)

    def warmup_days(self):
        return OSC_WARMUP

    def prepare(self, frames):
        a, b = self.closes(frames)
        x = build_spread(a, b, "log_ratio")
        k, _ = core.stoch(x, x, x, self.n(self.params["k_len"]), self.n(self.params["k_smooth"]), 1)
        return {"k": k}

    def side(self, i, ind, held, state):
        if i == 0:
            return held
        prev, now = ind["k"][i - 1], ind["k"][i]
        if np.isnan(prev) or np.isnan(now):
            return held
        if prev <= self.params["lower"] < now:
            return 1
        if prev >= self.params["upper"] > now:
            return -1
        return held


class RvRsi(SpreadModel):
    """Kestner Ch.9: RSI14 on the log ratio. Long below 35, short above 65; reverse only."""

    id = "rv_rsi"
    defaults = defaults_of(RSI_PARAMS)

    def warmup_days(self):
        return OSC_WARMUP

    def prepare(self, frames):
        a, b = self.closes(frames)
        x = build_spread(a, b, "log_ratio")
        return {"rsi": core.rsi(x, self.n(self.params["rsi_len"]))}

    def side(self, i, ind, held, state):
        r = ind["rsi"][i]
        if np.isnan(r):
            return held
        if r < self.params["lower"]:
            return 1
        if r > self.params["upper"]:
            return -1
        return held


def legs_from_symbol(symbol: str) -> tuple:
    """"ETHUSDT|BTCUSDT" -> ("ETHUSDT", "BTCUSDT"): order is kept (a first)."""
    legs = tuple(part.strip().upper() for part in symbol.split("|"))
    if len(legs) != 2 or not all(legs) or legs[0] == legs[1]:
        raise ValueError(f"a two-leg strategy needs symbol 'A|B' with two different legs, got {symbol!r}")
    return legs


def as_frame_dict(frames) -> dict:
    if isinstance(frames, pd.DataFrame):
        raise TypeError("two-leg strategies need a dict of frames, one per leg")
    return dict(frames)
