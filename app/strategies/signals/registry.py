"""Metadata, parameter grids and construction of signal strategies."""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from strategies.signals import (adx_di, bollinger_trend, breakout_atr_stop, calendar_rules, divergence_index,
                                donchian, donchian_slope, keltner_trend, kestner_ma_system,
                                kestner_volume_reversal, luxor, ma_confluence, ma_cross, ma_pruitt,
                                macd_cross, mas_pullback, momentum_20, momentum_80, momentum_surge,
                                narrow_range_day, new_volatility_breakout, oscillator_regime, saitta_sr,
                                statarb, tsmom, turtle)
from strategies.signals.base import ParamSpec, SignalModel

# Part of the backtest cache key: bump whenever any signal strategy's behaviour changes.
REGISTRY_VERSION = "signal-1"
MAX_GRID = 25
EXCHANGE_TIMEFRAMES = {"binance": ("5m", "30m", "1h", "4h", "1d"), "zerodha": ("1d",),
                       "us_equity": ("1h", "4h", "1d"),
                       # intraday futures group days by CME trade date (market/daily.py)
                       "us_futures": ("1h", "4h", "1d"),
                       # underlying regular-hours bars; positions become options structures
                       "us_options": ("1h", "4h", "1d")}
# Venues where venue_fit is enforced for single-series strategies too (us_equity: long only,
# no tick sizes or short costing; us_futures: single-series signal strategies, long or short).
STRICT_VENUES = ("us_equity", "us_futures", "us_options")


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
    regime: str               # "trend" | "counter_trend" | "calendar"
    timeframes: tuple = ("1h", "4h", "1d")
    long_only: bool = True
    window_unit: str = "days"
    legs: int = 1                 # series per run; 2 = request symbol "A|B" (file 15)
    market_neutral: bool = False  # benchmark = zero returns (file 13 C6)


def _meta(module, cls, *, constraints=(), params=None, warmup_days=None, venue_fit=None,
          **kw) -> StrategyMeta:
    if venue_fit is None:
        venue_fit = (("binance", "zerodha", "us_equity", "us_futures", "us_options") if kw.get("long_only", True)
                     else ("binance", "zerodha", "us_futures", "us_options"))
    return StrategyMeta(id=cls.id, cls=cls, params=module.PARAMS if params is None else params,
                        constraints=constraints,
                        warmup_days=module.WARMUP_DAYS if warmup_days is None else warmup_days,
                        venue_fit=venue_fit, **kw)


# Wave 4 (file 14): order-level, parameters in bars of one timeframe, binance only
# (tick sizes and intraday sessions are binance-specific here).
_W4 = dict(window_unit="bars", venue_fit=("binance",))
# Wave 5 (file 15): two legs, short legs on binance:perp (no NSE short costing yet).
_W5 = dict(legs=2, market_neutral=True, long_only=False, venue_fit=("binance",), regime="counter_trend")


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
        _meta(statarb, statarb.StatArbPairs, params=statarb.PAIRS_PARAMS, warmup_days=statarb.TRAIN_DAYS,
              constraints=(statarb.exit_below_entry,), name="Stat-arb pairs", catalogue_id="SA-01",
              dof_used=258, **_W5,
              rationale="Cointegrated pair: trade the frozen-coefficient residual's z-score back to its mean.",
              book_refs="Chan Ch.3/7, Wilmott Ch.13. OLS on log prices (ADAPT); fit on the 252 days before "
                        "each segment; failed screen = no trades"),
        _meta(statarb, statarb.RvStretch100, params=statarb.STRETCH_PARAMS, warmup_days=statarb.STRETCH_WARMUP,
              name="Relative value stretch 100", catalogue_id="SA-03", dof_used=103, **_W5,
              rationale="Log ratio more than 2.5 sigma100 from its 100-day mean reverts to the mean.",
              book_refs="Kestner Ch.9 (30 spread markets, gross): Sharpe .49. Legs 0.5/0.5 dollar neutral (ADAPT)"),
        _meta(statarb, statarb.RvStoch, params=statarb.STOCH_PARAMS, warmup_days=statarb.OSC_WARMUP,
              name="Relative value stochastic", catalogue_id="SA-04a", dof_used=18, **_W5,
              rationale="Slow %K(14,3) of the log ratio; reverse on crosses back inside 20/80.",
              book_refs="Kestner Ch.9: book .40. Legs 0.5/0.5 dollar neutral (ADAPT)"),
        _meta(statarb, statarb.RvRsi, params=statarb.RSI_PARAMS, warmup_days=statarb.OSC_WARMUP,
              name="Relative value RSI", catalogue_id="SA-04b", dof_used=16, **_W5,
              rationale="RSI14 of the log ratio; long below 35, short above 65, reverse only.",
              book_refs="Kestner Ch.9: book .34. Legs 0.5/0.5 dollar neutral (ADAPT)"),
        # File 16 trend batch (owner named 2026-12-20). Long-only readings; dof = longest
        # lookback in the grid + 1 per further indicator and rule.
        _meta(momentum_20, momentum_20.Momentum20, name="20-day momentum", catalogue_id="TR-03",
              dof_used=21, regime="trend", rationale="Past 20-day return sign persists.",
              book_refs="Kestner Ch.7: futures .53, stocks .10 (gross, long/short)"),
        _meta(ma_pruitt, ma_pruitt.MaSingle, params=ma_pruitt.SINGLE_PARAMS, warmup_days=200,
              name="Single moving average", catalogue_id="TR-08", dof_used=201, regime="trend",
              rationale="Long while the close is above its moving average.", book_refs="Pruitt Ch.3"),
        _meta(ma_pruitt, ma_pruitt.MaDual, params=ma_pruitt.DUAL_PARAMS, warmup_days=99,
              constraints=(ma_pruitt.book_pair,), name="Dual moving average", catalogue_id="TR-08",
              dof_used=101, regime="trend", rationale="Long while the fast average is above the slow.",
              book_refs="Pruitt Ch.3; the book's three pairs only"),
        _meta(ma_pruitt, ma_pruitt.MaTriple, params=ma_pruitt.TRIPLE_PARAMS, warmup_days=399,
              constraints=(ma_pruitt.book_set,), name="Triple moving average", catalogue_id="TR-08",
              dof_used=405, regime="trend",
              rationale="Enter when short crosses above mid with both above long; exit short below mid or stop.",
              book_refs="Pruitt Ch.3. $3,000 stop becomes 3 x ATR20 from entry (ADAPT)"),
        _meta(keltner_trend, keltner_trend.KeltnerTrend, name="Keltner trend", catalogue_id="TR-23",
              dof_used=63, regime="trend",
              rationale="Fresh close above sma(TP,60) + 2 ATR60; exit below the mid line.",
              book_refs="Pruitt Ch.2/3 (Keltner channel)"),
        _meta(macd_cross, macd_cross.MacdCross, name="MACD cross", catalogue_id="TR-16", dof_used=29,
              regime="trend", rationale="Long while MACD(12,26) is above its 9-day signal.",
              book_refs="Strategy catalogue TR-16"),
        # File 16 calendar rules (owner named 2026-12-29). Long-only; daily rules on 1d bars,
        # SE-05 on 1h so its buy-on-close can be a close order. dof = longest lookback + 1 per
        # further indicator and rule (SE-01's lookback is its 4 years of earlier seasons).
        _meta(calendar_rules, calendar_rules.SeasonalIndex, params=calendar_rules.SEASONAL_PARAMS,
              warmup_days=calendar_rules.SEASONAL_WARMUP_DAYS, name="Seasonal index", catalogue_id="SE-01",
              dof_used=1464, regime="counter_trend", timeframes=("1d",),
              rationale="Buy a day-of-year whose earlier-years 5-day return index is below -0.2, under sma(10); hold 5.",
              book_refs="Ruggiero Ch.2 (S&P rule). Index scaled by max |v| to [-1, 1] (ADAPT); bond variant not built"),
        _meta(calendar_rules, calendar_rules.DayOfWeek, params=calendar_rules.DOW_PARAMS, warmup_days=1,
              name="Day of week", catalogue_id="SE-02", dof_used=2, regime="calendar", timeframes=("1d",),
              venue_fit=("binance", "zerodha", "us_equity", "us_futures"),
              rationale="Long over Monday and Wednesday sessions, close to close; flat otherwise.",
              book_refs="Ruggiero Ch.2 (S&P 1983-96); Kestner Ch.10 disagrees on Monday. One day-set only"),
        _meta(calendar_rules, calendar_rules.DayOfMonth, params=calendar_rules.DOM_PARAMS, warmup_days=1,
              name="Day of month", catalogue_id="SE-04", dof_used=2, regime="calendar", timeframes=("1d",),
              venue_fit=("binance", "zerodha", "us_equity", "us_futures"),
              rationale="Long over sessions dated the 1st-5th and 27th-31st, close to close.",
              book_refs="Kestner Ch.10 (in-sample observation); the 12-18 variant not built"),
        _meta(calendar_rules, calendar_rules.LastBarOfMonth, params=calendar_rules.LBM_PARAMS,
              warmup_days=calendar_rules.LBM_WARMUP_DAYS, name="Last bar of month", catalogue_id="SE-05",
              dof_used=24, regime="counter_trend", timeframes=("1h",),
              venue_fit=("binance", "us_equity", "us_futures"),
              rationale="First trading day of a month after a >0.2% down day and a down candle: buy the close; "
                        "out at the open of day 5 or a 3 ATR20 stop.",
              book_refs="Pruitt Box 3.5. $2,000 stop becomes 3 x ATR20 (ADAPT); candle read one bar before the "
                        "close; long only"),
    )
}


def is_multi(meta: StrategyMeta) -> bool:
    return meta.legs > 1


def order_level(meta: StrategyMeta) -> bool:
    """True when the strategy runs on the order-level simulator only (DEC-15)."""
    if is_multi(meta):
        return False        # weights simulator (execution_sim.multi), not the order engine
    c = meta.cls
    return bool(c.uses_orders or not c.long_only or c.max_units > 1 or c.session is not None)


TARGET_IDS = sorted(k for k, m in SIGNAL_REGISTRY.items() if not order_level(m) and not is_multi(m))
MULTI_IDS = sorted(k for k, m in SIGNAL_REGISTRY.items() if is_multi(m))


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
           unchecked: bool = False, legs: Optional[tuple] = None) -> SignalModel:
    """unchecked=True skips range and venue checks (unit tests only). ``legs`` (a, b) is
    required by two-leg strategies and refused by the others."""
    if "+" in strategy_id:
        from strategies.signals.components import create_variant
        return create_variant(strategy_id, params, exchange, timeframe, unchecked)
    meta = SIGNAL_REGISTRY.get(strategy_id)
    if meta is None:
        raise ValueError(f"unknown signal strategy: {strategy_id}")
    if not unchecked and timeframe not in EXCHANGE_TIMEFRAMES.get(exchange, ()):
        raise ValueError(f"{strategy_id}: {exchange}/{timeframe} is not supported")
    model = meta.cls(params, exchange, timeframe)
    if is_multi(meta):
        legs = tuple(s.upper() for s in (legs or ()))
        if len(legs) != meta.legs or len(set(legs)) != meta.legs:
            raise ValueError(f"{strategy_id}: needs {meta.legs} different legs (symbol 'A|B'), got {legs or None}")
        model.legs = legs
    elif legs:
        raise ValueError(f"{strategy_id}: takes one series, not legs {legs}")
    if not unchecked and exchange not in meta.venue_fit and (is_multi(meta) or exchange in STRICT_VENUES):
        raise ValueError(f"{strategy_id}: not available on {exchange} (venues: {', '.join(meta.venue_fit)})")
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
        "legs": meta.legs,
        "market_neutral": meta.market_neutral,
        "engine": "signal",
    }


def list_signal_strategies() -> List[Dict[str, Any]]:
    return [describe(m) for m in SIGNAL_REGISTRY.values()]
