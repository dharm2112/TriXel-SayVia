from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Appointment, AppointmentSlot, Department, Doctor, Patient, QueueEntry

ESTIMATED_MINUTES_PER_PATIENT = 10
ACTIVE_QUEUE_STATUSES = ("waiting", "called", "serving")


def _format_token(sequence: int) -> str:
    return f"A-{100 + sequence}"


def allocate_queue_entry(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID | None,
    doctor_id: UUID,
    patient_id: UUID,
    queue_date: date,
) -> QueueEntry:
    """Atomically allocate the next sequential queue token for a hospital and date."""
    for _ in range(10):
        next_seq = (
            db.scalar(
                select(func.coalesce(func.max(QueueEntry.token_sequence), 0)).where(
                    QueueEntry.hospital_id == hospital_id,
                    QueueEntry.queue_date == queue_date,
                )
            )
            or 0
        ) + 1
        entry = QueueEntry(
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            doctor_id=doctor_id,
            patient_id=patient_id,
            queue_date=queue_date,
            token_sequence=next_seq,
            token_number=_format_token(next_seq),
            status="waiting",
        )
        try:
            with db.begin_nested():
                db.add(entry)
                db.flush()
            return entry
        except IntegrityError:
            continue
    raise HTTPException(
        status_code=409,
        detail={"code": "QUEUE_TOKEN_CONFLICT", "message": "Could not allocate a unique queue token."},
    )


def get_public_queue_snapshot(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
) -> dict[str, object]:
    target_date = queue_date or datetime.now(timezone.utc).date()
    serving = db.scalar(
        select(QueueEntry.token_number)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_date == target_date,
            QueueEntry.status.in_(("serving", "called")),
        )
        .order_by(QueueEntry.called_at.desc(), QueueEntry.token_sequence.desc())
        .limit(1)
    )
    waiting_count = (
        db.scalar(
            select(func.count())
            .select_from(QueueEntry)
            .where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.queue_date == target_date,
                QueueEntry.status == "waiting",
            )
        )
        or 0
    )
    return {
        "event": "queue.updated",
        "queue_date": target_date.isoformat(),
        "current_serving_token": serving,
        "waiting_count": int(waiting_count),
    }


def get_queue_status_for_token(
    db: Session,
    *,
    hospital_id: UUID,
    token_number: str | None = None,
    appointment_id: UUID | None = None,
    queue_date: date | None = None,
) -> dict[str, object] | None:
    stmt = (
        select(
            QueueEntry,
            Doctor.display_name,
            Doctor.specialty,
            Department.name,
            Appointment.starts_at,
        )
        .join(
            Doctor,
            (Doctor.hospital_id == QueueEntry.hospital_id)
            & (Doctor.doctor_id == QueueEntry.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .outerjoin(Appointment, Appointment.appointment_id == QueueEntry.appointment_id)
        .where(QueueEntry.hospital_id == hospital_id)
    )
    if appointment_id is not None:
        stmt = stmt.where(QueueEntry.appointment_id == appointment_id)
    elif token_number:
        normalized = token_number.strip().upper()
        stmt = stmt.where(QueueEntry.token_number == normalized)
        if queue_date is not None:
            stmt = stmt.where(QueueEntry.queue_date == queue_date)
    else:
        return None

    row = db.execute(stmt.order_by(QueueEntry.created_at.desc()).limit(1)).one_or_none()
    if row is None:
        return None
    entry, doctor_name, doctor_specialty, department_name, starts_at = row

    current_serving = db.scalar(
        select(QueueEntry.token_number)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_date == entry.queue_date,
            QueueEntry.status.in_(("serving", "called")),
        )
        .order_by(QueueEntry.called_at.desc(), QueueEntry.token_sequence.desc())
        .limit(1)
    )
    if entry.status == "waiting":
        ahead = (
            db.scalar(
                select(func.count())
                .select_from(QueueEntry)
                .where(
                    QueueEntry.hospital_id == hospital_id,
                    QueueEntry.queue_date == entry.queue_date,
                    QueueEntry.status == "waiting",
                    QueueEntry.token_sequence < entry.token_sequence,
                )
            )
            or 0
        )
    else:
        ahead = 0

    return {
        "queue_entry_id": entry.queue_entry_id,
        "appointment_id": entry.appointment_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
        "current_serving_token": current_serving,
        "patients_ahead": int(ahead),
        "estimated_wait_minutes": int(ahead) * ESTIMATED_MINUTES_PER_PATIENT,
        "doctor_name": doctor_name,
        "doctor_specialty": doctor_specialty,
        "department_name": department_name,
        "starts_at": starts_at.isoformat() if starts_at else None,
    }


def list_staff_queue(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
) -> list[dict[str, object]]:
    target_date = queue_date or datetime.now(timezone.utc).date()
    rows = db.execute(
        select(
            QueueEntry,
            Patient.full_name,
            Doctor.display_name,
            Department.name,
            Appointment.starts_at,
        )
        .join(
            Patient,
            (Patient.hospital_id == QueueEntry.hospital_id)
            & (Patient.patient_id == QueueEntry.patient_id),
        )
        .join(
            Doctor,
            (Doctor.hospital_id == QueueEntry.hospital_id)
            & (Doctor.doctor_id == QueueEntry.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .outerjoin(Appointment, Appointment.appointment_id == QueueEntry.appointment_id)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_date == target_date,
        )
        .order_by(QueueEntry.token_sequence.asc())
    ).all()
    return [
        {
            "queue_entry_id": entry.queue_entry_id,
            "appointment_id": entry.appointment_id,
            "patient_id": entry.patient_id,
            "patient_name": patient_name,
            "doctor_id": entry.doctor_id,
            "doctor_name": doctor_name,
            "department_name": department_name,
            "queue_date": entry.queue_date.isoformat(),
            "token_number": entry.token_number,
            "token_sequence": entry.token_sequence,
            "status": entry.status,
            "starts_at": starts_at.isoformat() if starts_at else None,
            "called_at": entry.called_at.isoformat() if entry.called_at else None,
        }
        for entry, patient_name, doctor_name, department_name, starts_at in rows
    ]


def call_next_patient(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
    doctor_id: UUID | None = None,
) -> QueueEntry | None:
    target_date = queue_date or datetime.now(timezone.utc).date()
    stmt = (
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_date == target_date,
            QueueEntry.status == "waiting",
        )
        .order_by(QueueEntry.token_sequence.asc())
        .limit(1)
    )
    if doctor_id is not None:
        stmt = stmt.where(QueueEntry.doctor_id == doctor_id)
    entry = db.scalar(stmt)
    if entry is None:
        return None
    entry.status = "called"
    entry.called_at = datetime.now(timezone.utc)
    db.flush()
    return entry


def update_queue_entry_status(
    db: Session,
    *,
    hospital_id: UUID,
    queue_entry_id: UUID,
    new_status: str,
) -> QueueEntry:
    if new_status not in {"waiting", "called", "serving", "completed", "cancelled", "no_show"}:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_QUEUE_STATUS", "message": "Invalid queue status."},
        )
    entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_entry_id == queue_entry_id,
        )
    )
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."},
        )
    now = datetime.now(timezone.utc)
    entry.status = new_status
    if new_status in {"called", "serving"} and entry.called_at is None:
        entry.called_at = now
    if new_status in {"completed", "cancelled", "no_show"}:
        entry.completed_at = now

    if entry.appointment_id is not None:
        appointment = db.scalar(
            select(Appointment).where(
                Appointment.hospital_id == hospital_id,
                Appointment.appointment_id == entry.appointment_id,
            )
        )
        if appointment is not None:
            if new_status in {"called", "serving"} and appointment.status == "scheduled":
                appointment.status = "confirmed"
            elif new_status == "completed":
                appointment.status = "completed"
            elif new_status == "no_show":
                appointment.status = "no_show"
            elif new_status == "cancelled" and appointment.status in {"scheduled", "confirmed"}:
                appointment.status = "cancelled"
                slot = db.scalar(
                    select(AppointmentSlot).where(
                        AppointmentSlot.hospital_id == hospital_id,
                        AppointmentSlot.slot_id == appointment.slot_id,
                    )
                )
                if slot is not None and slot.status == "booked":
                    slot.status = "available"

    db.flush()
    return entry
