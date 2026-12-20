"""Queue status read-only lookup helper (allocation remains in queue service)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.services.queue import get_queue_status_for_token


def lookup_queue_status(
    db: Session,
    *,
    hospital_id: UUID,
    token_number: str | None = None,
    appointment_id: UUID | None = None,
) -> dict[str, object] | None:
    return get_queue_status_for_token(
        db,
        hospital_id=hospital_id,
        token_number=token_number,
        appointment_id=appointment_id,
    )
