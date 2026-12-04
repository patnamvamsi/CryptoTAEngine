# 16 — Backlog: low-priority strategies (28)

Runnable, but with weak or negative book evidence, or near-duplicates. **Build one only
when the owner names it.** Common rules and `AT-S` tests: 11 §0. Defaults only, no
grids unless shown. `dof_used` = longest lookback + 1 per further indicator and rule;
windows by 08 §1. "A:" marks an adaptation (needs sign-off). "L/O" = long-only reading.
Each entry's test = `AT-S` plus the listed **check** on a hand-built series.

Notation: `C,H,L`; `sma`; `hh(x,n)`/`ll(x,n)` = max/min of the previous n bars.

## 1. Trend

### TR-03 `momentum_20` — needs: close
`target = 1 if C > C[20d]; 0 if C < C[20d]; else unchanged`. Warm-up 20.
Check: as the TR-04 fixture. Book F .53, S .10.

### TR-06 `momentum_blend`
A: signals `sign(C/C[h]-1)` for h = 21, 63, 126, 252 days; long if their sum > 0.
Variant `momentum_12_1`: long if `C[21d]/C[252d] - 1 > 0`. Sources give no weighting or
rebalance rule. 12-1 needs about 253 days warm-up and a 7-year IS: expect very few
windows. Check: all-up series → long; 2 up, 2 down → flat.

### TR-08 `ma_single`, `ma_dual`, `ma_triple`, `donchian_pct_stop` (Pruitt Ch.3)
- single: long while `C > sma(n)`; n ∈ {19,39,100,200}.
- dual: long while `sma(f) > sma(s)`; (9,19), (19,49), (49,99).
- triple: entry when `sma(S) > sma(L)` and `sma(M) > sma(L)` and S crosses above M;
  sets (9,19,49) and (49,199,399 → check dof; likely `insufficient_span`); exit when
  S < M or loss ≥ stop.
- donchian: entry N-day extreme, exit N/2-day; (20,10), (40,20), (100,50); or stop.
- A: the $3,000 stop becomes 3×ATR20 from entry.
Check: triple entry only on the cross bar with both conditions.

### TR-12 `vol_breakout_1d` (Kestner Ch.7)
`d = C - C[1]`; long if `d > 2*std(d,100)`; flat if `d < -2*std(d,100)`; else
unchanged. Rolling daily. Check: one 3σ up day enters, one 3σ down day exits.

### TR-13 `second_order_breakout` (Kestner Ch.8)
`stat = +k` where k = largest n ≤ 80 with `C > hh(C,n)`; `-k` for lows; else 0.
Long when `stat > 20` and `stat >= hh(stat,40)`. A: exit (not captured) when the mirror
short condition holds (`stat < -20` and `stat <= ll(stat,40)`). Warm-up 120.
Check: monotone rise of 50 bars after flat → entry once k > 20.

### TR-14 `three_in_a_row` (Kestner Ch.8)
Long when `C > C[5d] > C[10d] > C[15d]`. A: exit when the mirrored short condition
holds. Author advises against standalone use. Check: strictly rising → long at 15 days.

### TR-16 `macd_cross`
`macd(12,26,9)`: long while macd > signal. Rolling daily. Do not reuse the legacy
`macd` id. Check: sign follows histogram.

### TR-23 `keltner_trend`
mid `sma(TP,60)`, bands ±2·ATR(60). Entry on fresh close above upper; exit close below
mid. Check: as TR-22 fixture with ATR bands.

### TR-24 `cci_trend`
`m = sma(cci(20), 9)`. Long when `m > 100` for 3 consecutive bars; exit on close
`>= entry + 5*ATR` or `<= entry - 3*ATR` (A: ATR period 10), or the mirrored short
condition. Check: target and stop exits.

### TR-25 `ma_13_65_staged` (Pruitt Ch.1)
Entry when `sma13 > sma65` and both above their prior value. Stop0 = `ll(L,13)` at
entry. After open profit ≥ T move stop to entry. Thereafter
`stop = max(entry, stop0, ll(L,23))`. A: T = 2×ATR20 (book: $700). Evaluated on close.
Check: three stop stages reached in order.

## 2. Mean reversion

### MR-03 `stoch_reversal`
slow %K(14,3). Enter when it crosses back above 20; exit when it crosses back below 80.
Book F −.23.

### MR-04 `rsi_reversal`
Enter RSI14 < 35; exit RSI14 > 65. Book F −.57. Distinct id from legacy `rsi`.

### MR-05 `macd_hist_retrace`
h = MACD histogram; σ = std(h, 20 d). Arm when `h < -0.5σ`; track trough; enter when
`h >= trough*(1-0.25)`. A: exit on the mirror short signal. Check: one arm/enter cycle.

### MR-08 `multi_entry_osc` — needs C3
20-day slow %K. Long 1/2/3 units while above 55/70/85 (units added, A: removed again
when it falls back below the level); flat below 45 (L/O). Follows strength.

### MR-09 `adjusted_stoch`
`AS = (slowK14 - 50) * range14/range100 + 50`, `range_n = max(H,n) - min(L,n)`.
Enter when AS dips below 35 and crosses back above; exit when it rises above 65 and
falls back. The inverse is **not** to be built without its own rationale (F-01).

### MR-11 `rsi_bracket`
Enter RSI14 < 30 at close; bracket EX-04 with A: close-evaluated (or C1 stops):
target +3·ATR10, stop −1·ATR10.

### MR-12 `rsi_failure_swing`
Short side per book: RSI pivot high ≥ 70 → pivot low → lower pivot high → RSI breaks
that low; reset if RSI < 30 or a higher high. A: pivot = 3-bar fractal confirmed one
bar late. A (L/O): mirrored long — pivot low ≤ 30, pivot high, higher low, break above;
reset on RSI > 70 or a lower low. Bracket as MR-11. Check: pattern fires only after
pivot confirmation (causality).

### MR-13 `lane_stochastic`
Enter when slow %K crosses above %D with %D < 20 (the printed box contradicts itself;
flowchart and code support this). Bracket as MR-11.

### MR-14 `cci_reversal`
Enter when CCI(20) crosses above −100. Bracket as MR-11.

### MR-15 `macd_hist_pivot`
Pivot low: `h[i-2]` is the minimum of `h[i-4..i]` and `< 0` → enter at `i`.
Target +3·ATR, stop −1·ATR (A: ATR10).

### MR-16 `intraday_bb_reversion` — needs 5m (C4)
Enter when close < mean − 2σ; exit when close ≥ mean − 1σ. A: lookback 20 bars. Purpose:
**cost-model sanity check** — book: Sharpe ≈ 3 gross, ≈ −3 at 1 bp. Test: on a
mean-reverting synthetic series, gross > 0 and net at 15 bps/side < 0.

## 3. Relative value (needs 15 machinery)

### SA-05 `rv_stretch_10_40`
`s = (sma(x,10) - sma(x,40))/sigma100`; long s < −2, short s > 2, flat at 0. Book −.18.

### SA-06 `rv_trend_controls`
Three registrations on spreads: 10/40 MA, 40/20 breakout, 80-day momentum. Book all
negative; use as controls.

### SA-07 `pca_factor` — needs C7 and a universe (17 D-01/D-08)
252-day window of returns; 5 principal components; regress next-day return on factor
returns; long the 50 highest expected, short the 50 lowest; rebalance daily. Book:
negative. Check: on synthetic one-factor data the loadings recover the factor.

## 4. Calendar

Calendar sets are known in advance: the decision at bar `i` may use the **date** of bar
`i+1`, never its prices. Daily timeframe only.

### SE-01 `seasonal_index`
For each day-of-year d, from **prior years only**: `v(d) = mean(N-day forward return) *
fraction positive`. A: scale by `max |v|` over all d to [−1,1]. Equity rule: enter if
index < −0.20 and `C < sma(10)`; hold 5 days (N=5). Bond variant (8-year window, hold 6,
6-day momentum negative) is **not** built. Needs ≥ 4 prior years. Excluded from v1.

### SE-02 `day_of_week`
A: long on the close before Monday and Wednesday, flat otherwise (Ruggiero S&P
1983–96; Kestner disagrees about Monday). Every day-set tried is a trial.

### SE-04 `day_of_month`
In market on calendar days {1–5, 27–31}; variant adds {12–18}. In-sample observation in
the book.

### SE-05 `last_bar_of_month` (Pruitt Box 3.5) — needs `close` order (C1)
On the first trading day of a month: `chg = (C[-1]-C[-2])/C[-2]*100`. Buy on close if
`chg < -0.2` and `close < open`. Exit at the open of the 5th day after entry, or stop
`entry - S`. A: S = 3·ATR20 (book $2,000). Short mirrored.

## 5. Test criteria summary
Per entry: `AT-S` (a–g) plus its check. AT-16.1: every id in this file that is built
appears in the registry with `catalogue_id`; AT-16.2: unbuilt ids are absent (no stubs).
