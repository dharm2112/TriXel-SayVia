"""Appointment slot read-only lookup helper (mutations remain in voice_booking service)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.services.voice_booking import _fetch_doctors_with_slots


def get_available_doctor_slots(
    db: Session,
    *,
    hospital_id: UUID,
    department_id: UUID,
    tz_name: str = "Asia/Kolkata",
) -> list[dict[str, object]]:
    return _fetch_doctors_with_slots(
        db,
        hospital_id=hospital_id,
        department_id=department_id,
        tz_name=tz_name,
    )
