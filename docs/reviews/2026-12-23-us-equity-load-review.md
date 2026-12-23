# Review: CryptoMarketData `feature/us_equity_load` (2026-12-23)

Scope: commits `a30ed45`, `6529275`, `46d6ad5` (US equity/options/futures schema, seed loaders,
`app/us_market/` router and pool), plus the live tables in `market_data`. Read only: nothing in
CryptoMarketData was changed. The untracked scratch scripts in the repo root were not reviewed.

## What the data is

| Table | Grain | Catalog symbols | Span | Notes |
|---|---|---|---|---|
| `us_equity_ohlcv` | 1m | 82,383 | 1992-01-02 to 2026-10-23 | compressed hypertable; index (symbol, time) |
| `us_options_ohlcv` | 1m per contract | 5,995 underlyings | 2014-06 to 2026-10 | **no symbol index** |
| `us_futures_ohlcv` | 1m | ES, NQ, GC, SI | ES/NQ from 2016; GC/SI from 2025-09 | |
| `us_futures_tick` | tick | 5 | 2025-09 to 2026-10 | no symbol index |

- Extended hours are included (04:00-20:00 New York).
- **Prices are not adjusted.** AAPL trades at about $500 on 2020-08-28 and $127 on 2020-08-31.
  `corporate_events` holds NSE symbols only (TCS, INFY, ...), so no US splits or dividends exist
  anywhere in the database.
- Checked against the NYSE calendar: SPY has a regular-hours bar in every one of the 2,011
  sessions from 2018 to 2025.

## Findings (most severe first)

1. **No US corporate actions; prices unadjusted.** Every split reads as a crash to anything that
   computes returns (AAPL 7:1 on 2014-06-09 and 4:1 on 2020-08-31 are found by gap inference).
   Dividends are missing too, so all returns are price-only. *Needs an owner decision: a source of
   US splits and dividends (a provider choice).* Until then CryptoTAEngine refuses validations
   over windows with probable splits (see below).
2. **`SimpleConnectionPool` is not thread-safe** (`app/us_market/db.py`). FastAPI runs the sync
   `/us/*` endpoints in a thread pool, so concurrent requests share the pool without a lock.
   psycopg2's `ThreadedConnectionPool` is the drop-in fix. When 8 connections are in use the pool
   raises `PoolError` (a 500) instead of waiting.
3. **`us_options_ohlcv` has no `(symbol, time)` index.** `/us/options/{symbol}` filters 2.4B rows
   using only the time index, so a query for an old expiry walks back through every chunk.
   `date(expiry) = date(%s)` also stops any future index on `expiry` from being used (`expiry` is already a DATE).
   `us_futures_tick` has the same gap.
4. **`/us/symbols` fallback crashes.** Without the catalog the rows are 1-tuples, but the response
   reads `r[1]` and `r[2]`, so it raises `IndexError` (a 500).
5. **`get_pool()` re-reads the .env files on every `get_conn`/`put_conn`**, and closes the pool if
   the values differ, even while connections are checked out.
6. **No statement timeout** on `/us/*` queries; `/us/equity/{symbol}/range` falls back to
   `count(*)` over a symbol's full history when the catalog lacks it.
7. **`POST /us/equity/{symbol}/ingest` checks for existing rows and then inserts, without a lock.**
   There is no unique constraint on `(symbol, time)`, so two concurrent posts can insert the same minute twice.
8. **`/us/health` is public and returns the database host, port and name.**
9. **Schema drift:** `app/db/schema.py` defines `us_equity_ohlcv` without `source`, while the live
   table and the router use it. A fresh `create_tables` would break the router.
10. **500 responses echo database exception text** (`query failed: ...: <psycopg2 message>`).
11. Hygiene: about 60 untracked `us_*.py` scratch scripts and progress JSONs in the repo root.

## What the other services needed (built 2026-12-23)

**CryptoTAEngine** (venue `us_equity`):
- The provider reads `us_equity_ohlcv`, regular hours only, aggregated in SQL with buckets
  anchored at the open. 1h bars start 09:30, 10:30 ... 15:30 ET; 4h bars start 09:30 and 13:30;
  1d bars are labelled with the trade date.
- NYSE calendar: rule-based holidays, special closures and early closes. Coverage is counted in
  sessions, not minutes.
- Costs: `us_equity:cash`, 1 bp commission plus 5 bps slippage. Positions are long only, whole shares, 252 periods a year.
- Regime labels come from SPY. Timeframes are 1h, 4h and 1d, so US runs can pass the timescale gate.
- Preflight refuses windows that contain probable splits.
- API: `GET /data/symbols?exchange=us_equity&prefix=`, `GET /data/corporate-actions`.
  `/data/coverage`, `/backtest/run` and `/validation/run` accept `us_equity`.

**CryptoWebServer:**
- The historical charts and trendlines support `us_equity` (regular hours) and `us_futures`
  (all hours, daily bars by CME trade date), aggregated in SQL.
- `/api/symbols/search` searches the catalog. The symbol list adds the 300 US equities with the
  most history plus the futures.
- A shared `SymbolSearch` box. The validation and backtest forms gain US equities, limited to
  long-only strategies and the timeframes the venue supports.
- Market Data Admin gains a read-only "US Markets" tab (health, catalog, coverage, latest bars,
  option bars by expiry) over the existing proxy.
- Live updates are disabled for US venues, since there is no US stream.
- The kline table name is now validated; the old code formatted user input into SQL.

**Not built (needs owner input):** live US trading (broker choice; CryptoDecisionEngine has no US
venue), options and futures backtesting (contract rolls, multipliers, margin), US splits and
dividends source, and a US live stream.
