"""Hospital info, departments, and indoor navigation read-only helpers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Department, Hospital
from app.schemas import AssistantLanguage
from app.services.voice_assistant import respond_to_turn


def get_hospital_summary(db: Session, settings: Settings) -> dict[str, str] | None:
    hospital = db.scalar(
        select(Hospital).where(
            Hospital.hospital_id == settings.hospital_id,
            Hospital.is_active.is_(True),
        )
    )
    if hospital is None:
        return None
    return {
        "name": hospital.name,
        "address": hospital.address,
        "phone": hospital.phone,
        "opening_hours": hospital.opening_hours,
        "timezone": hospital.timezone,
    }


def list_active_departments(db: Session, settings: Settings) -> list[dict[str, str]]:
    rows = db.scalars(
        select(Department)
        .where(
            Department.hospital_id == settings.hospital_id,
            Department.is_active.is_(True),
        )
        .order_by(Department.name)
    ).all()
    return [{"name": d.name, "description": d.description} for d in rows]


def lookup_verified_directory_answer(
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
) -> tuple[str, str | None]:
    reply = respond_to_turn(text, language, db, settings)
    return reply.text, reply.source
