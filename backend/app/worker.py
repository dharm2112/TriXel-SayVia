"""Durable background worker for SayVia transactional outbox, reservation expiry, and payment reconciliation."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import os
import signal
import time

from app.config import get_settings
from app.db import SessionLocal
from app.services.billing_engine import reconcile_pending_payments
from app.services.inventory import expire_stale_reservations
from app.services.notifications import (
    build_email_provider,
    process_pending_outbox_batch,
    recover_abandoned_outbox_jobs,
)

logger = logging.getLogger(__name__)

_WORKER_HEALTH: dict[str, object] = {
    "worker_id": None,
    "status": "stopped",
    "started_at": None,
    "last_heartbeat_at": None,
    "cycles_completed": 0,
    "task_failures": {
        "expire_stale_reservations": 0,
        "reconcile_pending_payments": 0,
        "recover_abandoned_outbox_jobs": 0,
        "process_pending_outbox_batch": 0,
    },
    "last_error_category": None,
    "last_outbox_stats": None,
}


def get_worker_health_snapshot() -> dict[str, object]:
    """Return sanitized worker heartbeat and failure counters (no secrets or PHI)."""
    return {
        **_WORKER_HEALTH,
        "task_failures": dict(_WORKER_HEALTH["task_failures"]),  # type: ignore[arg-type]
    }


def _record_task_failure(task_name: str, exc: Exception) -> None:
    failures = _WORKER_HEALTH["task_failures"]
    if isinstance(failures, dict):
        failures[task_name] = int(failures.get(task_name, 0)) + 1
    _WORKER_HEALTH["last_error_category"] = f"{task_name}:{type(exc).__name__}"
    logger.warning("Worker task %s failed (%s); isolating and continuing.", task_name, type(exc).__name__)


async def run_worker_cycle(
    *,
    worker_id: str,
    email_provider=None,
    settings=None,
) -> dict[str, object]:
    """Execute one isolated worker cycle across all periodic maintenance tasks."""
    cfg = settings or get_settings()
    provider = email_provider or build_email_provider(cfg)
    t0 = time.perf_counter()
    stats: dict[str, object] = {"claimed": 0, "sent": 0, "retried": 0, "failed": 0}

    with SessionLocal() as db:
        for task_name, fn in (
            ("expire_stale_reservations", lambda: expire_stale_reservations(db)),
            ("reconcile_pending_payments", lambda: reconcile_pending_payments(db, settings=cfg)),
            ("recover_abandoned_outbox_jobs", lambda: recover_abandoned_outbox_jobs(db)),
        ):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                _record_task_failure(task_name, exc)

        try:
            stats = await process_pending_outbox_batch(
                db,
                email_provider=provider,
                settings=cfg,
                worker_id=worker_id,
            )
            _WORKER_HEALTH["last_outbox_stats"] = stats
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            _record_task_failure("process_pending_outbox_batch", exc)

    now_iso = datetime.now(timezone.utc).isoformat()
    _WORKER_HEALTH["worker_id"] = worker_id
    _WORKER_HEALTH["status"] = "running"
    if _WORKER_HEALTH["started_at"] is None:
        _WORKER_HEALTH["started_at"] = now_iso
    _WORKER_HEALTH["last_heartbeat_at"] = now_iso
    _WORKER_HEALTH["cycles_completed"] = int(_WORKER_HEALTH["cycles_completed"] or 0) + 1
    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if int(stats.get("claimed") or 0) > 0:
        logger.info("worker_id=%s outbox_stats=%s duration_ms=%.2f", worker_id, stats, duration_ms)
    return stats


async def run_worker_loop(*, poll_interval_seconds: float = 2.0, max_cycles: int | None = None) -> None:
    settings = get_settings()
    email_provider = build_email_provider(settings)
    worker_id = f"worker-{os.getpid()}"
    stop_event = asyncio.Event()
    _WORKER_HEALTH["worker_id"] = worker_id
    _WORKER_HEALTH["status"] = "starting"
    _WORKER_HEALTH["started_at"] = datetime.now(timezone.utc).isoformat()

    def _handle_signal(*_args: object) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    cycles = 0
    try:
        while not stop_event.is_set():
            await run_worker_cycle(
                worker_id=worker_id,
                email_provider=email_provider,
                settings=settings,
            )
            cycles += 1
            if max_cycles is not None and cycles >= max_cycles:
                break
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
            except TimeoutError:
                pass
    finally:
        _WORKER_HEALTH["status"] = "stopped"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_worker_loop())
