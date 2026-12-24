"""US equity-ETF options venue (``us_options``): defined-risk structures driven by a signal
strategy on the underlying.

Owner decisions 2026-12-23 (docs/research/2026-12-23-futures-options-backtest-rules.md,
decisions 4-6): defined risk only (O1-A), fills at the next print plus a modelled half-spread
(O2-A), no expiry closer than 2 days at entry. Contracts are chosen by days to expiry and
moneyness (O3-A); no pricing model yet (O7 later).

Source: CryptoMarketData's ``us_options_ohlcv`` (h0d4r1): 1-minute **trade** bars per contract
(underlying, expiry, right, strike), no quotes, strikes as traded. The underlying's bars are the
us_equity regular-hours series: adjusted for the signal, raw for strikes and intrinsic values.

How a run works (execution_sim/options_sim.py):
- The strategy runs on the underlying exactly as on us_equity. Each of its positions becomes
  one options structure, opened when the underlying position opens and closed when it closes.
- Bullish (long) positions: ``call_debit_spread`` (default), ``long_call`` or
  ``put_credit_spread``. Short positions take the mirror image (put debit spread, long put,
  call credit spread); no current single-series strategy goes short.
- Expiry: the listed expiry whose days to expiry (calendar) is nearest the middle of
  [dte_min, dte_max]. Strikes: nearest listed strike to the raw underlying close of the signal
  bar x (1 +/- otm_pct), the second leg width_pct further out. Only contracts that printed at
  least LIQUID_BARS bars and LIQUID_VOLUME contracts in the previous session are eligible; each
  leg must land within STRIKE_TOLERANCE of the underlying from its target (the second leg also
  within half the width), else the next-preferred expiry is tried. The early years of the data
  are thin (SPY 2019: ~45k contracts a day on the busiest monthly expiry), so this matters.
- Fill: each leg at the open of its first print within FILL_WINDOW after the decision, plus a
  half-spread against the trade: max(TICK, HALF_SPREAD_PCT x premium); SPY, QQQ and IWM trade
  in $0.01 increments at every price. A leg with no print in the window skips that bar: while the underlying position
  is open a structure is tried again at every bar's open (the research doc dropped the signal;
  a trader would keep trying - 2026-12-24). Exits take the first print at or after the decision
  (late exits are counted).
- Size: whole contracts, max loss per trade = risk_pct of equity, capped by free cash. Max loss
  is the debit, or width - credit, plus commissions.
- Expiry day: anything open is closed at 15:45 ET (12:45 on early-close days) at the first
  print from then; with no print it settles at intrinsic from the underlying's close. While the
  underlying position is still open the structure is rolled at the next bar.
- Early assignment of a short leg: a call at the last close before an ex-dividend date when its
  extrinsic value is below the dividend; a put when it is in the money with no extrinsic value
  left (both judged at a bar close on the leg's last print of that session). The whole
  structure then settles at intrinsic and the trade ends (max loss unchanged).
- Cash earns the US3M T-bill rate (decision 3); credit-spread collateral is cash and earns it.
- Splits inside the window are refused (SPY, QQQ and IWM have none since 2014).
"""
from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from data import us_market

US_OPTIONS = "us_options"
OPTIONS_TABLE = "us_options_ohlcv"
UNDERLYINGS = ("SPY", "QQQ", "IWM")      # liquid ETF chains first (research O1); single names later
FIRST_DATE = date(2014, 6, 2)            # first option prints in us_options_ohlcv (h0d4r1)
MULTIPLIER = 100
MIN_DTE = 2                              # owner decision 6
MAX_DTE = 120
FILL_WINDOW = timedelta(minutes=15)
STALE_MARK = timedelta(minutes=30)
LIQUID_BARS = 10
LIQUID_VOLUME = 200
STRIKE_TOLERANCE = 0.01                  # a leg's strike within 1% of the underlying of its target
HALF_SPREAD_PCT = 0.01                   # about the measured upper bound, 2015-21 (owner, 2026-12-24;
                                         # docs/research/2026-12-24-options-spread-measurement.md)
TICK = 0.01                              # penny pilot: every strike, every price
COST_STRESS = 2.0                        # the costs gate also needs net PF > 1 at this cost multiple
COMMISSION = 0.65                        # per contract per side
FEES = 0.03                              # exchange and regulatory, per contract per side
EXPIRY_CUTOFF = time(15, 45)
EARLY_CUTOFF = time(12, 45)
ASSIGN_PUT_EXTRINSIC = 0.01

BULLISH = ("call_debit_spread", "long_call", "put_credit_spread")
MIRROR = {"call_debit_spread": "put_debit_spread", "long_call": "long_put",
          "put_credit_spread": "call_credit_spread"}
CREDIT = ("put_credit_spread", "call_credit_spread")
PLAN_PREFIX = "opt_"


def is_options(exchange: Optional[str]) -> bool:
    return (exchange or "").lower() == US_OPTIONS


# ------------------------------------------------------------------ plan

@dataclass(frozen=True)
class OptionsPlan:
    """What to trade for each underlying position. Every field is a trial parameter (research
    O8): it is stored with the strategy's parameters in the trial ledger as ``opt_<name>``."""
    structure: str = "call_debit_spread"
    dte_min: int = 20
    dte_max: int = 45
    otm_pct: float = 0.0        # long leg (debit) or short leg (credit) distance from the money, %
    width_pct: float = 2.0      # spread width, % of the underlying (ignored by long_call)
    risk_pct: float = 10.0      # max loss per trade, % of equity

    def __post_init__(self):
        problems = []
        if self.structure not in BULLISH:
            problems.append(f"structure must be one of {', '.join(BULLISH)}")
        if not (isinstance(self.dte_min, int) and isinstance(self.dte_max, int)):
            problems.append("dte_min and dte_max must be whole days")
        elif not MIN_DTE <= self.dte_min <= self.dte_max <= MAX_DTE:
            problems.append(f"need {MIN_DTE} <= dte_min <= dte_max <= {MAX_DTE}")
        if not 0 <= self.otm_pct <= 20:
            problems.append("otm_pct must be in [0, 20]")
        if not 0.25 <= self.width_pct <= 20:
            problems.append("width_pct must be in [0.25, 20]")
        if not 0 < self.risk_pct <= 50:
            problems.append("risk_pct must be in (0, 50]")
        if problems:
            raise ValueError("options plan: " + "; ".join(problems))

    @property
    def legs(self) -> int:
        return 1 if self.structure == "long_call" else 2

    def structure_for(self, side: int) -> str:
        return self.structure if side > 0 else MIRROR[self.structure]

    def as_dict(self) -> dict:
        return {"structure": self.structure, "dte_min": self.dte_min, "dte_max": self.dte_max,
                "otm_pct": self.otm_pct, "width_pct": self.width_pct, "risk_pct": self.risk_pct}

    def as_params(self) -> dict:
        return {PLAN_PREFIX + k: v for k, v in self.as_dict().items()}

    @classmethod
    def from_dict(cls, values: Optional[dict]) -> "OptionsPlan":
        values = dict(values or {})
        unknown = sorted(set(values) - set(cls.__dataclass_fields__))
        if unknown:
            raise ValueError(f"options plan: unknown fields {unknown}")
        for name in ("dte_min", "dte_max"):
            if name in values and isinstance(values[name], float) and values[name] == int(values[name]):
                values[name] = int(values[name])
        for name in ("otm_pct", "width_pct", "risk_pct"):
            if name in values:
                values[name] = float(values[name])
        return cls(**values)


def split_params(params: Optional[dict]) -> Tuple[dict, Optional["OptionsPlan"]]:
    """(strategy parameters, plan) from a parameter dict that may carry ``opt_*`` keys."""
    params = dict(params or {})
    plan = {k[len(PLAN_PREFIX):]: params.pop(k) for k in list(params) if k.startswith(PLAN_PREFIX)}
    return params, (OptionsPlan.from_dict(plan) if plan else None)


# ------------------------------------------------------------------ prices and costs

def tick(price: float) -> float:
    return TICK


def half_spread(price: float, scale: float = 1.0) -> float:
    return max(tick(price), HALF_SPREAD_PCT * price) * scale


def intrinsic(right: str, strike: float, spot: float) -> float:
    return max(spot - strike, 0.0) if right == "C" else max(strike - spot, 0.0)


def cutoff_utc(expiry: date) -> datetime:
    """15:45 ET on expiry day (12:45 on an early close), naive UTC."""
    local = EARLY_CUTOFF if us_market.is_early_close(expiry) else EXPIRY_CUTOFF
    return pd.Timestamp(datetime.combine(expiry, local), tz=us_market.NY).tz_convert("UTC").tz_localize(None).to_pydatetime()


def rate_by_bar(rates: Sequence[Tuple[date, float]], index: pd.DatetimeIndex) -> np.ndarray:
    """Annual rate (fraction) in force at each bar: last value published on or before its date."""
    if not rates:
        return np.zeros(len(index))
    s = pd.Series([r for _, r in rates], index=pd.DatetimeIndex([pd.Timestamp(d) for d, _ in rates]),
                  dtype="float64").sort_index()
    s = s[~s.index.duplicated(keep="last")]
    days = pd.DatetimeIndex(index.normalize())
    unique = days.unique()
    by_day = s.reindex(s.index.union(unique)).sort_index().ffill().reindex(unique).fillna(0.0) / 100.0
    return by_day.reindex(days).to_numpy()


# ------------------------------------------------------------------ chain data

LIQUID_SQL = (f"SELECT expiry, \"right\", strike::float8, count(*) AS n, sum(volume)::float8 AS v "
              f"FROM {OPTIONS_TABLE} WHERE symbol = :symbol AND time >= :a AND time < :b "
              f"AND expiry >= :e0 AND expiry <= :e1 GROUP BY 1, 2, 3")
# Chunks of us_options_ohlcv are compressed and segmented by underlying only, so a query costs
# about 0.1 s per weekly chunk it touches whatever the filter (measured 2026-12-24): load every
# leg of a structure in one query, over [first needed day, expiry] only. strike is NUMERIC:
# compare as numeric (a float parameter would cast the column).
PRINTS_SQL = (f"SELECT DISTINCT ON (strike, time) strike::float8, time, open::float8, close::float8 "
              f"FROM {OPTIONS_TABLE} WHERE symbol = :symbol AND expiry = :expiry AND \"right\" = :right "
              f"AND strike = ANY(CAST(:strikes AS numeric[])) AND time >= :a AND time < :b ORDER BY strike, time")


@dataclass
class Prints:
    """1-minute trade bars of one contract: minute start (int64 ns, naive UTC), open, close."""
    times: np.ndarray
    opens: np.ndarray
    closes: np.ndarray

    def first(self, t0: datetime, t1: Optional[datetime]) -> Optional[Tuple[datetime, float]]:
        """First print starting in [t0, t1) (t1 None: no limit)."""
        i = int(np.searchsorted(self.times, pd.Timestamp(t0).value, side="left"))
        if i >= len(self.times):
            return None
        if t1 is not None and self.times[i] >= pd.Timestamp(t1).value:
            return None
        return pd.Timestamp(self.times[i]).to_pydatetime(), float(self.opens[i])

    def last(self, t: datetime) -> Optional[Tuple[datetime, float]]:
        """Close of the last print that ended by ``t``."""
        i = int(np.searchsorted(self.times, (pd.Timestamp(t) - pd.Timedelta(minutes=1)).value, side="right")) - 1
        if i < 0:
            return None
        return pd.Timestamp(self.times[i]).to_pydatetime(), float(self.closes[i])


class OptionsChain:
    """Cached chain queries for one underlying. ``execute(sql, params) -> rows``."""

    MAX_CONTRACTS = 4000

    def __init__(self, underlying: str, execute):
        self.underlying = underlying
        self._execute = execute
        self._liquid: Dict[date, pd.DataFrame] = {}
        self._prints: "OrderedDict[tuple, Tuple[date, Prints]]" = OrderedDict()
        self.queries = 0

    def __deepcopy__(self, memo):          # shared cache and connection, never copied with frame attrs
        return self

    def liquid(self, session_day: date) -> pd.DataFrame:
        """Contracts with at least LIQUID_BARS prints and LIQUID_VOLUME contracts in the regular
        session of ``session_day``, expiring MIN_DTE to MAX_DTE + 7 days after it."""
        if session_day not in self._liquid:
            a, b = us_market.session_bounds_utc(session_day)
            rows = self._execute(LIQUID_SQL, {"symbol": self.underlying, "a": a, "b": b,
                                              "e0": session_day + timedelta(days=1),
                                              "e1": session_day + timedelta(days=MAX_DTE + 7)})
            self.queries += 1
            f = pd.DataFrame([tuple(r) for r in rows], columns=["expiry", "right", "strike", "n", "v"])
            if len(f):
                f = f[(f["n"] >= LIQUID_BARS) & (f["v"] >= LIQUID_VOLUME)]
            self._liquid[session_day] = f.reset_index(drop=True)
        return self._liquid[session_day]

    def prints(self, expiry: date, right: str, strikes: Sequence[float], since: date) -> Dict[float, Prints]:
        """Prints of each strike from ``since`` (a session date) to the expiry, one query for the
        strikes not cached from that date already."""
        out, missing = {}, []
        for k in strikes:
            key = (expiry, right, float(k))
            hit = self._prints.get(key)
            if hit is not None and hit[0] <= since:
                self._prints.move_to_end(key)
                out[float(k)] = hit[1]
            else:
                missing.append(float(k))
        if missing:
            start = since
            for k in missing:                       # widen to anything cached later, keeping one range
                hit = self._prints.get((expiry, right, k))
                if hit is not None:
                    start = min(start, hit[0])
            a = us_market.session_bounds_utc(start)[0] - timedelta(hours=1)
            rows = self._execute(PRINTS_SQL, {"symbol": self.underlying, "expiry": expiry, "right": right,
                                              "strikes": [str(k) for k in missing], "a": a,
                                              "b": expiry + timedelta(days=1)})
            self.queries += 1
            grouped: Dict[float, list] = {k: [] for k in missing}
            for strike, ts, o, c in rows:
                grouped.setdefault(float(strike), []).append((ts, o, c))
            for k in missing:
                rs = grouped.get(k, [])
                times = np.array([(pd.Timestamp(r[0]).tz_convert("UTC").tz_localize(None) if pd.Timestamp(r[0]).tzinfo
                                   else pd.Timestamp(r[0])).value for r in rs], dtype="int64")
                p = Prints(times, np.array([float(r[1]) for r in rs]), np.array([float(r[2]) for r in rs]))
                self._prints[(expiry, right, k)] = (start, p)
                out[k] = p
            while len(self._prints) > self.MAX_CONTRACTS:
                self._prints.popitem(last=False)
        return out


# ------------------------------------------------------------------ terms carried on the bars

@dataclass(frozen=True)
class OptionsTerms:
    """What the options simulator needs, carried as ``bars.attrs['options']`` (as futures carry
    theirs): the raw underlying closes (strikes are raw), cash dividends by ex-date, T-bill rates,
    the chain, and the plan (attached by whoever runs the strategy)."""
    underlying: str
    raw_close: pd.Series                         # same index as the adjusted bars
    dividends: Tuple[Tuple[date, float], ...] = ()
    rates: Tuple[Tuple[date, float], ...] = ()
    splits: Tuple[date, ...] = ()
    chain: Optional[OptionsChain] = field(default=None, compare=False, repr=False)
    plan: Optional[OptionsPlan] = None

    def with_plan(self, plan: Optional[OptionsPlan]) -> "OptionsTerms":
        return replace(self, plan=plan)


def attach_plan(bars, plan: Optional[OptionsPlan]):
    """Put ``plan`` on the options terms of ``bars`` (a frame or {leg: frame}); returns bars."""
    frames = bars.values() if isinstance(bars, dict) else (bars,)
    for frame in frames:
        terms = frame.attrs.get("options")
        if terms is not None:            # a new dict: copies of a cached frame may share theirs
            frame.attrs = {**frame.attrs, "options": terms.with_plan(plan)}
    return bars
