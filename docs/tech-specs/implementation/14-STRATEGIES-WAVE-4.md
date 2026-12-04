# 14 — Wave 4: order-level strategies

Needs 13 (C1, C3–C5, and C2 for short sides). Common rules: 11 §0, except that these
use resting orders. Parameters here are in **bars of the stated timeframe**
(`window_unit="bars"`), because they are defined that way in the sources; each is
validated on that timeframe only, so the three-timeframe gate is reported NA unless the
pre-registration defines day-equivalents. Build long-only first.
"One tick" = the symbol's tick size (`exchange filters`; BTCUSDT 0.01).

## 1. TR-19 `donchian_slope` (Pruitt Ch.7) — 1d
Params: `channel` 20, `slope_len` 14, `atr_len` 10, `stop_atr` 3, `arm_atr` 5,
`trail_atr` 2. Warm-up 20; dof 27.
```
slope = least-squares slope of the last 14 closes
flat: if slope > 0: buy stop at max(high, last 20 bars incl. current)
long: stop = entry - 3*ATR10[entry]
      if best_close - entry >= 5*ATR10[entry]: stop = max(stop, best - 2*ATR10[entry])
      sell stop at stop
```
`best` = highest high since entry. Short mirrored.

## 2. TR-20 `turtle_s1` (Pruitt Box 3.1) — 1d
```
entry: buy stop one tick above highest high of 20 bars
exit : sell stop at max( lowest low of 10 bars - tick,  entry - 0.02*capital/qty )
LTLF : if the previous System-1 trade (real or shadow) was a winner, do not take the
       next entry; shadow it. Resume after a shadow loser.
```
`capital` = initial capital, as printed. With all-in sizing the money stop equals a 2%
price move; report this. Pyramiding and N-based units are **not** in the source box
and are not built. Warm-up 20; dof 25.

## 3. TR-21 `turtle_s2` (Box 3.2) — 1d
Entry 55-bar breakout stop; long exit `max(20-bar low - tick, entry - 0.02*capital/qty)`.
**Decision:** the printed short exit uses the 10-bar high; build symmetric (20-bar)
and keep `short_exit_len` as a parameter (default 20; 10 reproduces the print).
No LTLF. Warm-up 55; dof 58.
Combined S1+S2 reporting = two strategies at half weight via C9 `combine`.

## 4. TR-27 `momentum_surge` (Pardo Ch.3) — 1d
```
r3 = sma(high - low, 3)
flat: buy stop  at close + 0.55*r3
long: sell stop at close - 0.75*r3        # long-only: exit; long/short: reverse
```
Params 3, .55, .75 fixed. Warm-up 3; dof 7.

## 5. TR-17 `luxor` (Tomasini & Jaekle Ch.3) — 30m
Source market GBPUSD, $30 round turn. Running on BTCUSDT is a new hypothesis.

| Param | Default | Grid |
|---|---|---|
| `fast` | 1 | 1,3 |
| `slow` | 44 | 21,30,39,44 |
| fixed: window 09:30–13:30 UTC, `stop_pct` .003, `trail_pct` .008, `target_pct` .019 |

```
on bar where sma(fast) crosses above sma(slow): H = bar high ; setup active
while setup and sma(fast) > sma(slow) and flat:
    cap = H + cap_off
    if close < cap and next bar inside window: buy stop at H + entry_off
long: stop = max(entry*(1-.003), best_high*(1-.008)) ; target = entry*(1+.019)
```
**ADAPT:** the book's offsets are 1 and 5 FX points; use `entry_off = 1 tick`,
`cap_off = 5 × 0.05·ATR(48)` and record it. All levels in the book were chosen in
sample. A 0.3% stop against ~0.3% round-trip cost on binance spot means costs are of
the same order as the risk: expect the `costs` gate to fail.

## 6. MR-20 `narrow_range_day` (Pruitt Box 3.6) — 5m, UTC days (**ADAPT**)
```
at the first bar of day D (using completed days only):
  can_trade = TR(D-1) < mean(TR, 10 days ending D-1)
  rng = that mean
  side = long if close(D-1) >= close(D-2) else short
if can_trade and flat and no entry yet today:
  buy stop 2 units at open(D) + 0.2*rng
long, 2 units: after a bar with high > entry + s: exit 1 unit on sell stop at day_high - s
long, 1 unit : sell stop at entry (breakeven)
always       : close the rest at the last bar of the day (close order)
```
**ADAPT:** the book's `s = 4.00` Mini-Russell points becomes `s = 0.25*rng`.
The source box states no initial protective stop before the scale-out although the
text mentions one; build as boxed and report maximum adverse excursion. Short mirrored.

## 7. IM-05 `ga_rules` (Ruggiero Ch.20) — harness only
Build: `validation/ga.py` — population search over a declared gene space, fitness =
in-sample net daily Sharpe, fixed seed, **every evaluated chromosome written to the
ledger**, hard cap 500 evaluations per run.
**Do not build the strategy** until the gene templates (momentum, EMA, stochastic over
three series; exit example `low - 5×ATR` after 4 bars) have been extracted from the
source into exact definitions, and a second and third series have been chosen (needs
C6). Until then IM-05 is blocked (18).

## 8. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-14.1 | momentum_surge: bars with H−L = 10, close 100, next o=101 h=106 | entry 105.5 |
| AT-14.2 | momentum_surge long, next low 92 from close 100 | exit 92.5 |
| AT-14.3 | turtle_s1 breakout | fill at 20-bar high + tick; money stop = 0.98×entry with f=1, zero commission |
| AT-14.4 | turtle_s1 after a winning trade | next entry shadowed, the one after a shadow loss taken |
| AT-14.5 | turtle_s2 | no filter; exit level = tighter of the two |
| AT-14.6 | donchian_slope with negative slope | no order; trail arms exactly at 5×ATR |
| AT-14.7 | luxor outside window / setup cancelled when fast < slow | no order |
| AT-14.8 | narrow_range_day on a constructed 3-day 5m set | 2-unit entry, 1 unit out at `day_high - s`, remainder at breakeven or day close |
| AT-14.9 | all: causality and 1m-replay vs bar-only comparison reported | pass |
| AT-14.10 | ga harness | same seed → same result; 501st evaluation refused; ledger count = distinct evaluations |
