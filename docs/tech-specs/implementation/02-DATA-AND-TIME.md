# 02 — Data and time

**Goal:** one way to load bars, convert days to bars, build daily series and check
coverage. Reads only.

## 1. Source facts

- Tables `{exchange}_{symbol}_kline_1m`; read through
  `data.providers.shared_timescale_provider.SharedTimescaleProvider.fetch_ohlcv`,
  which aggregates from 1m with `label=left, closed=left` and drops a trailing
  incomplete bucket. Its `end_date` filter is **inclusive** on 1m `open_time`.
- `binance_btcusdt_kline_1m`: 2017-08-17 → 2026-12-01 (verified 2026-12-03).
- NSE index closes: table `nse_index_daily` (regime labels only; never tradable).
- Default validation end date: **2025-12-31**.

## 2. `app/market/timebase.py`

```python
BARS_PER_DAY = {"binance": {"1m":1440, "1h":24, "4h":6, "1d":1},
                "zerodha": {"1m":375,  "1h":6,   "1d":1}}
PERIODS_PER_YEAR = {"binance": 365, "zerodha": 252}

def bars_per_day(exchange: str, timeframe: str) -> int      # KeyError -> ValueError
def days_to_bars(days: float, exchange, timeframe) -> int   # max(1, round(days*bpd))
```

`zerodha` `4h` is unsupported (raise `ValueError`).

## 3. `app/market/bars.py`

```python
@dataclass(frozen=True)
class BarRequest: exchange: str; symbol: str; timeframe: str
                  start: datetime; end_exclusive: datetime

def normalise(df) -> pd.DataFrame
def load_bars(req: BarRequest, provider) -> pd.DataFrame
```

`normalise`: DatetimeIndex (UTC naive) named `timestamp`; columns exactly
`open, high, low, close, volume` as float64; sorted; duplicate timestamps → keep last
and log a warning; rows with any NaN or non-positive price are dropped and counted;
`volume < 0` → error.

`load_bars`: call `fetch_ohlcv(start_date=start, end_date=end_exclusive - 1 minute)`,
then `normalise`, then filter `start ≤ ts < end_exclusive`. Empty result →
`core.exceptions.DataFetchError`. Gaps are **not** filled; `df.attrs["gap_bars"]` =
expected bars − actual bars (crypto: `span / bar length`).

Cache: in-process LRU of 4 entries keyed by the request; return a copy.

## 4. `app/market/daily.py`

```python
def to_daily(bars) -> pd.DataFrame                      # UTC calendar day OHLCV
def daily_equity(equity: pd.Series) -> pd.Series        # last value per UTC day
def daily_returns(equity: pd.Series, initial: float) -> pd.Series
    # r[d0] = eq[d0]/initial - 1 ; r[d] = eq[d]/eq[d-1] - 1
```

Days with no bar are skipped (no forward fill).

## 5. Coverage

Reuse `provider.assess_coverage(exchange, symbol, start, end)` (95% threshold on 1m
rows). Validation preflight (08) calls it over `[data_needed_start, end_exclusive)`.

Extension of `GET /data/coverage` for daily tables (needed for NSE regime labels):
query parameter `table_kind=daily`. Expected bars: weekdays not in
`data/nse_holidays.is_nse_holiday`. Response = existing `CoverageReport.to_detail()`
plus `table_kind`. Add `app/data/providers/index_provider.py`:

```python
def fetch_index_daily(index: str, start, end, engine=None) -> pd.Series   # close by date
```

Read the real column names of `nse_index_daily` from `information_schema` before writing
the SQL; use bound parameters.

## 6. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-02.1 | `days_to_bars(200,"binance","1h")` / `"4h"` / `"1d"` | 4800 / 1200 / 200 |
| AT-02.2 | `days_to_bars(0.01,"binance","1d")` | 1 |
| AT-02.3 | `days_to_bars(1,"zerodha","4h")` | `ValueError` |
| AT-02.4 | `load_bars` with a fake provider returning a duplicate row, a NaN row and a row at `end_exclusive` | duplicate collapsed, NaN dropped, end row excluded |
| AT-02.5 | `to_daily` of 48 hourly bars | 2 rows; open = first, high = max, low = min, close = last, volume = sum |
| AT-02.6 | `daily_returns([110, 99], initial=100)` | `[0.10, -0.10]` |
| AT-02.7 (integration) | NIFTY 50 daily close 2024-01-01 → 2025-12-31 | ≥ 250 rows, no NaN |
| AT-02.8 (integration) | BTCUSDT 1h 2019 | coverage ≥ 0.95; index strictly increasing |
