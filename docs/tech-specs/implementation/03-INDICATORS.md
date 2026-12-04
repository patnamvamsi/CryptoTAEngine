# 03 — Indicators

**Goal:** a small causal numpy library. No TA-Lib, no backtrader indicators.
All functions take 1-D float arrays and return arrays of the same length, `NaN` until
defined. Element `t` depends only on inputs `≤ t`.

## 1. `app/indicators/core.py`

| Function | Definition |
|---|---|
| `sma(x,n)` | mean of `x[t-n+1..t]` |
| `std(x,n,ddof)` | standard deviation of the same window; `ddof` required argument |
| `prior_max(x,n)` | max of `x[t-n..t-1]` (current excluded) |
| `prior_min(x,n)` | min of `x[t-n..t-1]` |
| `rolling_max/min(x,n)` | includes current |
| `lag(x,n)` | `x[t-n]` |
| `momentum(x,n)` | `x[t] - x[t-n]` |
| `simple_return(x,n)` | `x[t]/x[t-n] - 1` |
| `true_range(h,l,c)` | `t=0`: `h-l`; else `max(h-l, |h-c[t-1]|, |l-c[t-1]|)` |
| `atr(h,l,c,n)` | Wilder: first value at `t=n` = mean(TR[1..n]); then `(prev*(n-1)+TR[t])/n` |
| `rsi(c,n)` | delegate to `shared.indicators.rsi` (Wilder); convert `None` → NaN |
| `ema(x,n)` | delegate to `shared.indicators.ema` |
| `stoch(h,l,c,n,k_smooth,d_smooth)` | raw = `100*(c-min(l,n))/(max(h,n)-min(l,n))`, range 0 → 50; slow %K = `sma(raw,k_smooth)`; %D = `sma(slowK,d_smooth)`. Returns `(slowK, d)` |
| `bollinger(x,n,k)` | mid = `sma`; sd = `std(x,n,ddof=0)`; returns `(lower, mid, upper)` |
| `percent_b(x,n,k)` | `(x-lower)/(upper-lower)`; zero width → 0.5 |
| `adx(h,l,c,n)` | Wilder: `+DM = up if up>down and up>0 else 0` (`up=h[t]-h[t-1]`, `down=l[t-1]-l[t]`), `-DM` mirrored; smooth TR, ±DM with the same Wilder recursion as `atr`; `±DI=100*sm(±DM)/sm(TR)`; `DX=100*|+DI - -DI|/(+DI + -DI)` (0 if sum 0); ADX first = mean of first `n` DX, then Wilder. Returns `(adx, plus_di, minus_di)` |
| `cci(h,l,c,n)` | `tp=(h+l+c)/3`; `(tp-sma(tp,n))/(0.015*mean_abs_dev(tp,n))`; deviation 0 → 0 |
| `macd(c,fast,slow,signal)` | `ema(fast)-ema(slow)`; signal = EMA of the defined part; hist = difference |

## 2. Rolling daily bars (DEC-04) — `app/indicators/rolling_daily.py`

On intraday timeframes, "daily" indicators are computed on **rolling daily bars ending
at t**, grouped by phase.

```python
def rolling_daily_ohlcv(bars, bpd) -> pd.DataFrame
# row t (t >= bpd-1): open=open[t-bpd+1], high=max(high[t-bpd+1..t]),
# low=min(low[...]), close=close[t], volume=sum(volume[...]); NaN before
def apply_daily(fn, bars, bpd) -> np.ndarray | tuple
# rd = rolling_daily_ohlcv(bars,bpd)
# for k in range(bpd): idx = positions i >= bpd-1 with i % bpd == k
#     out[idx] = fn(rd.iloc[idx])          # fn sees a pure daily series
```

Properties: for `bpd == 1` the result equals `fn(bars)`. Positions are **bar counts**,
so a data gap shifts phase; that is accepted and reported through `gap_bars`.

"All bars" windows (used by `donchian_breakout`, `ma_cross`, `tsmom`, the 200-day
regime filter) call `core` functions directly with `days_to_bars(days)`. Each strategy
spec says which it uses.

## 3. Acceptance tests (`tests/unit/test_indicators.py`)

| ID | Input | Expected (tolerance 1e-9) |
|---|---|---|
| AT-03.1 | `rsi([1,2,3,2,3,4],3)` | `[nan,nan,nan,66.6666666667,77.7777777778,85.1851851852]` |
| AT-03.2 | `prior_max([1,5,2,3],2)` | `[nan,nan,5,5]` |
| AT-03.3 | `percent_b([10,10,10,10,9],5,2)` last | 0.0 |
| AT-03.4 | `percent_b([10,10,10,10,11],5,2)` last | 1.0 |
| AT-03.5 | constant range bars `c=100,h=101,l=99`, `atr(.,14)` from t=14 | 2.0 |
| AT-03.6 | strictly rising bars (`c=t+100, h=c+1, l=c-1`), `adx(.,14)` at t≥40 | `+DI > -DI`, `-DI = 0`, `adx = 100` |
| AT-03.7 | flat series: `stoch` / `cci` / `percent_b` | 50 / 0 / 0.5 |
| AT-03.8 | `apply_daily(lambda d: sma(d.close.values,3), bars, 1)` | equals `sma(close,3)` |
| AT-03.9 | hourly bars, `apply_daily(rsi 14, bpd=24)` at index `i` | equals RSI of the closes at `i, i-24, i-48, …` taken oldest-first |
| AT-03.10 | **causality**, every public function, `gbm_bars(600)`: result on `bars[:400]` | equals first 400 values of the full result (NaN positions identical) |
