from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_db

router = APIRouter(tags=["health"])


@router.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Database is unavailable."},
        ) from exc

    return {"status": "ready", "database": "connected"}


@router.get("/health/worker")
def worker_and_provider_health() -> dict[str, object]:
    """Non-blocking operational visibility for worker heartbeat and AI circuit-breaker metrics."""
    from app.ai.providers import _GLOBAL_CIRCUIT_BREAKER
    from app.worker import get_worker_health_snapshot

    cb_metrics = {
        name: {
            "calls": m.calls,
            "successes": m.successes,
            "failures": m.failures,
            "timeouts": m.timeouts,
            "rate_limits": m.rate_limits,
            "circuit_open": _GLOBAL_CIRCUIT_BREAKER.is_open(name),
        }
        for name, m in _GLOBAL_CIRCUIT_BREAKER.metrics.items()
    }
    return {
        "status": "ok",
        "worker": get_worker_health_snapshot(),
        "ai_providers": cb_metrics,
    }
