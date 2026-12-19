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
from datetime import datetime
from typing import Optional, List, Dict
import logging
import re

from data.storage.timeseries import timeseries_db
from core.exceptions import DataFetchError
from core.config import settings
from data.coverage import build_report, CoverageReport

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


# Global instance
shared_timescale_provider = SharedTimescaleProvider()
