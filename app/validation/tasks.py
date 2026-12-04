"""Celery task for validation runs."""
from __future__ import annotations

import logging
import traceback
from datetime import datetime, timedelta

from celery_app import celery_app
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data.storage.database import db_manager
from validation.pipeline import run_validation
from validation.store import ValidationRun, create_validation_tables

logger = logging.getLogger(__name__)

SOFT_TIME_LIMIT = 14400
TIME_LIMIT = 15000
_tables_ready = False


def _sessions():
    global _tables_ready
    if db_manager.engine is None or db_manager.SessionLocal is None:
        db_manager.initialize()
    if not _tables_ready:
        create_validation_tables(db_manager.engine)
        _tables_ready = True
    return db_manager.SessionLocal()


def is_stale(row: ValidationRun, now: datetime = None) -> bool:
    """A run marked running for longer than a task may live has lost its worker."""
    started = (row.request or {}).get("started_at")
    since = datetime.fromisoformat(started) if started else row.created_at
    return (now or datetime.utcnow()) - since > timedelta(seconds=TIME_LIMIT)


def _claim(validation_id: str):
    """Mark the run started. Returns None, or why this delivery must do nothing."""
    session = _sessions()
    try:
        row = session.get(ValidationRun, validation_id)
        if row is None:
            return "missing"
        if row.status in ("completed", "failed"):
            return row.status
        if row.status == "running" and not is_stale(row):
            return "already_running"
        row.status = "running"
        row.request = {**(row.request or {}), "started_at": datetime.utcnow().isoformat()}
        session.commit()
        return None
    finally:
        session.close()


def _fail(validation_id: str, message: str) -> None:
    session = _sessions()
    try:
        row = session.get(ValidationRun, validation_id)
        if row is not None:
            row.status, row.finished_at, row.error_message = "failed", datetime.utcnow(), message[-4000:]
            session.commit()
    finally:
        session.close()


@celery_app.task(bind=True, name="validation.run", max_retries=0,
                 soft_time_limit=SOFT_TIME_LIMIT, time_limit=TIME_LIMIT, acks_late=True)
def run_validation_task(self, validation_id: str):
    skip = _claim(validation_id)
    if skip:
        logger.info("validation %s not run: %s", validation_id, skip)
        return {"validation_id": validation_id, "status": skip}
    try:
        report = run_validation(validation_id, _sessions, SharedTimescaleProvider())
    except Exception:
        logger.error("validation %s crashed", validation_id, exc_info=True)
        _fail(validation_id, traceback.format_exc())
        raise
    return {"validation_id": validation_id, "status": report["status"]}
