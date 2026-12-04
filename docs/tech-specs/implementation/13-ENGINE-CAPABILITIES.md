# 13 — Engine capabilities and components

**Start only on the owner's instruction.** Each capability is additive: all v1–wave 3
tests must give identical results afterwards (AT-13.0).

**Engine of record.** For capabilities in this file the **reference simulator**
(`execution_sim/simulate.py`) is authoritative; backtrader is not required to support
them. A strategy using only market orders must still pass parity.

| Cap | Section | Needed by |
|---|---|---|
| C1 stop/limit orders, intrabar fills | 1 | TR-17, 19, 20, 21, 27, MR-20 |
| C2 short selling | 2 | long/short variants, SA, TR-17 |
| C3 units and scaling | 3 | MR-20, MR-08, EX-03 |
| C4 session and time-of-day | 4 | TR-17, MR-20, FL-05 |
| C5 shadow trades | 5 | TR-20, FL-06, OV-12 |
| C6 multi-series and legs | 6 | SA, IM |
| C7 cross-section portfolios | 7 | SA-07, DATA universe strategies |
| C8 components (exits, filters, overlays) | 8 | variants |
| C9 portfolio and money management | 9 | later portfolio layer |

## 1. C1 — resting orders

```python
@dataclass(frozen=True)
class Order:
    kind: str        # "market" | "stop" | "limit" | "close"   (close = market-on-close)
    action: str      # "enter_long","exit_long","enter_short","exit_short"
    price: float | None
    units: int = 1
    tag: str = ""
Decision(target: int | None = None, orders: tuple[Order, ...] = ())
```
An order lives **one bar** (the next one); the model re-issues it each bar. Targets and
orders cannot be mixed in one decision.

Fills on bar `i+1` (buy side; sell mirrored):

| Order | Condition | Raw price (slippage then applied) |
|---|---|---|
| stop at P | `open ≥ P` | open |
| | else `high ≥ P` | P |
| limit at P | `open ≤ P` | open |
| | else `low < P` (trade-through) | P, no price improvement |
| close | always | close of bar `i+1`; only for session exits |

Ambiguity inside one bar:
- **Preferred:** when finer data is supplied (`intrabar_bars`, normally 1m), replay it
  in order; each sub-bar applies the table.
- Without it, assume the worst: protective stop before profit target; if an entry fills
  and the protective level also lies in the bar's range, the position is stopped on
  that bar. The result records `ambiguous_bars`; reports must show the count.
- A new entry may attach protective orders effective from the fill moment
  (`Order.attach: tuple[Order,...]`).
- Opposite entry stops (long and short) are one-cancels-other; if both trigger in one
  unresolved bar, take neither and count it.

Validation uses 1m replay on crypto. Costs: commission and slippage on every fill.

## 2. C2 — shorts

`target ∈ {-1,0,1}`; short notional = `f*equity`; equity = `cash + qty*close` with
`qty<0`. Reversal = two fills, two commissions. No leverage above 1.0.
A short in crypto needs a perpetual or margin cost: new cost profile `binance:perp`
has **no default values**. A run with shorts requires the profile to provide
`commission_bps, slippage_bps, funding` where funding is a stored 8-hourly series
(17, D-05) or an explicit `funding_bps_per_day` override. Missing → preflight failure.
`StrategyMeta.long_only=False`. Benchmark gate for such strategies: any sign of beta is
allowed; NA only when `std(x)=0`. `RiskLimits.allow_short` stays False: research only.

## 3. C3 — units

`StrategyMeta.max_units ≥ 1`. Each unit is `f/max_units` of equity at its entry.
`Position.units` and per-unit entry prices. A **trade** for statistics is the whole
package from flat to flat: `ret = Σ net_pnl / Σ notional`.

## 4. C4 — sessions

`SessionWindow(start="09:30", end="13:30", tz="UTC", applies_to="entries")`; a bar is
inside when its **open time** is in `[start,end)`. `daily_session_end(ts)` = last bar
of the UTC day (crypto) or NSE session. New timeframes `30m` (48/day) and `5m`
(288/day) added to `BARS_PER_DAY`, coverage and the API enum.

## 5. C5 — shadow trades

`ShadowBook(model_rules)` kept inside model `state`: simulates the rule set's trades
bar by bar with the same fill rules and costs, whether or not the live position took
them. Exposes `last_closed_pnl()` and `equity()`. Must be causal and independent of
the live position.

## 6. C6 — multi-series

```python
class MultiSignalModel:
    legs: tuple[str, ...]                    # symbols
    def prepare(self, frames: dict[str, DataFrame]) -> Mapping
    def decide(i, ind, pos, state) -> LegTargets   # {symbol: weight in [-1,1]}
```
Frames are inner-joined on timestamp; a bar missing in any leg is skipped and counted
(> 2% → fail). Gross exposure `Σ|w| ≤ 1`. Fills at next open per leg, costs per leg.
Package trade = flat to flat. Ledger `symbol` = `"A|B"` sorted; trials also count
toward each leg symbol's N (`count_trials` matches any component).
Regime and benchmark series = first leg unless the strategy states otherwise;
market-neutral strategies use **zero** benchmark returns (alpha = mean return).

## 7. C7 — cross-section

`UniverseModel.decide` returns weights over N symbols from a point-in-time membership
table (`symbol, from, to`). Rebalance at next open; turnover costs on `|Δw|`. A trade
for statistics = one symbol's holding period. Without point-in-time membership the
report must carry a survivorship FAIL in `biases`.

## 8. C8 — components

A variant is `base_id + components`, written `donchian_breakout+EX-01(m=2)`; it has
its own strategy id, DoF (+1 per component parameter and rule) and ledger trials.

```python
class Component:  def wrap(self, model: SignalModel) -> SignalModel
```
Order of application: filters (veto entries) → base signals → exits (first to trigger
wins) → overlays (veto or size).

| ID | Definition to implement | Default |
|---|---|---|
| EX-01 | exit if close beyond `entry ∓ m*ATR(20)[entry]` | m=2 |
| EX-02 | exit at profit `≥ m*ATR(20)`; block re-entry same side 5 days | m=3 |
| EX-03 | add a unit on each further 40-day extreme (C3) | max_units 3 **ADAPT** |
| EX-04 | bracket: stop 1×ATR10, target 3×ATR10 | — |
| EX-05 | stop 3×ATR10; after open profit ≥ 5×ATR10 trail 2×ATR10 from best (C1) | — |
| EX-06 | stop at the q-th percentile of adverse excursion of **in-sample winners**; refit in each WFA window only | q=0.90 **ADAPT** |
| EX-07 | on day 5 after entry, move stop to entry (breakeven) | N=5 |
| EX-08 | library: `n_bar_extreme(n)`, `percent_stop(p)`, `trail_pct(p)`, `first_profitable_open`, `shrinking_range(k0,step)`, `parabolic(af=.02,max=.2)`, `divergence` (**blocked**: no definition captured) | none |
| FL-01 | allow long only if bars since 40-day high < bars since 40-day low | — |
| FL-02 | allow entry only if range(high-low) of last 10 days > range of the 10 days ending 20 days ago | — |
| FL-03 | `s` = share of the past 100 bars whose `[low,high]` contains today's close; allow breakouts only if `s < .15` | — |
| FL-04 | allow trend entry only if ADX(14) > a (a=25 **ADAPT**); VHF variant `(max C - min C)/Σ|ΔC|` over 28 | — |
| FL-05 | C4 entry window | — |
| FL-06 | take a signal only if the previous shadow trade lost | — |
| OV-09 | predictive correlation: `corr(ind[t-L], x[t]-x[t-L])` over window w, usable at t | w=35 |
| OV-10 | cycle phase mode — **blocked** (needs a specified MEM estimator, 18) |  |
| OV-11 | day-of-year volatility and ADX seasonals, walk-forward only; 15-day expected-vs-actual correlation — build with 16 SE work |  |
| OV-12 | trade a side only while its shadow equity (a) rose over the last 130 bars (150 variant) or (b) is above its moving average | 130 |
| OV-13 | not a component: covered by walk-forward re-optimisation |  |

## 9. C9 — portfolio and sizing

Portfolio layer is **not specified for v1–v2**; implement only these read-only tools:
- PF-01/02 `combine(daily_return_series, weights)` → Sharpe, MDD, correlation matrix.
- PF-03 Kelly weights `w = Σ⁻¹μ`, reported at half, long-only clipped, gross ≤ 1.
- PF-04 rolling 90-day correlation between approved strategies; flag change > 0.3.
- PS-01 is 07 §6 (live). PS-02 volatility units: `qty = risk_amount / (k*ATR20)`
  (alternative `sizing.method`, exploratory profiles only).
- PS-03 fixed-size, optimal-f, profit-risk, martingale, anti-martingale: comparison
  report only; martingale is never selectable. PS-04 not planned.

## 10. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-13.0 | all earlier goldens | identical |
| AT-13.1 | buy stop 105, next bar o=100 h=106 | fill 105 before slippage |
| AT-13.2 | buy stop 105, o=108 | fill 108 |
| AT-13.3 | buy limit 95, low = 95 / 94.9 | no fill / fill 95 |
| AT-13.4 | long with stop 95 and target 110, bar 94–111, no finer data | stopped at 95; `ambiguous_bars=1` |
| AT-13.5 | same with 1m replay where 110 trades first | target |
| AT-13.6 | entry stop 105 with attached stop 102, bar o=100 h=106 l=101 | entered and stopped |
| AT-13.7 | orders expire after one bar | no later fill |
| AT-13.8 | short 1 unit 100 → cover 90, zero cost, equity 10000 | +1000 |
| AT-13.9 | shorts without funding configuration | preflight failure |
| AT-13.10 | funding 3 bps/day, 10-day short, price flat | cost = notional×0.003 (sign per series: positive rate is paid by longs, so an override states the cost to the position held) |
| AT-13.11 | 2 units, scale one out | one package trade; ret per §3 |
| AT-13.12 | session window | entry orders outside are dropped; exits not |
| AT-13.13 | shadow book | unchanged when live position is vetoed |
| AT-13.14 | pair with one missing bar | skipped, counted |
| AT-13.15 | trials on `"A|B"` | counted for A and for B |
| AT-13.16 | each component on its hand fixture, plus causality | pass |
