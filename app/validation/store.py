"""SQLAlchemy mirrors of migrations/001_validation.sql. Must also work on SQLite."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (JSON, BigInteger, CheckConstraint, Column, Date, DateTime, Float, Index,
                        Integer, LargeBinary, String, Text, UniqueConstraint, text)

from data.storage.database import Base

BigId = BigInteger().with_variant(Integer, "sqlite")


def _in(column: str, values) -> CheckConstraint:
    quoted = ",".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=f"ck_{column}_{values[0]}")


class ValidationProfile(Base):
    __tablename__ = "validation_profiles"

    id = Column(Text, primary_key=True)
    name = Column(Text, nullable=False, unique=True)
    parent_id = Column(Text)
    settings = Column(JSON, nullable=False)
    status = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_by = Column(Text, nullable=False)
    promoted_at = Column(DateTime)
    promoted_by = Column(Text)
    reason = Column(Text)

    __table_args__ = (_in("status", ("baseline", "exploratory", "official")),)


class ValidationRun(Base):
    __tablename__ = "validation_runs"

    id = Column(Text, primary_key=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    finished_at = Column(DateTime)
    strategy = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    exchange = Column(Text, nullable=False)
    timeframe = Column(Text, nullable=False)
    backtest_run_id = Column(Text)
    kind = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default="queued")
    stage = Column(Text)
    stage_note = Column(Text)
    profile_id = Column(Text, nullable=False)
    run_class = Column(Text, nullable=False)
    request = Column(JSON, nullable=False, default=dict)
    gate_report = Column(JSON)
    wfa_result = Column(JSON)
    benchmark_result = Column(JSON)
    montecarlo_result = Column(JSON)
    timescale_result = Column(JSON)
    multiple_testing = Column(JSON)
    sizing = Column(JSON)
    base_reference = Column(JSON)
    bias_disclosures = Column(JSON, nullable=False, default=list)
    sample_disclosure = Column(JSON)
    variants_tested = Column(Integer)
    profiles_seen = Column(Integer)
    code_sha = Column(Text)
    verdict = Column(Text)
    verdict_by = Column(Text)
    verdict_reason = Column(Text)
    error_message = Column(Text)

    __table_args__ = (
        _in("kind", ("full", "gates", "wfa", "montecarlo", "timescale")),
        _in("status", ("queued", "running", "completed", "failed")),
        _in("run_class", ("baseline", "exploratory", "official")),
        _in("verdict", ("approved", "rejected", "needs_review")),
        Index("idx_vr_strategy_symbol", "strategy", "symbol"),
        Index("idx_vr_status", "status"),
        Index("idx_vr_created", "created_at"),
    )


class ValidationAudit(Base):
    __tablename__ = "validation_audit"

    id = Column(BigId, primary_key=True, autoincrement=True)
    at = Column(DateTime, nullable=False, default=datetime.utcnow)
    validation_id = Column(Text)
    profile_id = Column(Text)
    action = Column(Text, nullable=False)
    actor = Column(Text, nullable=False)
    reason = Column(Text, nullable=False)
    before = Column(JSON)
    after = Column(JSON)


class TrialLedger(Base):
    __tablename__ = "trial_ledger"

    id = Column(BigId, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    strategy = Column(String, nullable=False)
    symbol = Column(String, nullable=False)
    exchange = Column(String, nullable=False)
    timeframe = Column(String, nullable=False)
    params = Column(JSON, nullable=False)
    params_hash = Column(String, nullable=False)
    sharpe_net = Column(Float)
    context = Column(String, nullable=False)
    validation_id = Column(String)
    first_run_id = Column(String)

    __table_args__ = (
        UniqueConstraint("strategy", "symbol", "timeframe", "params_hash", name="uq_trial"),
        _in("context", ("base_run", "wfa_is", "manual")),
        Index("idx_tl_symbol", "symbol", "created_at"),
    )


class TrialSeriesCache(Base):
    __tablename__ = "trial_series_cache"

    trial_id = Column(BigInteger, primary_key=True)
    span_start = Column(Date, primary_key=True)
    span_end = Column(Date, primary_key=True)
    cost_hash = Column(Text, primary_key=True)
    code_version = Column(Text, primary_key=True)
    daily_sharpe = Column(Float, nullable=False)
    n_days = Column(Integer, nullable=False)
    returns = Column(LargeBinary)     # daily returns (encode_returns); NULL in rows before 002


TABLES = [m.__table__ for m in
          (ValidationProfile, ValidationRun, ValidationAudit, TrialLedger, TrialSeriesCache)]


def create_validation_tables(engine) -> None:
    Base.metadata.create_all(bind=engine, tables=TABLES)
    if engine.dialect.name == "postgresql":           # migrations/002 for existing tables
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE trial_series_cache ADD COLUMN IF NOT EXISTS returns BYTEA"))


def encode_returns(returns) -> bytes:
    """Daily returns as (int32 days since 1970-01-01, float64 value) pairs."""
    import numpy as np
    import pandas as pd
    index = pd.DatetimeIndex(returns.index)
    if index.tz is not None:
        index = index.tz_convert("UTC").tz_localize(None)
    days = index.normalize().values.astype("datetime64[D]").astype("int32")
    values = np.asarray(returns, dtype="float64")
    return np.int32(len(days)).tobytes() + days.tobytes() + values.tobytes()


def decode_returns(blob: bytes):
    import numpy as np
    import pandas as pd
    n = int(np.frombuffer(blob[:4], dtype="int32")[0])
    days = np.frombuffer(blob[4:4 + 4 * n], dtype="int32")
    values = np.frombuffer(blob[4 + 4 * n:4 + 12 * n], dtype="float64")
    return pd.Series(values.copy(), index=pd.DatetimeIndex(days.astype("datetime64[D]")))
