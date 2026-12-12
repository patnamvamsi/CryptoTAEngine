"""Metadata, parameter grids and construction of signal strategies."""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from strategies.signals import (adx_di, bollinger_trend, breakout_atr_stop, divergence_index,
                                donchian, donchian_slope, kestner_ma_system, kestner_volume_reversal,
                                luxor, ma_confluence, ma_cross, mas_pullback, momentum_80,
                                momentum_surge, narrow_range_day, new_volatility_breakout,
                                oscillator_regime, saitta_sr, tsmom, turtle)
from strategies.signals.base import ParamSpec, SignalModel

# Part of the backtest cache key: bump whenever any signal strategy's behaviour changes.
REGISTRY_VERSION = "signal-1"
MAX_GRID = 25
EXCHANGE_TIMEFRAMES = {"binance": ("5m", "30m", "1h", "4h", "1d"), "zerodha": ("1d",)}


@dataclass(frozen=True)
class StrategyMeta:
    id: str
    name: str
    cls: type
    catalogue_id: str
    params: tuple
    constraints: tuple
    dof_used: int
    warmup_days: int
    rationale: str
    book_refs: str
    venue_fit: tuple
    regime: str               # "trend" | "counter_trend"
    timeframes: tuple = ("1h", "4h", "1d")
    long_only: bool = True
    window_unit: str = "days"


def _meta(module, cls, *, constraints=(), params=None, warmup_days=None, venue_fit=("binance", "zerodha"),
          **kw) -> StrategyMeta:
    return StrategyMeta(id=cls.id, cls=cls, params=module.PARAMS if params is None else params,
                        constraints=constraints,
                        warmup_days=module.WARMUP_DAYS if warmup_days is None else warmup_days,
                        venue_fit=venue_fit, **kw)


# Wave 4 (file 14): order-level, parameters in bars of one timeframe, binance only
# (tick sizes and intraday sessions are binance-specific here).
_W4 = dict(window_unit="bars", venue_fit=("binance",))


SIGNAL_REGISTRY: Dict[str, StrategyMeta] = {
    m.id: m for m in (
        _meta(donchian, donchian.DonchianBreakout, name="Donchian breakout", catalogue_id="TR-01",
              dof_used=64, regime="trend", rationale="Trends persist.",
              book_refs="Kestner 40/20 channel breakout on closes (1990-2001, gross, long/short in the book)"),
        _meta(ma_cross, ma_cross.MovingAverageCross, name="Moving average cross", catalogue_id="TR-07",
              constraints=(ma_cross.fast_below_slow,), dof_used=64, regime="trend",
              rationale="Trends persist.", book_refs="Strategy catalogue TR-07"),
        _meta(tsmom, tsmom.TimeSeriesMomentum, name="Time-series momentum", catalogue_id="TR-05",
              dof_used=129, regime="trend", rationale="Past return sign persists.",
              book_refs="Strategy catalogue TR-05"),
        _meta(kestner_volume_reversal, kestner_volume_reversal.KestnerVolumeReversal,
              name="Volume reversal (long)", catalogue_id="MR-01", dof_used=105, regime="counter_trend",
              rationale="A large fall on shrinking volume lacks participation and reverts.",
              book_refs="Kestner Ch.8 (Cooper). Book figures are long and short; this is long only"),
        _meta(oscillator_regime, oscillator_regime.OscillatorRegime, name="Oscillator with regime filter",
              catalogue_id="MR-02", dof_used=207, regime="counter_trend",
              rationale="Composite run to test whether negative oscillator results reproduce; expected to be rejected.",
              book_refs="Kestner oscillator results (negative)"),
        _meta(momentum_80, momentum_80.Momentum80, name="80-day momentum", catalogue_id="TR-04",
              dof_used=81, regime="trend", rationale="Past 80-day return sign persists.",
              book_refs="Kestner Ch.7 (Cooper). Book figures gross, long/short: futures Sharpe 1.01, stocks 0.43"),
        _meta(kestner_ma_system, kestner_ma_system.KestnerMaSystem, name="Kestner MA system",
              catalogue_id="TR-09", dof_used=166, regime="trend",
              rationale="Dual moving-average trend state (Kestner Ch.8).",
              book_refs="Kestner Ch.8 (Cooper). Book figures gross, long/short: futures Sharpe 0.95, stocks 0.44"),
        _meta(ma_confluence, ma_confluence.MaConfluence, name="MA confluence", catalogue_id="TR-10",
              dof_used=121, regime="trend", rationale="Moving-average pair confluence breadth.",
              book_refs="Kestner Ch.8 (Cooper). Book figures gross, long/short (stop-and-reverse): futures 0.87, stocks 0.51"),
        _meta(mas_pullback, mas_pullback.MasPullback, name="MAS pullback", catalogue_id="MR-10",
              dof_used=205, regime="counter_trend",
              rationale="Pullback inside the long trend; entry on smoothed-%B trough.",
              book_refs="Pruitt Ch.3. Book stop ($2,000/point) replaced by 3×ATR20 (ADAPT)"),
        _meta(breakout_atr_stop, breakout_atr_stop.BreakoutAtrStop, name="Breakout with ATR stop",
              catalogue_id="TR-02", dof_used=66, regime="trend",
              rationale="Donchian-style breakout with an ATR stop measured from entry.",
              book_refs="Kestner Ch.8. Stop is measured from entry (book text; the digest's 'trailing' is wrong)"),
        _meta(new_volatility_breakout, new_volatility_breakout.NewVolatilityBreakout,
              name="New volatility breakout", catalogue_id="TR-11", dof_used=120, regime="trend",
              rationale="Volatility-scaled momentum breakout with a trailing sigma exit.",
              book_refs="Kestner Ch.12. Book (19 futures, long/short): Sharpe .74, all 12 years profitable"),
        _meta(saitta_sr, saitta_sr.SaittaSr, name="Saitta SR phase", catalogue_id="TR-15",
              dof_used=24, regime="trend",
              rationale="Phase machine on rolling daily bars; enter above the prior phase top.",
              book_refs="Kestner Ch.8"),
        _meta(adx_di, adx_di.AdxDi, name="ADX/DI trend", catalogue_id="TR-18", dof_used=31,
              regime="trend", rationale="Enter on strong ADX with +DI dominance; weak-ADX fallback exit.",
              book_refs="Pruitt Ch.2"),
        _meta(bollinger_trend, bollinger_trend.BollingerTrend, name="Bollinger trend cross",
              catalogue_id="TR-22", dof_used=63, regime="trend",
              rationale="Fresh cross of the upper band; exit below the mid band.",
              book_refs="Pruitt Ch.2/3. Dollar-stop variants and TR-22b not built (ADAPT)"),
        _meta(divergence_index, divergence_index.DivergenceIndex, name="Divergence index",
              catalogue_id="MR-06", dof_used=44, regime="counter_trend",
              rationale="Enter on a negative divergence index while slow momentum is positive.",
              book_refs="Kestner Ch.8. Book: futures .73, stocks .40. Max hold is ours (ADAPT)"),
        _meta(donchian_slope, donchian_slope.DonchianSlope, name="Donchian with slope filter",
              catalogue_id="TR-19", dof_used=27, regime="trend", timeframes=("1d",), **_W4,
              rationale="Channel breakout only while the 14-bar regression slope is positive; ATR stop and trail.",
              book_refs="Pruitt Ch.7. Resting buy stop at the 20-bar high; long only"),
        _meta(turtle, turtle.TurtleS1, params=turtle.PARAMS_S1, warmup_days=turtle.WARMUP_S1,
              name="Turtle System 1", catalogue_id="TR-20", dof_used=25, regime="trend",
              timeframes=("1d",), **_W4,
              rationale="20-bar breakout, 10-bar exit, 2% money stop, skip the trade after a winner (LTLF).",
              book_refs="Pruitt Box 3.1. Pyramiding and N units not in the box, not built; long only"),
        _meta(turtle, turtle.TurtleS2, params=turtle.PARAMS_S2, warmup_days=turtle.WARMUP_S2,
              name="Turtle System 2", catalogue_id="TR-21", dof_used=58, regime="trend",
              timeframes=("1d",), **_W4,
              rationale="55-bar breakout, 20-bar exit, 2% money stop, no filter.",
              book_refs="Pruitt Box 3.2. Long only; short_exit_len not built"),
        _meta(momentum_surge, momentum_surge.MomentumSurge, name="Momentum surge", catalogue_id="TR-27",
              dof_used=7, regime="trend", timeframes=("1d",), **_W4,
              rationale="Buy stop 0.55 of the 3-bar average range above the close; exit 0.75 below.",
              book_refs="Pardo Ch.3. Book reverses; long only here"),
        _meta(luxor, luxor.Luxor, name="Luxor", catalogue_id="TR-17", constraints=(luxor.fast_below_slow,),
              dof_used=56, regime="trend", timeframes=("30m",), **_W4,
              rationale="MA-cross setup, buy stop above the cross bar inside 09:30-13:30 UTC, tight stop/trail/target.",
              book_refs="Tomasini & Jaekle Ch.3 (GBPUSD, $30 round turn). Offsets in ticks/ATR (ADAPT)"),
        _meta(narrow_range_day, narrow_range_day.NarrowRangeDay, name="Narrow range day",
              catalogue_id="MR-20", dof_used=17, regime="counter_trend", timeframes=("5m",), **_W4,
              rationale="After a narrow day, 2-unit buy stop above the open; scale out, breakeven, flat by day end.",
              book_refs="Pruitt Box 3.6. s = 0.25 x range (ADAPT); no initial stop, as boxed; long only"),
    )
}


def order_level(meta: StrategyMeta) -> bool:
    """True when the strategy runs on the order-level simulator only (DEC-15)."""
    c = meta.cls
    return bool(c.uses_orders or not c.long_only or c.max_units > 1 or c.session is not None)


TARGET_IDS = sorted(k for k, m in SIGNAL_REGISTRY.items() if not order_level(m))


def grid(meta: StrategyMeta) -> List[dict]:
    names = [p.name for p in meta.params]
    combos = [dict(zip(names, values))
              for values in itertools.product(*(p.grid for p in meta.params))]
    combos = [c for c in combos if all(rule(c) for rule in meta.constraints)]
    combos.sort(key=lambda c: tuple(c[n] for n in names))
    if len(combos) > MAX_GRID:
        raise ValueError(f"{meta.id}: grid has {len(combos)} combinations (max {MAX_GRID})")
    return combos


def create(strategy_id: str, params: Optional[dict], exchange: str, timeframe: str,
           unchecked: bool = False) -> SignalModel:
    """unchecked=True skips range and venue checks (unit tests only)."""
    if "+" in strategy_id:
        from strategies.signals.components import create_variant
        return create_variant(strategy_id, params, exchange, timeframe, unchecked)
    meta = SIGNAL_REGISTRY.get(strategy_id)
    if meta is None:
        raise ValueError(f"unknown signal strategy: {strategy_id}")
    if not unchecked and timeframe not in EXCHANGE_TIMEFRAMES.get(exchange, ()):
        raise ValueError(f"{strategy_id}: {exchange}/{timeframe} is not supported")
    model = meta.cls(params, exchange, timeframe)
    if not unchecked and timeframe not in meta.timeframes:
        raise ValueError(f"{strategy_id}: timeframe {timeframe} is not supported by this strategy "
                         f"(supported: {', '.join(meta.timeframes)})")
    if not unchecked:
        for spec in meta.params:
            value = model.params[spec.name]
            if not min(spec.grid) <= value <= max(spec.grid):
                raise ValueError(
                    f"{strategy_id}: {spec.name}={value} outside [{min(spec.grid)}, {max(spec.grid)}]")
    return model


def describe(meta: StrategyMeta) -> Dict[str, Any]:
    return {
        "id": meta.id,
        "name": meta.name,
        "parameters": {p.name: p.default for p in meta.params},
        "param_ranges": {p.name: {"min": min(p.grid), "max": max(p.grid), "grid": list(p.grid),
                                  "unit": p.unit} for p in meta.params},
        "dof": meta.dof_used,
        "rationale": meta.rationale,
        "book_refs": meta.book_refs,
        "venue_fit": list(meta.venue_fit),
        "regime": meta.regime,
        "long_only": meta.long_only,
        "timeframes": list(meta.timeframes),
        "window_unit": meta.window_unit,
        "catalogue_id": meta.catalogue_id,
        "engine": "signal",
    }


def list_signal_strategies() -> List[Dict[str, Any]]:
    return [describe(m) for m in SIGNAL_REGISTRY.values()]
