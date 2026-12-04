"""
Celery tasks for distributed backtesting.

The worker re-fetches OHLCV. Args are JSON-serializable only.
"""
import logging
import traceback
from datetime import datetime
from typing import Any, Dict, Optional

from celery_app import celery_app
from backtesting.engine import BacktestEngine
from backtesting.signal_run import run_signal_backtest
from core.exceptions import BacktestError, DataCoverageError
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data.storage.database import BacktestRun, db_manager
from strategies.registry import get_strategy_class
from strategies.signals.registry import SIGNAL_REGISTRY
from utils.cache import backtest_cache
from validation.recording import record_manual_run, record_optimisation

logger = logging.getLogger(__name__)


def _parse_dt(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def _session():
    if db_manager.engine is None or db_manager.SessionLocal is None:
        db_manager.initialize()
    return db_manager.SessionLocal()


def _mark(job_id: str, **fields) -> None:
    db = _session()
    try:
        run = db.query(BacktestRun).filter(BacktestRun.id == job_id).first()
        if not run:
            return
        for key, value in fields.items():
            setattr(run, key, value)
        db.commit()
    finally:
        db.close()


@celery_app.task(bind=True, max_retries=1, default_retry_delay=5)
def run_backtest_task(
    self,
    job_id: str,
    strategy: str,
    symbol: str,
    exchange: str,
    start_date: str,
    end_date: str,
    timeframe: str,
    initial_capital: float,
    commission: float,
    parameters: Optional[Dict[str, Any]] = None,
):
    """Run a backtest. Worker crash → retry once → failed with traceback."""
    parameters = parameters or {}
    logger.info("Starting backtest task %s %s %s/%s", job_id, strategy, exchange, symbol)
    _mark(job_id, status="running", error_message=None)

    try:
        is_signal = strategy in SIGNAL_REGISTRY
        strategy_class = None if is_signal else get_strategy_class(strategy)
        if not is_signal and not strategy_class:
            raise BacktestError(f"Unknown strategy: {strategy}")

        start = _parse_dt(start_date)
        end = _parse_dt(end_date)
        provider = SharedTimescaleProvider()
        report = provider.assess_coverage(exchange, symbol, start, end)
        if not report.ok:
            raise DataCoverageError(report.to_detail())

        if is_signal:
            result = run_signal_backtest(
                job_id=job_id, strategy=strategy, symbol=symbol, exchange=exchange,
                timeframe=timeframe, start=start, end=end, initial_capital=initial_capital,
                commission=commission, parameters=parameters, provider=provider,
                data_coverage=report.to_detail(),
            )
        else:
            data = provider.fetch_ohlcv(
                symbol=symbol,
                timeframe=timeframe,
                start_date=start,
                end_date=end,
                exchange=exchange,
            )
            if data is None or data.empty:
                raise DataCoverageError(report.to_detail())

            engine = BacktestEngine()
            result = engine.run_backtest(
                strategy_class=strategy_class,
                data=data,
                initial_capital=initial_capital,
                commission=commission,
                parameters=parameters,
                strategy_id=strategy,
                symbol=symbol,
                data_coverage=report.to_detail(),
            )

        # A run that cannot be written to the trial ledger fails.
        ledger = _session()
        try:
            record_manual_run(
                ledger, strategy=strategy, symbol=symbol, exchange=exchange, timeframe=timeframe,
                parameters=result.get("parameters") if is_signal else parameters,
                result=result, run_id=job_id, initial_capital=initial_capital,
            )
        finally:
            ledger.close()

        metrics = result.get("metrics") or {}
        _mark(
            job_id,
            status="completed",
            final_capital=result.get("final_capital"),
            total_return=metrics.get("total_return"),
            sharpe_ratio=metrics.get("sharpe_ratio"),
            max_drawdown=metrics.get("max_drawdown"),
            total_trades=metrics.get("total_trades"),
            win_rate=metrics.get("win_rate"),
            execution_time=result.get("execution_time"),
            full_results=result,
            error_message=None,
        )

        backtest_cache.cache_backtest_result(
            strategy=strategy,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            parameters=parameters,
            result=result,
            exchange=exchange,
            timeframe=timeframe,
            commission=commission,
            initial_capital=initial_capital,
        )
        logger.info("Backtest task %s completed", job_id)
        return {"job_id": job_id, "status": "completed"}

    except Exception as exc:
        tb = traceback.format_exc()
        logger.error("Backtest task %s failed: %s", job_id, exc, exc_info=True)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc)
        _mark(job_id, status="failed", error_message=tb[-4000:])
        raise


@celery_app.task
def run_optimization_task(
    job_id: str,
    strategy_name: str,
    symbol: str,
    exchange: str,
    start_date: str,
    end_date: str,
    timeframe: str,
    parameter_grid: Dict[str, list],
    optimization_metric: str,
    initial_capital: float,
    commission: float,
):
    logger.info("Starting optimization task %s", job_id)
    strategy_class = get_strategy_class(strategy_name)
    if not strategy_class:
        raise BacktestError(f"Unknown strategy: {strategy_name}")

    provider = SharedTimescaleProvider()
    data = provider.fetch_ohlcv(
        symbol=symbol,
        timeframe=timeframe,
        start_date=_parse_dt(start_date),
        end_date=_parse_dt(end_date),
        exchange=exchange,
    )
    engine = BacktestEngine()
    result = engine.optimize_parameters(
        strategy_class=strategy_class,
        data=data,
        parameter_grid=parameter_grid,
        optimization_metric=optimization_metric,
        initial_capital=initial_capital,
        commission=commission,
    )
    ledger = _session()
    try:
        record_optimisation(ledger, strategy=strategy_name, symbol=symbol, exchange=exchange,
                            timeframe=timeframe, optimisation=result, run_id=job_id)
    finally:
        ledger.close()
    return result
