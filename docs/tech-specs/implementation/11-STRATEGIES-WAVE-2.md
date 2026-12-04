# 11 — Wave 2 strategies (close-based, no new engine work)

**Start only on the owner's instruction.** Before the first validation run, record a
pre-registration note per strategy in `docs/preregistration/<id>.md`: rationale,
rules, grid, expected result, date. Items marked **ADAPT** are our choices where the
book is silent or does not fit; they need owner sign-off (DEC-13).

## 0. Common to every strategy added after v1

- One module in `app/strategies/signals/`, one `StrategyMeta` entry.
- Long-only: the long entry is kept; any book short signal becomes a long exit only if
  the book system is stop-and-reverse. **ADAPT**
- `dof_used` = longest data lookback + 1 per further indicator and per rule.
- Mandatory tests for every strategy (`AT-S.*`): (a) hand-computed fixture below,
  (b) causality (AT-05.9 form), (c) reference/backtrader parity (AT-05.10 form),
  (d) invalid parameters rejected, (e) appears in `/backtest/strategies`,
  (f) add id to the causality manifest (07 §5.10), (g) one manual backtest on BTCUSDT
  1d with the summary attached to the report.
- Window plan numbers below: data from 2017-08-17, end 2026-01-01, baseline profile.

| ID | strategy id | warmup_days | dof | IS | windows | first OOS |
|---|---|---|---|---|---|---|
| TR-04 | `momentum_80` | 80 | 81 | 30 m | 11 | 2020-07 |
| TR-09 | `kestner_ma_system` | 160 | 166 | 60 m | 5 | 2023-07 |
| TR-10 | `ma_confluence` | 80 | 121 | 42 m | 9 | 2021-07 |
| MR-10 | `mas_pullback` | 200 | 205 | 72 m | 3 | 2024-07 |

## 1. TR-04 `momentum_80` (Kestner Ch.7)

Fixed `lookback_days=80`, no grid. Rolling nothing: all bars.
```
target = 1 if close[i] > close[i-n(80)] ; 0 if close[i] < close[i-n(80)] ; else unchanged
```
Book (gross, long/short): futures Sharpe 1.01, stocks .43. Kept separate from `tsmom`
so v1's grid stays as registered.

**Fixture** (`lookback_days=3`, unchecked), closes `[10,11,12,11,13,14,13,12,11,15]`
→ `[0,0,0,1,1,1,1,0,0,1]`. At index 3: `11 > 10` → 1. Index 6: `13 > 11` → 1.

## 2. TR-09 `kestner_ma_system` (Kestner Ch.8)

Fixed `short_days=20`, `long_days=80`; no grid. Rolling daily bars on intraday.

Sub-system state for length `n`, with `L = n` (**decision:** the text says the slope
lag is typically the average length; its chart example uses one day):
```
sh = sma(high,n); sl = sma(low,n)
state := +1 if close > sh and sh > sh[-L]
         -1 if close < sl and sl < sl[-L]
         otherwise unchanged (starts 0)                    # ADAPT: persistent state
flat: entry if state(20) == +1 and state(80) == +1
long: exit  if close < sl(80)
```
Book: futures Sharpe .95 (11/12 years), stocks .44.

**Fixture** (`short=2, long=4`), closes
`[10,11,12,13,14,15,16,17,18,19,20,18,16,14,12,10,9,11,13,15,17,19]`,
high = close+0.5, low = close−0.5:
state(2) = `0`×12, `-1`×6, `+1`×4; state(4) = `0`×7, `+1`×6, `-1`×7, `+1`×2;
targets = `0`×20, `1,1`.

## 3. TR-10 `ma_confluence` (Kestner Ch.8)

Fixed `n_pairs=20`, `enter_level=60`, `exit_level=40`. Rolling daily bars.
```
count = #{ n in 1..n_pairs : sma(close,n) > sma(close,4n) }     # strict
macs  = 100 * count / n_pairs                                   # undefined until 4*n_pairs closes
target = 1 if macs >= enter_level ; 0 if macs <= exit_level ; else unchanged
```
`warmup_days = 4*n_pairs`. Book: futures .87, stocks .51 (stop-and-reverse). The 25/75
and exit-at-50 ideas are untested by the author; do not add them.

**Fixture** (`n_pairs=2`), closes
`[10,11,12,13,14,15,16,17,15,13,11,9,8,7,8,10,12,14]`:
macs = NaN×7, `100,50,0,0,0,0,0,0,50,100,100`;
targets = `[0,0,0,0,0,0,0,1,1,0,0,0,0,0,0,0,1,1]`.
Also: 100 strictly rising closes → macs 100; strictly falling → 0.

## 4. MR-10 `mas_pullback` (Pruitt Ch.3)

| Param | Default | Grid |
|---|---|---|
| `entry_level` | 0.25 | 0.25 only |
| fixed `trend_days` 200, `pb_days` 5, `pb_k` 2.0, `smooth_days` 3, `exit_level` 0.75, `stop_atr` 3.0, `atr_days` 20 | | |

Rolling daily bars for %B, its average and ATR; all bars for the 200-day SMA.
```
pb = percent_b(close, 5, 2.0)        # population sd
m  = sma(pb, 3)                      # inside the rolling-daily function
flat: entry if close > sma_trend and m < entry_level
long: exit if pb > exit_level  or  close < entry_price - stop_atr * atr_at_entry
```
`atr_at_entry` = ATR at the decision bar of the entry (store in `state`).
**ADAPT:** the book's stop is $2,000 per point value; replaced by 3×ATR20. Book exit is
evaluated on the close; ours fills next open.
The same regime-gate caveat as DEC-09 applies: long entries only above the 200-day
average.

**Fixture:** build with `trend_days=20, atr_days=3, stop_atr=1`: 40 closes rising by 1,
then `-1,-2,-2` and recovery. Compute expected `pb` and `m` in the test with a direct
loop (independent of the library) and assert: one entry at the first bar where
`m < 0.25`; exit at the first bar where `pb > 0.75`. A second case with a −15 gap bar
asserts exit by stop.
