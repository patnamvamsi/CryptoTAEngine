"""
Pydantic models for API requests and responses.
"""
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, List, Any
from datetime import datetime
from enum import Enum


def known_strategy(name: str) -> str:
    """A legacy Backtrader strategy or a signal strategy."""
    from strategies.registry import STRATEGY_REGISTRY
    from strategies.signals.registry import SIGNAL_REGISTRY

    if name not in STRATEGY_REGISTRY and name not in SIGNAL_REGISTRY:
        raise ValueError(f"Unknown strategy: {name}")
    return name


class StrategyType(str, Enum):
    """The legacy Backtrader strategies only. Requests accept any registered id."""
    RSI = "rsi"
    MACD = "macd"
    BOLLINGER = "bollinger"


class BacktestStatus(str, Enum):
    """Backtest job status."""
    SUBMITTED = "submitted"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TimeFrame(str, Enum):
    """Available timeframes."""
    MINUTE_1 = "1m"
    MINUTE_5 = "5m"
    MINUTE_15 = "15m"
    MINUTE_30 = "30m"
    HOUR_1 = "1h"
    HOUR_4 = "4h"
    DAY_1 = "1d"


class Exchange(str, Enum):
    """Available exchanges."""
    BINANCE = "binance"
    ZERODHA = "zerodha"
    US_EQUITY = "us_equity"
    US_FUTURES = "us_futures"
    US_OPTIONS = "us_options"


# Request Models
class BacktestRequest(BaseModel):
    """Request model for backtesting a strategy."""
    strategy: str = Field(..., description="Trading strategy to backtest")
    symbol: str = Field(..., description="Trading pair symbol (e.g., BTCUSDT)")
    exchange: Exchange = Field(Exchange.BINANCE, description="Exchange to fetch data from")
    start_date: datetime = Field(..., description="Backtest start date")
    end_date: datetime = Field(..., description="Backtest end date")
    timeframe: TimeFrame = Field(TimeFrame.MINUTE_15, description="Data timeframe")
    initial_capital: float = Field(10000.0, gt=0, description="Initial capital for backtest")
    commission: float = Field(0.001, ge=0, le=0.1, description="Trading commission rate")
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Strategy-specific parameters")

    @validator('strategy')
    def validate_strategy(cls, v):
        return known_strategy(v)

    @validator('end_date')
    def validate_dates(cls, v, values):
        """Ensure end_date is after start_date."""
        if 'start_date' in values and v <= values['start_date']:
            raise ValueError('end_date must be after start_date')
        return v

    class Config:
        json_schema_extra = {
            "example": {
                "strategy": "rsi",
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "start_date": "2023-01-01T00:00:00",
                "end_date": "2023-12-31T23:59:59",
                "timeframe": "15m",
                "initial_capital": 10000.0,
                "commission": 0.001,
                "parameters": {
                    "rsi_period": 14,
                    "oversold": 30,
                    "overbought": 70
                }
            }
        }


class OptimizationRequest(BaseModel):
    """Request model for strategy parameter optimization."""
    strategy: str
    symbol: str
    exchange: Exchange = Exchange.BINANCE
    start_date: datetime
    end_date: datetime
    timeframe: TimeFrame = TimeFrame.MINUTE_15
    initial_capital: float = 10000.0
    parameter_grid: Dict[str, List[Any]] = Field(..., description="Parameters to optimize")
    optimization_metric: str = Field("sharpe_ratio", description="Metric to optimize")

    @validator('strategy')
    def validate_strategy(cls, v):
        return known_strategy(v)

    class Config:
        json_schema_extra = {
            "example": {
                "strategy": "rsi",
                "symbol": "BTCUSDT",
                "exchange": "binance",
                "start_date": "2023-01-01T00:00:00",
                "end_date": "2023-12-31T23:59:59",
                "timeframe": "15m",
                "initial_capital": 10000.0,
                "parameter_grid": {
                    "rsi_period": [10, 14, 20],
                    "oversold": [25, 30, 35],
                    "overbought": [65, 70, 75]
                },
                "optimization_metric": "sharpe_ratio"
            }
        }


class DataFetchRequest(BaseModel):
    """Request model for fetching historical data."""
    symbol: str
    start_date: datetime
    end_date: datetime
    timeframe: TimeFrame = TimeFrame.MINUTE_15
    source: str = Field("binance", description="Data source provider")


# Response Models
class PerformanceMetrics(BaseModel):
    """Performance metrics from a backtest."""
    # Returns
    total_return: float = Field(..., description="Total return percentage")
    annual_return: float = Field(..., description="Annualized return percentage")
    cagr: float = Field(..., description="Compound Annual Growth Rate")

    # Risk
    volatility: float = Field(..., description="Annualized volatility")
    max_drawdown: float = Field(..., description="Maximum drawdown percentage")
    var_95: float = Field(..., description="Value at Risk (95%)")
    cvar_95: float = Field(..., description="Conditional Value at Risk (95%)")

    # Risk-Adjusted
    sharpe_ratio: float = Field(..., description="Sharpe ratio")
    sortino_ratio: float = Field(..., description="Sortino ratio")
    calmar_ratio: float = Field(..., description="Calmar ratio")

    # Trading
    total_trades: int = Field(..., description="Total number of trades")
    win_rate: float = Field(..., description="Percentage of winning trades")
    profit_factor: Optional[float] = Field(None, description="Gross profit / Gross loss; null without losses")
    avg_win: float = Field(..., description="Average winning trade")
    avg_loss: float = Field(..., description="Average losing trade")
    avg_trade: float = Field(..., description="Average trade P&L")

    # Optional benchmark comparison
    alpha: Optional[float] = Field(None, description="Alpha vs benchmark")
    beta: Optional[float] = Field(None, description="Beta vs benchmark")

    class Config:
        json_schema_extra = {
            "example": {
                "total_return": 25.5,
                "annual_return": 18.2,
                "cagr": 17.8,
                "volatility": 22.3,
                "max_drawdown": -15.2,
                "var_95": -2.1,
                "cvar_95": -3.5,
                "sharpe_ratio": 1.45,
                "sortino_ratio": 2.1,
                "calmar_ratio": 1.2,
                "total_trades": 120,
                "win_rate": 58.3,
                "profit_factor": 1.8,
                "avg_win": 150.0,
                "avg_loss": -80.0,
                "avg_trade": 45.5
            }
        }


class TradeRecord(BaseModel):
    """Individual trade record."""
    entry_date: datetime
    exit_date: Optional[datetime] = None
    symbol: str
    side: str  # BUY or SELL
    entry_price: float
    exit_price: Optional[float] = None
    quantity: float
    pnl: Optional[float] = None
    pnl_percent: Optional[float] = None
    commission: float = 0.0
    status: str = "open"  # open or closed


class BacktestResult(BaseModel):
    """Complete backtest result."""
    job_id: str
    strategy: str
    symbol: str
    start_date: datetime
    end_date: datetime
    timeframe: TimeFrame
    initial_capital: float
    final_capital: float
    parameters: Dict[str, Any]
    metrics: PerformanceMetrics
    trades: List[TradeRecord]
    equity_curve: List[Dict[str, Any]] = Field(default_factory=list)
    plot_html: Optional[str] = None
    execution_time: float = Field(..., description="Execution time in seconds")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    data_coverage: Optional[Dict[str, Any]] = None
    cost_note: Optional[str] = None
    # us_futures: contract, rolls carried and their cost, interest, margin calls, rolls adjusted
    futures: Optional[Dict[str, Any]] = None
    # us_options: plan, structures opened and dropped, expiries, assignments, costs, interest
    options: Optional[Dict[str, Any]] = None


class BacktestJobResponse(BaseModel):
    """Response when submitting a backtest job."""
    job_id: str
    status: BacktestStatus
    message: str = "Backtest submitted successfully"
    estimated_time: Optional[int] = Field(None, description="Estimated completion time in seconds")


class BacktestStatusResponse(BaseModel):
    """Response for backtest job status check."""
    job_id: str
    status: BacktestStatus
    progress: Optional[float] = Field(None, ge=0, le=100, description="Progress percentage")
    message: Optional[str] = None
    result: Optional[BacktestResult] = None


class OptimizationResult(BaseModel):
    """Result from parameter optimization."""
    job_id: str
    strategy: str
    symbol: str
    best_parameters: Dict[str, Any]
    best_metric_value: float
    optimization_metric: str
    all_results: List[Dict[str, Any]]
    execution_time: float


class HealthResponse(BaseModel):
    """API health check response."""
    status: str = "healthy"
    version: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    services: Dict[str, str] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """Error response model."""
    error: str
    detail: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class DataCoverage(BaseModel):
    """1m hypertable coverage report returned on 409 and GET /data/coverage."""
    error: Optional[str] = None
    table_name: str
    exchange: str
    symbol: str
    start_date: str
    end_date: str
    actual_bars: int
    expected_bars: int
    coverage: float
    threshold: float = 0.95
    table_exists: bool = True
    reason: Optional[str] = None


class StrategyInfo(BaseModel):
    """Registered Backtrader strategy (GET /backtest/strategies)."""
    id: str
    name: str
    parameters: Dict[str, Any] = Field(default_factory=dict)
