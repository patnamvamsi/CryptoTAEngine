"""Validation runs, profiles, the trial ledger, costs and the kill-switch read."""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from api.dependencies import get_data_provider, get_db, verify_api_key
from backtesting.serialize import jsonable
from core.config import settings
from core.exceptions import DataFetchError
from data.us_options import US_OPTIONS, OptionsPlan
from shared.auth import expected_service_api_key
from strategies.registry import STRATEGY_REGISTRY
from strategies.signals.registry import EXCHANGE_TIMEFRAMES, SIGNAL_REGISTRY, STRICT_VENUES, create, is_multi
from validation.ledger import count_trials, list_trials
from validation.pipeline import build_report, new_run
from validation.profiles import (BASELINE_ID, MIN_REASON, ProfileError, PromotionConflict, clone,
                                 ensure_baseline, get_profile, list_profiles, promote, save,
                                 settings_metadata)
from validation.runner import cost_for, warmup_delta
from validation.store import ValidationAudit, ValidationRun
from validation.tasks import is_stale, run_validation_task
from validation.windows import build_windows, is_months

logger = logging.getLogger(__name__)

KILL_TIMEOUT_S = 2.0


def error(status: int, code: str, reason: Any) -> HTTPException:
    return HTTPException(status_code=status, detail={"error": code, "reason": reason})


class _ErrorShape(APIRoute):
    """Body and query errors use the same shape as every other error here."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def wrapped(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                reason = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
                raise error(422, "invalid_request", reason)

        return wrapped


def _router(prefix: str, tag: str) -> APIRouter:
    return APIRouter(prefix=prefix, tags=[tag], dependencies=[Depends(verify_api_key)], route_class=_ErrorShape)


router = _router("/validation", "Validation")
extras = _router("", "Validation")


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")    # windows, grids and iterations come from strategy and profile

    strategy: str
    # one symbol, or "A|B" for two-leg strategies (file 15; leg order is kept: a first)
    symbol: str = Field(..., pattern=r"^[A-Za-z0-9_]{1,30}(\|[A-Za-z0-9_]{1,30})?$")
    exchange: Literal["binance", "zerodha", "us_equity", "us_futures", "us_options"] = "binance"
    timeframe: str
    start: date
    end: Optional[date] = None
    profile_id: str = BASELINE_ID
    kind: Literal["full", "gates", "wfa", "montecarlo", "timescale"] = "full"
    initial_capital: float = Field(10_000.0, gt=0)
    parameters: Optional[Dict[str, float]] = None
    # us_options only: structure, dte_min, dte_max, otm_pct, width_pct, risk_pct (data/us_options.py);
    # omitted fields take the defaults (call debit spread, 20-45 days, at the money, 2% wide, 10% risk)
    options: Optional[Dict[str, Any]] = None


class ProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_id: str = BASELINE_ID
    name: str = Field(..., min_length=1, max_length=100)
    changes: Dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(..., min_length=1)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actor: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=MIN_REASON)


def _profile_or(session, profile_id: str, status: int):
    if profile_id == BASELINE_ID:
        return ensure_baseline(session)
    profile = get_profile(session, profile_id)
    if profile is None:
        raise error(status, "unknown_profile", profile_id)
    return profile


def _run_or_404(session, validation_id: str) -> ValidationRun:
    row = session.get(ValidationRun, validation_id)
    if row is None:
        raise error(404, "not_found", validation_id)
    return row


def _legs(request: RunRequest):
    return tuple(request.symbol.upper().split("|")) if "|" in request.symbol else None


def _check_legs(request: RunRequest) -> None:
    meta = SIGNAL_REGISTRY[request.strategy]
    legs = _legs(request)
    if request.exchange not in meta.venue_fit and not is_multi(meta) and request.exchange in STRICT_VENUES:
        raise error(422, "invalid_exchange", f"{request.strategy} runs on {', '.join(meta.venue_fit)} only")
    if is_multi(meta):
        if not legs or len(set(legs)) != meta.legs:
            raise error(422, "invalid_symbol", f"{request.strategy} needs symbol 'A|B' with {meta.legs} different legs")
        if request.exchange not in meta.venue_fit:
            raise error(422, "invalid_exchange", f"{request.strategy} runs on {', '.join(meta.venue_fit)} only")
    elif legs:
        raise error(422, "invalid_symbol", f"{request.strategy} takes one symbol, not {request.symbol}")


def _check_options(request: RunRequest) -> Optional[dict]:
    """The full options plan of a us_options run (defaults filled), else None."""
    if request.exchange != US_OPTIONS:
        if request.options:
            raise error(422, "invalid_options", "options apply to exchange us_options only")
        return None
    try:
        return OptionsPlan.from_dict(request.options).as_dict()
    except (TypeError, ValueError) as exc:
        raise error(422, "invalid_options", str(exc))


def _check_parameters(request: RunRequest) -> Optional[dict]:
    if not request.parameters:
        return None
    meta = SIGNAL_REGISTRY[request.strategy]
    grids = {p.name: p.grid for p in meta.params}
    for name, value in request.parameters.items():
        if name not in grids:
            raise error(422, "invalid_parameters", f"unknown parameter {name}")
        if value not in grids[name]:
            raise error(422, "invalid_parameters", f"{name}={value:g} is not a grid value {list(grids[name])}")
    try:
        return create(request.strategy, request.parameters, request.exchange, request.timeframe,
                      legs=_legs(request)).params
    except ValueError as exc:
        raise error(422, "invalid_parameters", str(exc))


def _check_coverage(request: RunRequest, profile, end: date, provider) -> None:
    meta = SIGNAL_REGISTRY[request.strategy]
    start = datetime.combine(request.start, time())
    end_exclusive = datetime.combine(end, time()) + timedelta(days=1)
    warmup = warmup_delta(meta, request.exchange)
    windows = build_windows(start, end_exclusive, is_months(meta.dof_used, profile),
                            profile.get("wfa.oos_months"), warmup.days)
    needed = (windows[0].is_start - warmup).to_pydatetime() if windows else start
    for symbol in _legs(request) or (request.symbol.upper(),):
        try:
            report = provider.assess_coverage(request.exchange, symbol, needed, end_exclusive)
        except DataFetchError as exc:
            raise error(409, "DataCoverage", str(exc))
        if not report.ok:
            raise HTTPException(status_code=409, detail=report.to_detail())


def _duplicate(session, request: RunRequest, end: date, options: Optional[dict] = None) -> Optional[str]:
    rows = session.query(ValidationRun).filter(
        ValidationRun.strategy == request.strategy, ValidationRun.symbol == request.symbol.upper(),
        ValidationRun.exchange == request.exchange, ValidationRun.timeframe == request.timeframe,
        ValidationRun.profile_id == request.profile_id, ValidationRun.kind == request.kind,
        ValidationRun.status.in_(("queued", "running")))
    for row in rows:
        stored = row.request or {}
        if (stored.get("start"), stored.get("end"), stored.get("options")) == (str(request.start), str(end), options):
            if not (row.status == "running" and is_stale(row)):
                return row.id
    return None


@router.post("/run", status_code=202)
def submit(request: RunRequest, db: Session = Depends(get_db), provider=Depends(get_data_provider)):
    if request.strategy in STRATEGY_REGISTRY:
        raise error(422, "legacy_strategy", f"{request.strategy} cannot be validated")
    if request.strategy not in SIGNAL_REGISTRY:
        raise error(404, "unknown_strategy", request.strategy)
    if request.timeframe not in EXCHANGE_TIMEFRAMES[request.exchange]:
        raise error(422, "invalid_timeframe", f"{request.exchange}/{request.timeframe}")
    if request.timeframe not in SIGNAL_REGISTRY[request.strategy].timeframes:
        raise error(422, "invalid_timeframe", f"{request.strategy} does not support {request.timeframe}")
    _check_legs(request)
    end = request.end or date.fromisoformat(settings.VALIDATION_DEFAULT_END)
    if end <= request.start:
        raise error(422, "invalid_span", "end must be after start")
    parameters = _check_parameters(request)
    options = _check_options(request)
    profile = _profile_or(db, request.profile_id, 422)
    existing = _duplicate(db, request, end, options)
    if existing:
        raise HTTPException(status_code=409, detail={"error": "duplicate_inflight", "reason": existing,
                                                     "validation_id": existing})
    _check_coverage(request, profile, end, provider)
    row = new_run(db, strategy=request.strategy, symbol=request.symbol, exchange=request.exchange,
                  timeframe=request.timeframe, start=request.start, end=end, profile=profile, kind=request.kind,
                  initial_capital=request.initial_capital, parameters=parameters, options=options)
    try:
        run_validation_task.delay(row.id)
    except Exception as exc:
        logger.error("failed to enqueue validation %s: %s", row.id, exc, exc_info=True)
        row.status, row.finished_at, row.error_message = "failed", datetime.utcnow(), f"enqueue failed: {exc}"
        db.commit()
        raise error(503, "queue_unavailable", "validation queue unavailable")
    return {"validation_id": row.id, "status": "queued"}


@router.get("")
def listing(strategy: Optional[str] = None, symbol: Optional[str] = None, verdict: Optional[str] = None,
            limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    query = db.query(ValidationRun)
    if strategy:
        query = query.filter(ValidationRun.strategy == strategy)
    if symbol:
        query = query.filter(ValidationRun.symbol == symbol.upper())
    if verdict:
        query = query.filter(ValidationRun.verdict == verdict)
    total = query.count()
    rows = query.order_by(ValidationRun.created_at.desc(), ValidationRun.id).offset(offset).limit(limit)
    fields = ("strategy", "symbol", "exchange", "timeframe", "kind", "status", "stage", "verdict",
              "profile_id", "run_class", "created_at", "finished_at")
    items = [jsonable({"validation_id": r.id, **{f: getattr(r, f) for f in fields}}) for r in rows]
    return {"items": items, "total": total}


# The profile routes must be registered before /{validation_id}.
def _profile_view(profile) -> dict:
    return jsonable(profile.model_dump())


@router.get("/profiles")
def profiles(db: Session = Depends(get_db)):
    ensure_baseline(db)
    return {"profiles": [_profile_view(p) for p in list_profiles(db)], "settings": settings_metadata()}


@router.post("/profiles", status_code=201)
def create_profile(request: ProfileCreate, db: Session = Depends(get_db)):
    parent = _profile_or(db, request.parent_id, 422)
    try:
        return _profile_view(save(db, clone(parent, request.changes, request.name, request.actor)))
    except ProfileError as exc:
        raise error(422, "invalid_profile", exc.violations)


@router.post("/profiles/{profile_id}/promote")
def promote_profile(profile_id: str, request: Decision, db: Session = Depends(get_db)):
    try:
        return _profile_view(promote(db, profile_id, request.actor, request.reason))
    except KeyError:
        raise error(404, "unknown_profile", profile_id)
    except PromotionConflict as exc:
        raise error(409, "not_exploratory", exc.violations)
    except ProfileError as exc:
        raise error(422, "invalid_promotion", exc.violations)


@router.get("/{validation_id}/status")
def status(validation_id: str, db: Session = Depends(get_db)):
    row = _run_or_404(db, validation_id)
    return jsonable({f: getattr(row, f) for f in
                     ("status", "stage", "stage_note", "created_at", "finished_at", "error_message")})


@router.get("/{validation_id}")
def report(validation_id: str, db: Session = Depends(get_db)):
    return build_report(_run_or_404(db, validation_id))


@router.post("/{validation_id}/approve")
def approve(validation_id: str, request: Decision, db: Session = Depends(get_db)):
    """The only change ever made to a verdict."""
    row = _run_or_404(db, validation_id)
    if row.verdict != "needs_review" or row.status != "completed":
        raise error(409, "not_reviewable", f"verdict is {row.verdict}")
    if row.run_class == "exploratory":
        raise error(409, "exploratory", "exploratory runs cannot be approved")
    before = {"verdict": row.verdict, "verdict_by": row.verdict_by, "verdict_reason": row.verdict_reason}
    row.verdict, row.verdict_by, row.verdict_reason = "approved", request.actor, request.reason
    db.add(ValidationAudit(validation_id=row.id, profile_id=row.profile_id, action="approve",
                           actor=request.actor, reason=request.reason, before=before,
                           after={"verdict": "approved", "verdict_by": request.actor,
                                  "verdict_reason": request.reason}))
    db.commit()
    return build_report(row)


@extras.get("/ledger")
def ledger(symbol: str, db: Session = Depends(get_db)):
    rows = list_trials(db, symbol)
    latest = [{"strategy": r.strategy, "exchange": r.exchange, "timeframe": r.timeframe, "params": r.params,
               "context": r.context, "sharpe_net": r.sharpe_net, "validation_id": r.validation_id,
               "created_at": r.created_at} for r in reversed(rows[-50:])]
    return jsonable({"symbol": symbol.upper(), "N": count_trials(db, symbol),
                     "by_strategy": Counter(r.strategy for r in rows),
                     "by_timeframe": Counter(r.timeframe for r in rows), "latest": latest})


@extras.get("/costs/profile")
def costs(exchange: str, profile_id: str = BASELINE_ID, db: Session = Depends(get_db)):
    profile = _profile_or(db, profile_id, 422)
    try:
        cost = cost_for(exchange, profile)
    except ValueError as exc:
        raise error(422, "unknown_exchange", str(exc))
    return {"key": cost.key, "commission_bps": cost.commission_bps, "slippage_bps": cost.slippage_bps,
            "profile_id": profile.id, "assumption": True}


@extras.get("/risk/kill")
def kill_status():
    """Read-only proxy. Anything but a clean answer is 503: unreadable means abort."""
    try:
        response = httpx.get(f"{settings.DE_URL.rstrip('/')}/oms/kill",
                             headers={"X-API-Key": expected_service_api_key()}, timeout=KILL_TIMEOUT_S)
        if response.status_code != 200:
            raise error(503, "kill_unreadable", f"decision engine answered {response.status_code}")
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise error(503, "kill_unreadable", f"{type(exc).__name__}")
