"""
Backtest API routes.
"""
from data.us_options import split_params
from fastapi import APIRouter, Depends, BackgroundTasks, HTTPException, status as http_status
from sqlalchemy.orm import Session
from typing import Dict, Any
from datetime import datetime
from uuid import uuid4
import logging

from api.dependencies import (
    get_db,
    get_backtest_engine,
    get_backtest_cache,
    get_data_provider,
    verify_api_key,
)
from core.models import (
    BacktestRequest,
    BacktestJobResponse,
    BacktestStatusResponse,
    BacktestResult,
    OptimizationRequest,
    BacktestStatus
)
from data.storage.database import BacktestRun
from backtesting.engine import BacktestEngine
from utils.cache import BacktestCache
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from strategies.registry import STRATEGY_REGISTRY, get_strategy_class, list_strategies
from strategies.signals.registry import SIGNAL_REGISTRY, create, is_multi, list_signal_strategies
from core.exceptions import DataCoverageError, DataFetchError
from backtesting.tasks import run_backtest_task
from validation.recording import record_optimisation

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/backtest",
    tags=["Backtesting"],
    dependencies=[Depends(verify_api_key)],
)

# Alias kept for callers that still import STRATEGY_MAP
STRATEGY_MAP = STRATEGY_REGISTRY


def _exchange_value(exchange) -> str:
    return exchange.value if hasattr(exchange, "value") else exchange


def _raise_coverage(report) -> None:
    raise HTTPException(status_code=409, detail=report.to_detail())


def _preflight_coverage(data_provider: SharedTimescaleProvider, request) -> None:
    exchange = _exchange_value(request.exchange)
    try:
        report = data_provider.assess_coverage(
            exchange=exchange,
            symbol=request.symbol,
            start_date=request.start_date,
            end_date=request.end_date,
        )
    except DataFetchError as e:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "DataCoverage",
                "reason": "fetch_failed",
                "detail": str(e),
                "exchange": exchange,
                "symbol": request.symbol,
            },
        )
    if not report.ok:
        _raise_coverage(report)


def _submit_http_errors(exc: Exception) -> None:
    """Map known failures. HTTPException must not become 500."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, DataCoverageError):
        raise HTTPException(status_code=409, detail=exc.http_detail())
    if isinstance(exc, DataFetchError):
        raise HTTPException(
            status_code=409,
            detail={"error": "DataCoverage", "reason": "fetch_failed", "detail": str(exc)},
        )
    logger.error("Error submitting backtest: %s", exc, exc_info=True)
    raise HTTPException(status_code=500, detail=str(exc))


@router.get("/strategies")
async def get_strategies():
    """Legacy Backtrader strategies followed by signal strategies. Grid is not offered."""
    return {"strategies": list_strategies() + list_signal_strategies()}


@router.post("/run", response_model=BacktestJobResponse)
async def submit_backtest(
    request: BacktestRequest,
    db: Session = Depends(get_db),
    cache: BacktestCache = Depends(get_backtest_cache),
    data_provider: SharedTimescaleProvider = Depends(get_data_provider)
):
    """
    Submit a backtest job.

    The backtest will run in the background and results can be retrieved
    using the returned job_id.
    """
    try:
        exchange = _exchange_value(request.exchange)
        if exchange == "us_futures" and request.strategy not in SIGNAL_REGISTRY:
            raise HTTPException(status_code=422, detail=(
                f"{request.strategy} runs on the legacy engine, which has no futures account "
                "(contracts, rolls, margin); use a signal strategy on us_futures"))
        if exchange == "us_options" and request.strategy not in SIGNAL_REGISTRY:
            raise HTTPException(status_code=422, detail=(
                f"{request.strategy} runs on the legacy engine, which has no options account; "
                "use a signal strategy on us_options"))
        try:
            strategy_params, plan_given = split_params(request.parameters)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        if plan_given is not None and exchange != "us_options":
            raise HTTPException(status_code=422, detail="opt_* parameters apply to exchange us_options only")
        if request.strategy in SIGNAL_REGISTRY:
            if is_multi(SIGNAL_REGISTRY[request.strategy]):
                raise HTTPException(status_code=422, detail=(
                    f"{request.strategy} trades two legs; run it through POST /validation/run "
                    "with symbol 'A|B' (single-series backtests only here)"))
            try:
                create(request.strategy, strategy_params, exchange, request.timeframe.value)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))

        # Check cache first
        cached_result = cache.get_cached_backtest(
            strategy=request.strategy,
            symbol=request.symbol,
            start_date=request.start_date.isoformat(),
            end_date=request.end_date.isoformat(),
            parameters=request.parameters,
            exchange=exchange,
            timeframe=request.timeframe.value,
            commission=request.commission,
            initial_capital=request.initial_capital,
        )

        if cached_result:
            logger.info(f"Returning cached backtest result")
            return BacktestJobResponse(
                job_id=cached_result['job_id'],
                status=BacktestStatus.COMPLETED,
                message="Backtest retrieved from cache"
            )

        _preflight_coverage(data_provider, request)

        # Create database record; the Celery worker re-fetches OHLCV.
        backtest_run = BacktestRun(
            id=str(uuid4()),
            strategy=request.strategy,
            symbol=request.symbol,
            start_date=request.start_date,
            end_date=request.end_date,
            timeframe=request.timeframe.value,
            initial_capital=request.initial_capital,
            commission=request.commission,
            parameters=request.parameters,
            status='submitted'
        )
        db.add(backtest_run)
        db.commit()

        try:
            run_backtest_task.delay(
                job_id=backtest_run.id,
                strategy=request.strategy,
                symbol=request.symbol,
                exchange=exchange,
                start_date=request.start_date.isoformat(),
                end_date=request.end_date.isoformat(),
                timeframe=request.timeframe.value,
                initial_capital=request.initial_capital,
                commission=request.commission,
                parameters=request.parameters or {},
            )
        except Exception as exc:
            logger.error("Failed to enqueue backtest %s: %s", backtest_run.id, exc, exc_info=True)
            backtest_run.status = "failed"
            backtest_run.error_message = f"Celery enqueue failed: {exc}"
            db.commit()
            raise HTTPException(
                status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Backtest queue unavailable",
            )

        return BacktestJobResponse(
            job_id=backtest_run.id,
            status=BacktestStatus.SUBMITTED,
            message="Backtest submitted successfully"
        )

    except Exception as e:
        _submit_http_errors(e)


@router.get("/{job_id}/status", response_model=BacktestStatusResponse)
async def get_backtest_status(
    job_id: str,
    db: Session = Depends(get_db)
):
    """Get the status of a backtest job."""
    backtest_run = db.query(BacktestRun).filter(BacktestRun.id == job_id).first()

    if not backtest_run:
        raise HTTPException(status_code=404, detail="Backtest job not found")

    response = BacktestStatusResponse(
        job_id=job_id,
        status=BacktestStatus(backtest_run.status),
        message=backtest_run.error_message if backtest_run.status == 'failed' else None
    )

    # If completed, include results
    if backtest_run.status == 'completed' and backtest_run.full_results:
        response.result = backtest_run.full_results

    return response


@router.get("/{job_id}/results", response_model=BacktestResult)
async def get_backtest_results(
    job_id: str,
    db: Session = Depends(get_db)
):
    """Get the full results of a completed backtest."""
    backtest_run = db.query(BacktestRun).filter(BacktestRun.id == job_id).first()

    if not backtest_run:
        raise HTTPException(status_code=404, detail="Backtest job not found")

    if backtest_run.status != 'completed':
        raise HTTPException(
            status_code=400,
            detail=f"Backtest is not completed. Current status: {backtest_run.status}"
        )

    # Construct complete result with all required fields
    # Start with full_results (contains metrics, trades, equity_curve, etc.)
    result = backtest_run.full_results.copy() if backtest_run.full_results else {}

    # Override/add required fields from BacktestRun record
    result.update({
        'job_id': backtest_run.id,
        'strategy': backtest_run.strategy,  # Enum value (e.g., 'rsi')
        'symbol': backtest_run.symbol,
        'start_date': backtest_run.start_date.isoformat(),
        'end_date': backtest_run.end_date.isoformat(),
        'timeframe': backtest_run.timeframe,
        'initial_capital': backtest_run.initial_capital,
        'final_capital': backtest_run.final_capital,
        'parameters': backtest_run.parameters,
        'execution_time': backtest_run.execution_time or 0.0,
        'created_at': backtest_run.created_at.isoformat() if backtest_run.created_at else datetime.utcnow().isoformat()
    })

    return result


@router.post("/optimize", response_model=BacktestJobResponse)
async def optimize_strategy(
    request: OptimizationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    engine: BacktestEngine = Depends(get_backtest_engine),
    data_provider: SharedTimescaleProvider = Depends(get_data_provider)
):
    """
    Optimize strategy parameters.

    Runs grid search over parameter combinations to find optimal values.
    """
    try:
        strategy_class = get_strategy_class(request.strategy)
        if not strategy_class:
            raise HTTPException(
                status_code=400,
                detail=f"Parameter optimization is not offered for {request.strategy}",
            )

        _preflight_coverage(data_provider, request)

        exchange = _exchange_value(request.exchange)
        logger.info(f"Fetching data for optimization: {exchange}/{request.symbol}")
        data = data_provider.fetch_ohlcv(
            symbol=request.symbol,
            timeframe=request.timeframe.value,
            start_date=request.start_date,
            end_date=request.end_date,
            exchange=exchange
        )

        if data is None or data.empty:
            report = data_provider.assess_coverage(
                exchange=exchange,
                symbol=request.symbol,
                start_date=request.start_date,
                end_date=request.end_date,
            )
            report.reason = report.reason or "empty"
            _raise_coverage(report)

        from uuid import uuid4
        job_id = str(uuid4())

        # Run optimization in background
        background_tasks.add_task(
            run_optimization_async,
            job_id,
            strategy_class,
            data,
            request,
            engine,
            db
        )

        return BacktestJobResponse(
            job_id=job_id,
            status=BacktestStatus.SUBMITTED,
            message="Optimization submitted successfully"
        )

    except Exception as e:
        _submit_http_errors(e)


# Background task functions
async def run_backtest_async(
    job_id: str,
    strategy_class,
    data,
    request: BacktestRequest,
    engine: BacktestEngine,
    cache: BacktestCache
):
    """Run backtest asynchronously."""
    # Create new database session for background task
    from data.storage.database import db_manager
    db = db_manager.SessionLocal()

    try:
        # Update status to running
        backtest_run = db.query(BacktestRun).filter(BacktestRun.id == job_id).first()
        backtest_run.status = 'running'
        db.commit()

        # Run backtest
        result = engine.run_backtest(
            strategy_class=strategy_class,
            data=data,
            initial_capital=request.initial_capital,
            commission=request.commission,
            parameters=request.parameters
        )

        # Update database
        backtest_run.status = 'completed'
        backtest_run.final_capital = result['final_capital']
        backtest_run.total_return = result['metrics']['total_return']
        backtest_run.sharpe_ratio = result['metrics']['sharpe_ratio']
        backtest_run.max_drawdown = result['metrics']['max_drawdown']
        backtest_run.total_trades = result['metrics']['total_trades']
        backtest_run.win_rate = result['metrics']['win_rate']
        backtest_run.execution_time = result['execution_time']
        backtest_run.full_results = result
        db.commit()

        # Cache result
        cache.cache_backtest_result(
            strategy=request.strategy,
            symbol=request.symbol,
            start_date=request.start_date.isoformat(),
            end_date=request.end_date.isoformat(),
            parameters=request.parameters,
            result=result
        )

        logger.info(f"Backtest {job_id} completed successfully")

    except Exception as e:
        logger.error(f"Backtest {job_id} failed: {e}", exc_info=True)
        backtest_run = db.query(BacktestRun).filter(BacktestRun.id == job_id).first()
        backtest_run.status = 'failed'
        backtest_run.error_message = str(e)
        db.commit()
    finally:
        # Close the database session
        db.close()


async def run_optimization_async(
    job_id: str,
    strategy_class,
    data,
    request: OptimizationRequest,
    engine: BacktestEngine,
    db: Session
):
    """Run optimization asynchronously."""
    try:
        logger.info(f"Starting optimization {job_id}")

        result = engine.optimize_parameters(
            strategy_class=strategy_class,
            data=data,
            parameter_grid=request.parameter_grid,
            optimization_metric=request.optimization_metric,
            initial_capital=request.initial_capital,
            commission=0.001
        )

        from data.storage.database import db_manager
        ledger = db_manager.SessionLocal()
        try:
            record_optimisation(
                ledger, strategy=request.strategy, symbol=request.symbol,
                exchange=_exchange_value(request.exchange), timeframe=request.timeframe.value,
                optimisation=result, run_id=job_id,
            )
        finally:
            ledger.close()

        # Store in database (create OptimizationRun table entry)
        logger.info(f"Optimization {job_id} completed")

    except Exception as e:
        logger.error(f"Optimization {job_id} failed: {e}", exc_info=True)
