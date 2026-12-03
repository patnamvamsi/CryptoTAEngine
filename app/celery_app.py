"""
Celery application for distributed task processing.

JSON only — never pickle DataFrames. The worker re-fetches OHLCV.
Command (PYTHONPATH=/CryptoTAEngine/app:/CryptoTAEngine):

    celery -A celery_app worker --loglevel=info
"""
from celery import Celery
import logging

from core.config import settings

logger = logging.getLogger(__name__)

celery_app = Celery(
    "cryptota_engine",
    broker=settings.CELERY_BROKER,
    backend=settings.CELERY_BACKEND,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=3600,
    task_soft_time_limit=3300,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=100,
)

logger.info("Celery app configured (json serializer)")

# Register tasks after the app object exists (avoids an import cycle).
from backtesting import tasks as _backtesting_tasks  # noqa: E402,F401
