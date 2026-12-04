# 05 — v1 strategies and registry

All are long-only, built on file 04. `n(d)` = `days_to_bars(d)`. Exchanges: binance
(zerodha daily allowed). Timeframes: 1h, 4h, 1d.

## 0. Registry — `app/strategies/signals/registry.py`

```python
@dataclass(frozen=True)
class ParamSpec: name: str; default: float; grid: tuple; unit: str; kind: type
@dataclass(frozen=True)
class StrategyMeta:
    id: str; name: str; cls: type[SignalModel]; catalogue_id: str
    params: tuple[ParamSpec, ...]
    constraints: tuple[Callable[[dict], bool], ...]
    dof_used: int; warmup_days: int
    rationale: str; book_refs: str; venue_fit: tuple; timeframes: tuple
    regime: str          # "trend" | "counter_trend"
    long_only: bool = True; window_unit: str = "days"
SIGNAL_REGISTRY: dict[str, StrategyMeta]
def grid(meta) -> list[dict]       # cartesian product of grids, filtered by constraints,
                                   # sorted by tuple of values in ParamSpec order; len ≤ 25
def create(strategy_id, params, exchange, timeframe) -> SignalModel
```

Parameter validation: any value inside `[min(grid), max(grid)]` is accepted by
`create` for manual runs; **validation requests** accept only grid values (09).
Unit tests may bypass range checks with `create(..., unchecked=True)`.

`GET /backtest/strategies` returns legacy entries unchanged plus new ones with:
`id, name, parameters (defaults), param_ranges, dof, rationale, book_refs, venue_fit,
regime, long_only, timeframes, window_unit, engine: "signal"`.

`core.models.StrategyType` (a fixed enum) must be replaced: `strategy: str` validated
against `legacy ∪ signal` registries; unknown → 422.

## 1. `donchian_breakout` (TR-01)

**Rationale:** trends persist. Kestner 40/20 channel breakout on closes (1990–2001
futures Sharpe .41, stocks .16, gross; long/short in the book).

| Param | Default | Grid | Unit |
|---|---|---|---|
| `entry_days` | 40 | 20,30,40,50,60 | days |
| `exit_days` | 20 | 10,15,20,25,30 | days |

Grid = 25. `dof_used=64`, `warmup_days=60`. All-bars windows.

```
hi = prior_max(close, n(entry_days)); lo = prior_min(close, n(exit_days))
flat: target 1 if close[i] > hi[i] else 0
long: target 0 if close[i] < lo[i] else 1
```
Strict inequalities.

## 2. `ma_cross` (TR-07)

| Param | Default | Grid |
|---|---|---|
| `fast_days` | 10 | 5,10,15,20 |
| `slow_days` | 40 | 20,30,40,50,60 |

Constraint `fast_days < slow_days` → 19 combos. `dof_used=64`, `warmup_days=60`.

```
f = sma(close, n(fast_days)); s = sma(close, n(slow_days))
target = 1 if f>s, 0 if f<s, unchanged if equal
```

## 3. `tsmom` (TR-05)

`lookback_days` default 126, grid 63,126. `dof_used=129`, `warmup_days=126`.

```
target = 1 if close[i] > close[i - n(lookback_days)] else 0
```

## 4. `kestner_volume_reversal` (MR-01)

**Rationale:** a large fall on shrinking volume lacks participation and reverts.
Kestner Ch.8 (Cooper). Book: stocks Sharpe 1.15, long and short, gross. We take the
long side only, so book figures do not describe this variant.

| Param | Default | Grid |
|---|---|---|
| `k` | 1.0 | 1.0,1.5,2.0 |
| `relvol_max` | 0.75 | 0.65,0.75,0.85 |
| `move_days` | 5 | fixed |
| `sigma_days` | 100 | fixed |
| `hold_days` | 5 | fixed |

`dof_used=105`, `warmup_days=105`.

```
M = n(move_days); H = n(hold_days)
move  = close[i]/close[i-M] - 1
sigma = rolling-daily: std(1-day simple returns, sigma_days, ddof=1)      # 03 §2
vol_ratio = mean(volume[i-M+1..i]) / mean(volume[i-2M+1..i-M])            # denominator 0 -> NaN
flat: target 1 if move < -k*sigma and vol_ratio < relvol_max
long: target 0 if i - entry_index + 1 >= H else 1
```
While long, new signals are ignored; the earliest re-entry decision is the bar after
the exit fill. The position is therefore held exactly `H` bars (open to open).

## 5. `oscillator_regime` (MR-02)

Our composite, run to test whether Kestner's negative oscillator results reproduce.
Expected to be rejected (DEC-09).

| Param | Default | Grid |
|---|---|---|
| `oversold` | 30 | 20,25,30,35,40 |
| fixed: `rsi_days` 14, `overbought` 70, `stoch_days` 14, `stoch_k` 3, `stoch_d` 3, `stoch_level` 20, `bb_days` 20, `bb_k` 2.0, `trend_days` 200, `max_hold_days` 10 | | |

`dof_used=207`, `warmup_days=200`.

```
rsi, slowK, lowerBB: rolling-daily (apply_daily)
trend = sma(close, n(trend_days))                    # all bars
flat: entry if (rsi < oversold or slowK < stoch_level or close < lowerBB) and close > trend
long: exit if rsi > overbought or i - entry_index + 1 >= n(max_hold_days)
```

## 6. Manual backtest wiring

`backtesting/tasks.py::run_backtest_task`: if `strategy` is in `SIGNAL_REGISTRY`, load
bars from `start - warmup_days`, call `run_model` with `trade_start=start`, costs from
`resolve_cost_profile` (a request `commission` higher than the profile's is honoured;
lower is raised to the profile value and the response carries `cost_note`), store
`to_legacy(result)`. Legacy strategies keep the current path. Ledger writes: file 06.
The cache key must also include `exchange`, `timeframe`, `commission` and a registry
version string (today it omits timeframe).

## 7. Acceptance tests (`tests/unit/test_strategies_v1.py`)

Daily bars from `bars_from_closes`, params via `unchecked=True`, zero costs, targets
read from the reference simulator before end-of-data overrides (expose
`decision_trace(model, bars)`).

| ID | Setup | Expected targets |
|---|---|---|
| AT-05.1 | donchian E=3 X=2, closes `[10,11,12,11,13,14,13,12,11,15]` | `[0,0,0,0,1,1,1,0,0,1]` |
| AT-05.2 | ma_cross fast=2 slow=4, same closes | `[0,0,0,1,1,1,1,0,0,1]` |
| AT-05.3 | tsmom lookback=3, same closes | `[0,0,0,1,1,1,1,0,0,1]` |
| AT-05.4 | volume reversal `move_days=5, sigma_days=10, hold_days=5, k=1, relvol_max=.75`; closes `[100,101,100,101,100,101,100,101,100,101,100,99,97,95,93,91,92,93,94,95,96,97,98]`; volume `100`×11, `50`×5, `100`×7 | targets 1 at indices 13–17, 0 elsewhere. At i=13: move −0.05, sigma 0.0118333448, vol_ratio 0.70 |
| AT-05.5 | AT-05.4 with volume constant 100 | all 0 |
| AT-05.6 | oscillator: 400 daily returns of `+0.003`, except `-0.03` at indices 300–305; closes `100*cumprod(1+r)` | entries decided at 302 and 313, exits decided at 312 and 323 (both by the 10-day limit); no other entry. The second entry is the stochastic still below 20 during the recovery |
| AT-05.7 | same with every `+0.003` replaced by `-0.003` (price below its 200-day average) | no entry |
| AT-05.8 | grid sizes | 25, 19, 2, 9, 5 |
| AT-05.9 | **causality** for each model on `gbm_bars(5000, seed=1, freq="4h")`: trace of `bars[:3000]` | equals first 3000 entries of the full trace |
| AT-05.10 | parity (AT-04.8 form) for each model, default params, `gbm_bars(6000, freq="4h")` | equal |
| AT-05.11 | unknown param / `fast_days=50, slow_days=40` | `ValueError` |
| AT-05.12 | timescale identity (tsmom): daily closes, and the same series on 4h with each daily close repeated 6× | the 4h decision trace sampled at the last 4h bar of each day equals the daily trace |
| AT-05.13 | `/backtest/strategies` | lists 3 legacy + 5 new with metadata |
| AT-05.14 | legacy golden suite (parent) | unchanged |
