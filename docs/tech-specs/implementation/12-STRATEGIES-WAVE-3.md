# 12 — Wave 3 strategies (close-evaluated exits and state)

Common rules, tests and pre-registration: 11 §0. All exits are evaluated on the close
and filled next open — looser than a resting stop; say so in each report.

| ID | strategy id | warmup_days | dof | IS | windows | first OOS |
|---|---|---|---|---|---|---|
| TR-02 | `breakout_atr_stop` | 60 | 66 | 24 m | 12 | 2020-01 |
| TR-11 | `new_volatility_breakout` | 101 | 120 | 42 m | 9 | 2021-07 |
| TR-15 | `saitta_sr` | 200 | 24 | 24 m | 11 | 2020-07 |
| TR-18 | `adx_di` | 100 | 31 | 24 m | 12 | 2020-01 |
| TR-22 | `bollinger_trend` | 60 | 63 | 24 m | 12 | 2020-01 |
| MR-06 | `divergence_index` | 41 | 44 | 24 m | 12 | 2020-01 |

## 1. TR-02 `breakout_atr_stop` (Kestner Ch.8)
Params: `entry_days` 40, `exit_days` 20, `atr_days` 20, `stop_atr` 2.0; no grid.
```
entry as donchian_breakout
at entry decision: state.atr = atr(atr_days)[i]            # rolling daily
long: exit if close < prior_min(close, exit) or close < entry_price - stop_atr*state.atr
```
Stop is measured **from entry** (book text; the digest's "trailing" is wrong).
**Fixture** `E=3, X=3, atr=2, stop=1`, daily bars from closes
`[10,10,10,12,12.5,9,9]`, high/low = max/min(open,close): entry decided at index 3,
fill at open[4] = 12. ATR(2) at index 3 = 1.0 (TR: i1=0, i2=0, i3=2 → mean(TR1,TR2)=0
at i2, then (0+2)/2 = 1). Stop level 11. Index 4 close 12.5 → hold. Index 5 close 9 →
exit (stop and channel both true; note records `exit:stop`, checked first).

## 2. TR-11 `new_volatility_breakout` (Kestner Ch.12)

| Param | Default | Grid |
|---|---|---|
| `num` | 1.0 | 1.0,1.5,2.0 |
| fixed `x_min` 5, `x_max` 20, `sigma_days` 100, `trail_sigma` 2.0 | | |

Rolling daily bars.
```
d     = close - close[-1]
sigma = std(d, sigma_days, ddof=1)
sig = 0
for x in x_min..x_max (ascending, so the longest x wins):
    mv = close - close[-x] ; th = num * sqrt(x) * sigma
    if mv > th: sig = +1  elif mv < -th: sig = -1
flat: entry if sig == +1 ; state.best = close
long: state.best = max(state.best, close)
      exit if sig == -1 or close < state.best - trail_sigma*sigma      # current sigma
```
Intraday: `best` tracks bar closes; `sigma` is the rolling-daily value at bar `i`.
Book (19 futures, long/short): Sharpe .74, all 12 years profitable; `num` was chosen on
the test sample. Book sizing is not used.
**Fixture** (`x ∈ {2,3}`, i.e. x_min=2, x_max=3, `sigma_days=5`, num 1, trail 2),
closes `[100,101,100,101,100,101,100,104,106,108,109,108,107,103,102,103]`:
targets = `1` at indices 7–12, else 0. sigma[7] = 2.049390, sig[7]=+1; at 13
sigma = 2.302173, sig = −1 → exit.

## 3. TR-15 `saitta_sr` (Kestner Ch.8)
Fixed `band_days=20`. Rolling daily bars (phase machine runs on each daily series).
```
phase: +1 once close > sma(high,20); -1 once close < sma(low,20); else unchanged (0 start)
keep closes of the current phase
when phase changes from -1: bottom = min(closes of ended phase)
when phase changes from +1: top    = max(closes of ended phase)
flat: entry if top defined and close > top
long: exit  if bottom defined and close < bottom
```
**ADAPT:** "price rises above" is read as the close. For intraday rolling-daily series
the machine is implemented as a function over a daily frame, returning per-row
`(phase, top, bottom)`, so `apply_daily` handles phases.
**Fixture** (`band_days=2`), closes `[10,12,14,13,11,9,8,10,13,15,16,12,10,7,6]`,
high/low = close ± 0.5:
targets = `[0,0,0,0,0,0,0,0,0,1,1,1,1,0,0]`; top = 14 from index 4; bottom = 8 from
index 7; top = 16 from index 11.

## 4. TR-18 `adx_di` (Pruitt Ch.2)
Fixed `adx_days=14`, `adx_level=35`, `exit_lookback=3`. Rolling daily bars.
```
strong = adx > 35
flat: entry if strong and +DI > -DI
long: if strong: exit if -DI > +DI
      else:      exit if close < prior_min(close, 3)
```
**Fixtures:** monotone rise (AT-03.6) → entry once `adx > 35`; then 20 flat bars and a
close below the prior three → exit; assert via the indicator values computed in-test.
Alternating ±1 closes → never enters.

## 5. TR-22 `bollinger_trend` (Pruitt Ch.2/3)
| Param | Default | Grid |
|---|---|---|
| `ma_days` | 60 | 20,60 |
| `k` | 2.0 | fixed |

All bars on 1d; rolling daily on intraday.
```
(lo, mid, up) = bollinger(close, ma_days, k)
flat: entry if close > up and close[-1] <= up[-1]       # fresh cross
long: exit  if close < mid
```
**ADAPT:** the dollar-stop variants and the walk-forward case (TR-22b) are not built.
**Fixture** (`ma_days=5, k=1.5`, unchecked), closes `[10]*6 + [13,14,15,12,9]`:
targets = `1` at indices 6–8, else 0. Index 6: upper = 10.6 + 1.5·1.2 = 12.4 < 13.
Index 9: 12 < mean 12.8 → exit. (With `k=2` and a 5-bar window a single jump sits
exactly on the band; do not use it as a fixture.)

## 6. MR-06 `divergence_index` (Kestner Ch.8)
Fixed `fast_days=10`, `slow_days=40`, `level=-10`. Rolling daily bars.
```
d = close - close[-1]
di = momentum(close,10) * momentum(close,40) / std(d,40,ddof=1)^2      # sd 0 -> NaN
flat: entry if di < level and momentum40 > 0
long: exit  if di < level and momentum40 < 0
      or i - entry_index + 1 >= n(max_hold_days=40)
```
**ADAPT:** the book gives entries only ("sell signals" at the mirror condition), read
here as stop-and-reverse; the 40-day maximum hold is ours, to bound a position the
mirror signal may never close. Book: futures .73, stocks .40.
**Fixture** (`fast=2, slow=5, level=-1`): construct closes rising `+1,+3` alternately
for 12 bars then two falls of 3; compute `di` independently in-test; assert entry at
the first bar satisfying both conditions and a max-hold exit with `max_hold_days=3`.
