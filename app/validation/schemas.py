"""Shared validation dataclasses."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Optional

from backtesting.serialize import jsonable


class GateStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    NA = "NA"


class Verdict(str, Enum):
    approved = "approved"
    needs_review = "needs_review"
    rejected = "rejected"


def to_jsonable(record) -> dict:
    """Dataclass to JSON-safe dict; NaN and +/-inf become None."""
    return jsonable(asdict(record))


@dataclass(frozen=True)
class GateRecord:
    gate: str
    rule: str
    hard: bool
    name: str
    status: GateStatus
    metric: str
    actual: Optional[float]
    threshold: Optional[float]
    detail: str
    book_ref: str
    na_reason: Optional[str] = None

    def __post_init__(self):
        if self.status == GateStatus.NA and not self.na_reason:
            raise ValueError(f"gate {self.gate}: status NA requires na_reason")
