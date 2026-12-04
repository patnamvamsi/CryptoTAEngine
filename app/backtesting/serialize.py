"""JSON-safe conversion for backtest results stored in Postgres / Celery."""
from datetime import date, datetime
from typing import Any

import numpy as np


def jsonable(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    # bool is a subclass of int, so it must be tested first.
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.floating, float)):
        value = float(obj)
        if np.isnan(value) or np.isinf(value):
            return None
        return value
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, str):
        return obj
    return obj
