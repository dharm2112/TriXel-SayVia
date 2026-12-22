"""Durable background worker for SayVia transactional notification outbox."""

from __future__ import annotations

import asyncio
import logging
import os
import signal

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


async def run_worker_loop(*, poll_interval_seconds: float = 2.0, max_cycles: int | None = None) -> None:
    settings = get_settings()
    email_provider = build_email_provider(settings)
    worker_id = f"worker-{os.getpid()}"
    stop_event = asyncio.Event()

    def _handle_signal(*_args: object) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    cycles = 0
    while not stop_event.is_set():
        with SessionLocal() as db:
            expire_stale_reservations(db)
            reconcile_pending_payments(db, settings=settings)
            recover_abandoned_outbox_jobs(db)
            stats = await process_pending_outbox_batch(
                db,
                email_provider=email_provider,
                settings=settings,
                worker_id=worker_id,
            )
            if stats["claimed"] > 0:
                logger.info("Outbox batch processed: %s", stats)
        cycles += 1
        if max_cycles is not None and cycles >= max_cycles:
            break
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
        except TimeoutError:
            pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker_loop())
