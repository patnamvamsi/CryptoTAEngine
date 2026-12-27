"""
Data provider that reads from CryptoMarketData's existing TimescaleDB tables.

This provider integrates with the CryptoMarketData microservice which
continuously populates TimescaleDB with OHLCV data from Binance and Zerodha.

Table naming convention (from CryptoMarketData):
- Binance: binance_{symbol}_kline_{interval}
  Example: binance_btcusdt_kline_1m, binance_ethusdt_kline_5m
- Zerodha: zerodha_{symbol}_kline_{interval}
  Example: zerodha_reliance_kline_1m, zerodha_tcs_kline_1h
"""
from sqlalchemy import text
import pandas as pd
from datetime import date, datetime
from typing import Optional, List, Dict
import logging
import re

from data.storage.timeseries import timeseries_db
from core.exceptions import DataFetchError
from core.config import settings
from data.coverage import build_report, build_session_report, CoverageReport
from data import us_market, us_futures, us_options

_TABLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*_kline_1m$")

logger = logging.getLogger(__name__)


class SharedTimescaleProvider:
    """
    Data provider that reads from CryptoMarketData's existing TimescaleDB.

    Benefits:
    - No data duplication
    - Real-time data from CryptoMarketData's streaming
    - Access to multiple exchanges (Binance, Zerodha)
    - Historical data already populated
    """

    # Timeframe mapping (consistent with CryptoMarketData)
    TIMEFRAME_MAP = {
        '1m': '1m',
        '3m': '3m',
        '5m': '5m',
        '15m': '15m',
        '30m': '30m',
        '1h': '1h',
        '2h': '2h',
        '4h': '4h',
        '6h': '6h',
        '8h': '8h',
        '12h': '12h',
        '1d': '1d',
        '3d': '3d',
        '1w': '1w',
        '1M': '1M'
    }

    def __init__(self):
        """Initialize the shared TimescaleDB provider."""
        self.db = timeseries_db
        if self.db.engine is None:
            self.db.initialize()

        logger.info("Initialized SharedTimescaleProvider (using CryptoMarketData tables)")

    def _get_timeframe_minutes(self, timeframe: str) -> int:
        """Convert timeframe string to minutes"""
        mapping = {
            '1m': 1,
            '3m': 3,
            '5m': 5,
            '15m': 15,
            '30m': 30,
            '1h': 60,
            '2h': 120,
            '4h': 240,
            '6h': 360,
            '8h': 480,
            '12h': 720,
            '1d': 1440,
            '3d': 4320,
            '1w': 10080,
            '1M': 43200
        }
        return mapping.get(timeframe, 60)

    def _aggregate_ohlcv(self, df_1m: pd.DataFrame, target_timeframe: str) -> pd.DataFrame:
        """
        Aggregate 1-minute OHLCV data to larger timeframe.

        Args:
            df_1m: DataFrame with 1-minute candles (timestamp as index)
            target_timeframe: Target timeframe (e.g., '15m', '1h', '1d')

        Returns:
            Aggregated DataFrame
        """
        if df_1m.empty:
            return df_1m

        target_minutes = self._get_timeframe_minutes(target_timeframe)

        if target_minutes == 1:
            return df_1m

        # Pandas resample requires DatetimeIndex
        if not isinstance(df_1m.index, pd.DatetimeIndex):
            df_1m.index = pd.to_datetime(df_1m.index)

        # Resample to target timeframe
        freq_map = {
            3: '3min', 5: '5min', 15: '15min', 30: '30min',
            60: '1h', 120: '2h', 240: '4h', 360: '6h',
            480: '8h', 720: '12h', 1440: '1D', 4320: '3D',
            10080: '1W', 43200: '1MS'
        }
        freq = freq_map.get(target_minutes, f'{target_minutes}min')

        agg_spec = {
            'open': 'first',
            'high': 'max',
            'low': 'min',
            'close': 'last',
            'volume': 'sum',
        }
        if 'trades' in df_1m.columns:
            agg_spec['trades'] = 'sum'
        if 'quote_volume' in df_1m.columns:
            agg_spec['quote_volume'] = 'sum'

        # label/closed left matches the live closer: bar T is [T, T+interval).
        aggregated = df_1m.resample(freq, label='left', closed='left').agg(agg_spec).dropna()

        if not aggregated.empty:
            last_ts = df_1m.index.max()
            bucket_end = aggregated.index + pd.Timedelta(minutes=target_minutes)
            # Drop the last incomplete bucket so a forming bar never enters a backtest.
            aggregated = aggregated[bucket_end <= last_ts + pd.Timedelta(minutes=1)]

        logger.info(f"Aggregated {len(df_1m)} 1m candles to {len(aggregated)} {target_timeframe} candles")
        return aggregated

    def _get_table_name(self, exchange: str, symbol: str, timeframe: str = '1m') -> str:
        """
        Construct table name following CryptoMarketData convention.

        IMPORTANT: All data is stored in 1-minute tables only.
        Aggregation to other timeframes happens in Python.

        Args:
            exchange: 'binance' or 'zerodha'
            symbol: Trading symbol (lowercase)
            timeframe: Ignored - always returns 1m table

        Returns:
            Table name like: binance_btcusdt_kline_1m
        """
        # Normalize inputs
        exchange = exchange.lower()
        symbol = symbol.lower()

        # ALWAYS use 1m - all data stored as 1-minute candles
        table_name = f"{exchange}_{symbol}_kline_1m"
        if not _TABLE_NAME_RE.match(table_name):
            raise DataFetchError(f"Invalid table name derived from {exchange}/{symbol}")
        return table_name

    def _execute(self, statement, params=None):
        if self.db.engine is None:
            self.db.initialize()
        with self.db.engine.connect() as conn:
            return conn.execute(statement, params or {})

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = '1m',
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        exchange: str = 'binance',
        limit: Optional[int] = None
    ) -> pd.DataFrame:
        """
        Fetch OHLCV data from existing CryptoMarketData tables.

        IMPORTANT: Data is always queried from 1m tables and aggregated to target timeframe.

        Args:
            symbol: Trading symbol (e.g., 'BTCUSDT', 'RELIANCE')
            timeframe: Candle interval (1m, 5m, 15m, 1h, etc.) - will be aggregated from 1m
            start_date: Start datetime (optional)
            end_date: End datetime (optional)
            exchange: 'binance' or 'zerodha'
            limit: Maximum number of candles to fetch (of target timeframe)

        Returns:
            DataFrame with columns: [timestamp, open, high, low, close, volume, ...]
        """
        if us_market.is_us(exchange):
            return self._fetch_us(symbol, timeframe, start_date, end_date, exchange, limit)
        if us_futures.is_futures(exchange):
            return self._fetch_futures(symbol, timeframe, start_date, end_date, limit)
        try:
            # Always query 1m table
            table_name = self._get_table_name(exchange, symbol, '1m')

            logger.info(
                f"Fetching {timeframe} OHLCV from {table_name}: "
                f"{start_date} to {end_date}, limit={limit}"
            )

            # Build query
            query_parts = [f"SELECT * FROM {table_name}"]
            params = {}

            # Add WHERE clauses
            where_clauses = []
            if start_date:
                where_clauses.append("open_time >= :start_date")
                params['start_date'] = start_date
            if end_date:
                where_clauses.append("open_time <= :end_date")
                params['end_date'] = end_date

            if where_clauses:
                query_parts.append("WHERE " + " AND ".join(where_clauses))

            # Add ordering
            query_parts.append("ORDER BY open_time ASC")

            # Add limit
            if limit:
                query_parts.append(f"LIMIT :limit")
                params['limit'] = limit

            query_str = " ".join(query_parts)
            query = text(query_str)

            # Execute query
            df_1m = pd.read_sql(query, self.db.engine, params=params)

            if df_1m.empty:
                logger.warning(f"No data found in {table_name}")
                return df_1m

            # Rename columns to standard format
            column_mapping = {
                'open_time': 'timestamp',
                'open': 'open',
                'high': 'high',
                'low': 'low',
                'close': 'close',
                'volume': 'volume',
                'trades': 'trades',
                'quote_asset_volume': 'quote_volume'
            }

            df_1m = df_1m.rename(columns={k: v for k, v in column_mapping.items() if k in df_1m.columns})

            # Set timestamp as index
            if 'timestamp' in df_1m.columns:
                df_1m['timestamp'] = pd.to_datetime(df_1m['timestamp'])
                df_1m.set_index('timestamp', inplace=True)

            logger.info(f"Fetched {len(df_1m)} 1m candles from {table_name}")

            # Aggregate to target timeframe if needed
            if timeframe != '1m':
                df = self._aggregate_ohlcv(df_1m, timeframe)
            else:
                df = df_1m

            # Apply limit after aggregation (if specified)
            if limit and len(df) > limit:
                df = df.tail(limit)

            logger.info(f"Returning {len(df)} {timeframe} candles")
            return df

        except Exception as e:
            logger.error(f"Error fetching OHLCV from {table_name}: {e}", exc_info=True)
            raise DataFetchError(f"Failed to fetch OHLCV: {e}")

    def get_available_symbols(self, exchange: str = 'binance', active_only: bool = True) -> List[Dict]:
        """
        Get list of available symbols from CryptoMarketData.

        Args:
            exchange: 'binance' or 'zerodha'
            active_only: Only return active symbols

        Returns:
            List of symbol dictionaries
        """
        if us_market.is_us(exchange):
            return self.us_symbols(exchange)
        if us_futures.is_futures(exchange):
            return self.futures_symbols()
        try:
            if exchange.lower() == 'binance':
                # Query binance_symbols table
                query = """
                    SELECT symbol, status, baseAsset as base_asset,
                           quoteAsset as quote_asset, priority, active
                    FROM binance_symbols
                """
                if active_only:
                    query += " WHERE active = true"
                query += " ORDER BY priority DESC, symbol ASC"

            else:  # zerodha or unified symbols table
                query = """
                    SELECT symbol, status, base_asset, quote_asset,
                           priority, active, exchange
                    FROM symbols
                    WHERE exchange = :exchange
                """
                if active_only:
                    query += " AND active = true"
                query += " ORDER BY priority DESC, symbol ASC"

            df = pd.read_sql(
                text(query),
                self.db.engine,
                params={'exchange': exchange} if exchange != 'binance' else {}
            )

            return df.to_dict('records')

        except Exception as e:
            logger.error(f"Error fetching symbols: {e}")
            return []

    def check_table_exists(self, exchange: str, symbol: str, timeframe: str = '1m') -> bool:
        """
        Check if table exists for given symbol.

        Args:
            exchange: 'binance' or 'zerodha'
            symbol: Trading symbol
            timeframe: Ignored - always checks 1m table

        Returns:
            True if 1m table exists
        """
        if us_market.is_us(exchange):
            return self._us_catalog_row(exchange, symbol) is not None
        if us_futures.is_futures(exchange):
            return self._futures_catalog_row(symbol) is not None
        try:
            table_name = self._get_table_name(exchange, symbol, '1m')

            query = text("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables
                    WHERE table_schema = 'public'
                    AND table_name = :table_name
                )
            """)

            result = self._execute(query, {'table_name': table_name})
            exists = result.scalar()

            logger.debug(f"Table {table_name} exists: {exists}")
            return exists

        except Exception as e:
            logger.error(f"Error checking table existence: {e}")
            return False

    def get_latest_timestamp(self, exchange: str, symbol: str, timeframe: str = '1m') -> Optional[datetime]:
        """
        Get the most recent timestamp for a symbol.

        Args:
            exchange: 'binance' or 'zerodha'
            symbol: Trading symbol
            timeframe: Ignored - always checks 1m table

        Returns:
            Latest timestamp or None
        """
        if us_market.is_us(exchange):
            row = self._us_catalog_row(exchange, symbol)
            return row["last_ts"] if row else None
        if us_futures.is_futures(exchange):
            row = self._futures_catalog_row(symbol)
            return row["last_ts"] if row else None
        try:
            table_name = self._get_table_name(exchange, symbol, '1m')

            query = text(f"""
                SELECT MAX(open_time) as latest
                FROM {table_name}
            """)

            result = self._execute(query)
            row = result.fetchone()

            return row[0] if row and row[0] else None

        except Exception as e:
            logger.error(f"Error getting latest timestamp: {e}")
            return None

    def get_data_summary(
        self,
        exchange: str,
        symbol: str,
        timeframe: str = '1m',
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict:
        """
        Get summary statistics for a symbol (optionally windowed).
        """
        try:
            table_name = self._get_table_name(exchange, symbol, '1m')

            where = []
            params: Dict = {}
            if start_date:
                where.append("open_time >= :start_date")
                params["start_date"] = start_date
            if end_date:
                where.append("open_time <= :end_date")
                params["end_date"] = end_date
            where_sql = (" WHERE " + " AND ".join(where)) if where else ""

            query = text(f"""
                SELECT
                    COUNT(*) as count,
                    MIN(open_time) as min_time,
                    MAX(open_time) as max_time,
                    MIN(low) as min_price,
                    MAX(high) as max_price,
                    SUM(volume) as total_volume
                FROM {table_name}
                {where_sql}
            """)

            result = self._execute(query, params)
            row = result.fetchone()

            if row:
                return {
                    'table_name': table_name,
                    'count': row[0],
                    'min_time': row[1],
                    'max_time': row[2],
                    'min_price': float(row[3]) if row[3] else None,
                    'max_price': float(row[4]) if row[4] else None,
                    'total_volume': float(row[5]) if row[5] else None
                }

            return {}

        except Exception as e:
            logger.error(f"Error getting data summary: {e}")
            return {}

    def count_bars(
        self,
        exchange: str,
        symbol: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> int:
        summary = self.get_data_summary(
            exchange, symbol, start_date=start_date, end_date=end_date
        )
        return int(summary.get("count") or 0)

    def fetch_funding(self, symbol: str, start_date: datetime, end_date: datetime):
        """8-hourly perpetual funding rates (fraction of notional; + = longs pay shorts) stored by
        CryptoMarketData (D-05), as a Series indexed by funding time. Point in time: only rows with
        available_at <= ts are stored. Empty when the series or table does not exist."""
        import pandas as pd
        from sqlalchemy import text as _text
        try:
            rows = self._execute(_text(
                "SELECT ts, close FROM external_series_daily WHERE series_id = :s "
                "AND ts >= :a AND ts < :b ORDER BY ts"),
                {"s": f"binance:funding_8h:{symbol.upper()}", "a": start_date, "b": end_date}).fetchall()
        except Exception as exc:
            logger.warning("funding series unavailable for %s: %s", symbol, exc)
            rows = []
        index = pd.DatetimeIndex([r[0] for r in rows], name="ts")
        return pd.Series([float(r[1]) for r in rows], index=index, name=symbol.upper(), dtype="float64")

    def assess_coverage(
        self,
        exchange: str,
        symbol: str,
        start_date: datetime,
        end_date: datetime,
    ) -> CoverageReport:
        if us_market.is_us(exchange):
            return self._us_coverage(exchange, symbol, start_date, end_date)
        if us_futures.is_futures(exchange):
            return self._futures_coverage(symbol, start_date, end_date)
        table_name = self._get_table_name(exchange, symbol, "1m")
        exists = self.check_table_exists(exchange, symbol)
        actual = self.count_bars(exchange, symbol, start_date, end_date) if exists else 0
        return build_report(
            table_name=table_name,
            exchange=exchange,
            symbol=symbol,
            start=start_date,
            end=end_date,
            table_exists=bool(exists),
            actual_bars=actual,
        )

    # ------------------------------------------------------------ US equities (us_market)

    def _fetch_us(self, symbol, timeframe, start_date, end_date, exchange, limit=None) -> pd.DataFrame:
        """Regular-hours bars aggregated in SQL (see data/us_market.py)."""
        try:
            sym = us_market.norm_symbol(symbol)
            if timeframe not in us_market.FRAME_MINUTES:
                raise DataFetchError(f"{exchange} supports {', '.join(us_market.FRAME_MINUTES)}; got {timeframe}")
            if us_options.is_options(exchange) and sym not in us_options.UNDERLYINGS:
                raise DataFetchError(f"us_options supports {', '.join(us_options.UNDERLYINGS)} for now; got {sym}")
            if start_date is None or end_date is None:
                last = self.get_latest_timestamp(exchange, sym) or datetime.utcnow()
                end_date = end_date or last
                if start_date is None:   # enough calendar days for ``limit`` bars (1.6 = weekends, holidays)
                    per_session = us_market.BARS_PER_SESSION[timeframe]
                    span_days = (limit or 500) / per_session * 1.6 + 5
                    start_date = pd.Timestamp(end_date) - pd.Timedelta(days=span_days)
            gap_fill = us_market.gap_fill_adjusted_splits(
                lambda sql, params: self._execute(text(sql), params).fetchall(), sym, start_date)
            rows = self._execute(text(us_market.bars_sql(timeframe, gap_fill)),
                                 {"symbol": sym, "start": start_date, "end": end_date}).fetchall()
            df = us_market.frame_from_rows(rows, timeframe, end=end_date)
            raw, actions = df, []
            if len(df):
                actions = self.us_corporate_actions(sym, df.index[0])
                df, applied = us_market.adjust_for_actions(
                    df, actions, end_date, dividends=settings.US_ADJUST_DIVIDENDS)
                if applied:
                    logger.info("Adjusted %s for %d corporate actions", sym, len(applied))
            if limit and len(df) > limit:
                df = df.tail(limit)
            if us_options.is_options(exchange) and len(df):
                df.attrs["options"] = self._options_terms(sym, raw, actions)
            logger.info("Fetched %d %s regular-hours bars for %s/%s", len(df), timeframe, exchange, sym)
            return df
        except DataFetchError:
            raise
        except Exception as e:
            logger.error("Error fetching US bars for %s: %s", symbol, e, exc_info=True)
            raise DataFetchError(f"Failed to fetch OHLCV: {e}")

    def _options_terms(self, sym: str, raw: pd.DataFrame, actions) -> "us_options.OptionsTerms":
        """Raw closes (strikes are raw), dividends and splits in the window, T-bill rates and the
        cached chain of ``sym`` (data/us_options.py)."""
        first, last = raw.index[0].date(), raw.index[-1].date()
        dividends, splits = [], []
        for ex, kind, ratio, amount in actions:
            ex = ex if isinstance(ex, date) and not isinstance(ex, datetime) else pd.Timestamp(ex).date()
            if kind == "dividend" and amount:
                dividends.append((ex, float(amount)))
            elif kind == "split" and first < ex <= last:
                splits.append(ex)
        if sym not in self._option_chains:
            self._option_chains[sym] = us_options.OptionsChain(
                sym, lambda sql, params: self._execute(text(sql), params).fetchall())
        return us_options.OptionsTerms(
            underlying=sym, raw_close=raw["close"].astype("float64").copy(), dividends=tuple(dividends),
            rates=tuple(self.us_rates(pd.Timestamp(first) - pd.Timedelta(days=14), pd.Timestamp(last) + pd.Timedelta(days=1))),
            splits=tuple(splits), chain=self._option_chains[sym])

    def us_corporate_actions(self, symbol: str, after) -> List[tuple]:
        """(ex_date, action, ratio, amount) with ex_date after ``after`` from the market-data
        service's us_corporate_actions table; [] when the table or the symbol has none (then
        the pipeline's split preflight still guards the run)."""
        try:
            rows = self._execute(text(us_market.ACTIONS_SQL),
                                 {"symbol": us_market.norm_symbol(symbol),
                                  "start": pd.Timestamp(after).date()}).fetchall()
            return [tuple(r) for r in rows]
        except Exception as e:
            logger.warning("US corporate actions unavailable for %s: %s", symbol, e)
            return []

    def _us_catalog_row(self, exchange: str, symbol: str) -> Optional[Dict]:
        try:
            sym = us_market.norm_symbol(symbol)
        except ValueError:
            return None
        try:
            row = self._execute(text(f"SELECT symbol, first_ts, last_ts, rows FROM {us_market.CATALOG_TABLE} "
                                     "WHERE dataset = :d AND symbol = :s"),
                                {"d": us_market.CATALOG_DATASET[exchange.lower()], "s": sym}).fetchone()
        except Exception as e:
            logger.warning("US symbol catalog unavailable: %s", e)
            row = None
            try:     # before the catalog is built: one index probe
                hit = self._execute(text(f"SELECT min(time), max(time) FROM {us_market.EQUITY_TABLE} "
                                         "WHERE symbol = :s"), {"s": sym}).fetchone()
                if hit and hit[0] is not None:
                    return {"symbol": sym, "first_ts": hit[0], "last_ts": hit[1], "rows": None}
            except Exception:
                return None
        if row is None:
            return None
        return {"symbol": row[0], "first_ts": row[1], "last_ts": row[2], "rows": int(row[3] or 0)}

    def us_symbols(self, exchange: str = us_market.US_EQUITY, prefix: Optional[str] = None,
                   limit: int = 200, offset: int = 0, order: str = "rows") -> List[Dict]:
        """Catalog symbols; ``order`` = 'rows' (most history first) or 'symbol'."""
        params = {"d": us_market.CATALOG_DATASET[exchange.lower()], "lim": int(limit), "off": int(offset)}
        where = "dataset = :d"
        if prefix:
            where += " AND symbol LIKE :p"
            params["p"] = prefix.strip().upper().replace("%", "").replace("_", r"\_") + "%"
        order_sql = "rows DESC, symbol" if order == "rows" else "symbol"
        try:
            rows = self._execute(text(f"SELECT symbol, first_ts, last_ts, rows FROM {us_market.CATALOG_TABLE} "
                                      f"WHERE {where} ORDER BY {order_sql} LIMIT :lim OFFSET :off"), params).fetchall()
        except Exception as e:
            logger.error("Error fetching US symbols: %s", e)
            return []
        return [{"symbol": r[0], "exchange": exchange.lower(), "first_ts": r[1], "last_ts": r[2],
                 "rows": int(r[3] or 0), "active": True} for r in rows]

    def _us_coverage(self, exchange, symbol, start_date, end_date) -> CoverageReport:
        catalog = self._us_catalog_row(exchange, symbol)
        sessions = 0
        if catalog is not None:
            row = self._execute(text(
                f"SELECT count(DISTINCT (time AT TIME ZONE 'America/New_York')::date) FROM {us_market.EQUITY_TABLE} "
                "WHERE symbol = :s AND time >= :a AND time <= :b "
                "AND (time AT TIME ZONE 'America/New_York')::time >= TIME '09:30' "
                "AND (time AT TIME ZONE 'America/New_York')::time < TIME '16:00'"),
                {"s": us_market.norm_symbol(symbol), "a": start_date, "b": end_date}).fetchone()
            sessions = int(row[0] or 0) if row else 0
        return build_session_report(table_name=us_market.EQUITY_TABLE, exchange=exchange, symbol=symbol.upper(),
                                    start=start_date, end=end_date, symbol_exists=catalog is not None,
                                    actual_sessions=sessions,
                                    expected_sessions=len(us_market.sessions(start_date, end_date)))

    # ------------------------------------------------------------ US futures (us_futures)

    _roll_cache: Dict[tuple, Optional[object]] = {}
    _option_chains: Dict[str, "us_options.OptionsChain"] = {}   # per underlying, shared by runs

    def _fetch_futures(self, symbol, timeframe, start_date, end_date, limit=None) -> pd.DataFrame:
        """Roll-adjusted bars of a contract's data series, with the account terms attached as
        ``attrs['futures']`` for the order simulator (see data/us_futures.py)."""
        try:
            try:
                spec = us_futures.spec_for(symbol)
            except ValueError as e:
                raise DataFetchError(str(e))
            if timeframe not in us_futures.FRAME_MINUTES:
                raise DataFetchError(f"us_futures supports {', '.join(us_futures.FRAME_MINUTES)}; got {timeframe}")
            if start_date is None or end_date is None:
                last = self.get_latest_timestamp(us_futures.US_FUTURES, symbol) or datetime.utcnow()
                end_date = end_date or last
                if start_date is None:
                    per_session = us_futures.BARS_PER_SESSION[timeframe]
                    start_date = pd.Timestamp(end_date) - pd.Timedelta(days=(limit or 500) / per_session * 1.5 + 5)
            start_date = us_market._as_naive_utc(start_date)
            end_date = us_market._as_naive_utc(end_date)
            rolls = [r for r in self.futures_rolls(spec.symbol, start_date, end_date)
                     if start_date < r.time <= end_date]
            rows = self._execute(text(us_futures.bars_sql(timeframe)), {
                "symbol": spec.data_root, "start": start_date, "end": end_date,
                "rolls": [pd.Timestamp(r.time).tz_localize("UTC").to_pydatetime() for r in rolls]}).fetchall()
            df = us_futures.frame_from_rows(rows, timeframe, ratios=[r.ratio for r in rolls], end=end_date)
            if limit and len(df) > limit:
                df = df.tail(limit)
            df.attrs["futures"] = us_futures.FuturesTerms(
                spec=spec, rolls=tuple(r.time for r in rolls),
                rates=tuple(self.us_rates(start_date - pd.Timedelta(days=14), end_date)),
                leverage=float(settings.US_FUTURES_LEVERAGE))
            df.attrs["futures_rolls"] = [r.as_dict() for r in rolls]
            logger.info("Fetched %d %s bars for us_futures/%s (%s), %d rolls adjusted", len(df), timeframe,
                        spec.symbol, spec.data_root, len(rolls))
            return df
        except DataFetchError:
            raise
        except Exception as e:
            logger.error("Error fetching US futures bars for %s: %s", symbol, e, exc_info=True)
            raise DataFetchError(f"Failed to fetch OHLCV: {e}")

    def us_rates(self, start, end, symbol: str = us_futures.RATE_SYMBOL) -> List[tuple]:
        """(date, percent) of a daily US rate (market-data's us_rates); [] if not loaded, in
        which case no interest is credited (logged)."""
        try:
            rows = self._execute(text(f"SELECT (time AT TIME ZONE 'UTC')::date, close::float8 FROM "
                                      f"{us_futures.RATES_TABLE} WHERE symbol = :s AND time >= :a AND time <= :b "
                                      "ORDER BY time"), {"s": symbol, "a": start, "b": end}).fetchall()
            return [(r[0], float(r[1])) for r in rows if r[1] is not None]
        except Exception as e:
            logger.warning("US rates unavailable (%s): no interest is credited on futures collateral", e)
            return []

    def futures_rolls(self, symbol: str, start, end) -> List["us_futures.Roll"]:
        """Rolls of the contract's data series for expiries that can roll inside [start, end]:
        process cache, then the engine's futures_rolls table, then detection from minute data
        (stored when the window is complete)."""
        spec = us_futures.spec_for(symbol)
        root = spec.data_root
        start, end = us_market._as_naive_utc(start), us_market._as_naive_utc(end)
        expiries = us_futures.quarterly_expiries(start.date(), (end + pd.Timedelta(days=9)).date())
        found = {e: self._roll_cache[(root, e)] for e in expiries if (root, e) in self._roll_cache}
        missing = [e for e in expiries if e not in found]
        if missing:
            stored = self._stored_rolls(root, missing)
            last = self._futures_catalog_row(root)
            last_ts = us_market._as_naive_utc(last["last_ts"]) if last and last.get("last_ts") else None
            for e in missing:
                roll = stored.get(e)
                complete = last_ts is not None and us_futures.window_for(e)[1] < last_ts
                if roll is None:
                    roll = self._detect_roll(spec, e)
                    if roll is not None and complete:
                        self._store_roll(root, spec.proxy, roll)
                    elif roll is not None and roll.confidence < us_futures.OPEN_WINDOW_CONFIDENCE:
                        roll = None     # data ends inside the window: only a clear jump counts yet
                found[e] = roll
                if complete:
                    self._roll_cache[(root, e)] = roll     # an open window is detected again next time
        return sorted((r for r in found.values() if r is not None), key=lambda r: r.time)

    def _detect_roll(self, spec, expiry):
        a, b = us_futures.window_for(expiry)
        fut_rows = self._execute(text(us_futures.ROLL_MINUTES_SQL),
                                 {"symbol": spec.data_root, "start": a, "end": b}).fetchall()
        etf_rows = self._execute(text(us_futures.PROXY_MINUTES_SQL),
                                 {"symbol": spec.proxy, "start": a, "end": b}).fetchall()
        if not fut_rows or not etf_rows:
            return None
        fut = pd.DataFrame(fut_rows, columns=["time", "open", "close"]).set_index("time")
        fut.index = pd.DatetimeIndex(fut.index).tz_convert("UTC").tz_localize(None)
        etf = pd.DataFrame(etf_rows, columns=["time", "close"]).set_index("time")["close"]
        etf.index = pd.DatetimeIndex(etf.index).tz_convert("UTC").tz_localize(None)
        try:
            div_rows = self._execute(text(us_futures.PROXY_DIVIDENDS_SQL),
                                     {"symbol": spec.proxy, "a": a.date(), "b": b.date()}).fetchall()
            dividends = {r[0]: float(r[1]) for r in div_rows if r[1]}
        except Exception as e:
            logger.warning("proxy dividends unavailable for %s: %s", spec.proxy, e)
            dividends = {}
        roll = us_futures.detect_roll(expiry, fut, etf, dividends)
        if roll is not None:
            logger.info("Detected %s roll for %s expiry: %s, gap %.2f pts (%.3f%%), confidence %.1f",
                        spec.data_root, expiry, roll.time, roll.gap, roll.gap_pct, roll.confidence)
        return roll

    @staticmethod
    def _stored_rolls(root: str, expiries) -> Dict:
        try:
            from data.storage.database import FuturesRoll, db_manager
            with db_manager.get_session() as session:
                rows = session.query(FuturesRoll).filter(FuturesRoll.root == root, FuturesRoll.expiry.in_(expiries),
                                                         FuturesRoll.method == us_futures.ROLL_METHOD).all()
                return {r.expiry: us_futures.Roll(r.expiry, r.roll_time, r.gap, r.gap_pct, r.ratio_change_pct,
                                                  r.confidence, r.roll_day) for r in rows}
        except Exception as e:
            logger.warning("futures_rolls table unavailable (%s); detecting from minute data", e)
            return {}

    @staticmethod
    def _store_roll(root: str, proxy: str, roll) -> None:
        try:
            from data.storage.database import FuturesRoll, db_manager
            with db_manager.get_session() as session:
                session.merge(FuturesRoll(root=root, expiry=roll.expiry, roll_time=roll.time, roll_day=roll.roll_day,
                                          gap=float(roll.gap), gap_pct=float(roll.gap_pct),
                                          ratio_change_pct=float(roll.ratio_change_pct),
                                          confidence=float(min(roll.confidence, 1e6)), proxy=proxy,
                                          method=us_futures.ROLL_METHOD))
        except Exception as e:
            logger.warning("could not store the %s %s roll: %s", root, roll.expiry, e)

    def _futures_catalog_row(self, symbol: str) -> Optional[Dict]:
        try:
            root = us_futures.spec_for(symbol).data_root
        except ValueError:
            return None
        try:
            row = self._execute(text(f"SELECT symbol, first_ts, last_ts, rows FROM {us_market.CATALOG_TABLE} "
                                     "WHERE dataset = 'futures_ohlcv' AND symbol = :s"), {"s": root}).fetchone()
            if row is None:
                hit = self._execute(text(f"SELECT min(time), max(time) FROM {us_futures.FUTURES_TABLE} "
                                         "WHERE symbol = :s"), {"s": root}).fetchone()
                row = (root, hit[0], hit[1], None) if hit and hit[0] is not None else None
        except Exception as e:
            logger.warning("US futures catalog unavailable: %s", e)
            return None
        if row is None:
            return None
        return {"symbol": row[0], "first_ts": row[1], "last_ts": row[2], "rows": int(row[3] or 0)}

    def futures_symbols(self) -> List[Dict]:
        out = []
        for sym, spec in us_futures.SPECS.items():
            row = self._futures_catalog_row(sym)
            if row is None:
                continue
            out.append({"symbol": sym, "exchange": us_futures.US_FUTURES, "first_ts": row["first_ts"],
                        "last_ts": row["last_ts"], "rows": row["rows"], "active": True,
                        "data_root": spec.data_root, "multiplier": spec.multiplier, "tick": spec.tick,
                        "default": sym in us_futures.DEFAULT_SYMBOLS})
        return out

    def _futures_coverage(self, symbol, start_date, end_date) -> CoverageReport:
        catalog = self._futures_catalog_row(symbol)
        sessions = 0
        if catalog is not None:
            rows = self._execute(text(
                f"SELECT DISTINCT ((time AT TIME ZONE 'America/New_York') + INTERVAL '6 hours')::date "
                f"FROM {us_futures.FUTURES_TABLE} WHERE symbol = :s AND time >= :a AND time <= :b"),
                {"s": catalog["symbol"], "a": start_date, "b": end_date}).fetchall()
            sessions = len({us_futures.next_trading_day(r[0]) for r in rows})
        expected = us_futures.sessions(start_date, end_date)
        return build_session_report(table_name=us_futures.FUTURES_TABLE, exchange=us_futures.US_FUTURES,
                                    symbol=symbol.upper(), start=start_date, end=end_date,
                                    symbol_exists=catalog is not None, actual_sessions=min(sessions, len(expected)),
                                    expected_sessions=len(expected))


# Global instance
shared_timescale_provider = SharedTimescaleProvider()
