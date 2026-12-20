"""Doctor directory and room location read-only helpers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Department, Doctor


def list_active_doctors(db: Session, settings: Settings) -> list[dict[str, str | None]]:
    rows = db.execute(
        select(Doctor, Department.name)
        .join(
            Department,
            (Department.department_id == Doctor.department_id)
            & (Department.hospital_id == Doctor.hospital_id),
        )
        .where(
            Doctor.hospital_id == settings.hospital_id,
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
        )
        .order_by(Doctor.display_name)
    ).all()
    return [
        {
            "doctor_id": str(doc.doctor_id),
            "display_name": doc.display_name,
            "specialty": doc.specialty,
            "department_name": dept_name,
            "room_number": doc.room_number,
            "floor_number": doc.floor_number,
        }
        for doc, dept_name in rows
    ]
