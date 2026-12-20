"""Authoritative doctor-specific live queue engine, state transitions, check-in policy, and wait estimation."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import statistics
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    Patient,
    QueueControlState,
    QueueEntry,
)

ESTIMATED_MINUTES_PER_PATIENT = 10
ACTIVE_QUEUE_STATUSES = ("checked_in", "waiting", "called", "serving")
ELIGIBLE_WAITING_STATUSES = ("checked_in", "waiting")
TERMINAL_QUEUE_STATUSES = ("completed", "cancelled", "no_show", "rescheduled")

LEGAL_QUEUE_TRANSITIONS: dict[str, set[str]] = {
    "scheduled": {"checked_in", "waiting", "completed", "no_show", "cancelled", "rescheduled"},
    "checked_in": {"waiting", "called", "cancelled", "no_show", "skipped", "rescheduled"},
    "waiting": {"called", "serving", "cancelled", "no_show", "skipped", "rescheduled"},
    "called": {"serving", "completed", "waiting", "no_show", "skipped", "cancelled"},
    "serving": {"completed", "cancelled"},
    "skipped": {"waiting", "cancelled", "no_show", "rescheduled"},
    "no_show": {"waiting"},
    "completed": set(),
    "cancelled": set(),
    "rescheduled": set(),
}


def _format_token(sequence: int) -> str:
    return f"A-{100 + sequence}"


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _entry_sort_key(entry: QueueEntry) -> int:
    return entry.queue_order if entry.queue_order is not None else entry.token_sequence


def get_hospital_timezone(db: Session, hospital_id: UUID) -> ZoneInfo | timezone:
    tz_name = db.scalar(select(Hospital.timezone).where(Hospital.hospital_id == hospital_id))
    if not tz_name:
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def get_hospital_local_date(
    db: Session,
    hospital_id: UUID,
    now: datetime | None = None,
) -> date:
    tz = get_hospital_timezone(db, hospital_id)
    current_utc = _as_utc(now) if now is not None else datetime.now(timezone.utc)
    return current_utc.astimezone(tz).date()


def get_queue_control(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    queue_date: date,
) -> QueueControlState | None:
    return db.scalar(
        select(QueueControlState).where(
            QueueControlState.hospital_id == hospital_id,
            QueueControlState.doctor_id == doctor_id,
            QueueControlState.queue_date == queue_date,
        )
    )


def get_or_create_queue_control(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    queue_date: date,
    lock: bool = False,
) -> QueueControlState:
    stmt = select(QueueControlState).where(
        QueueControlState.hospital_id == hospital_id,
        QueueControlState.doctor_id == doctor_id,
        QueueControlState.queue_date == queue_date,
    )
    if lock:
        stmt = stmt.with_for_update()
    ctrl = db.scalar(stmt)
    if ctrl is not None:
        return ctrl

    ctrl = QueueControlState(
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        queue_date=queue_date,
        is_paused=False,
        delay_minutes=0,
        default_consult_minutes=ESTIMATED_MINUTES_PER_PATIENT,
    )
    try:
        with db.begin_nested():
            db.add(ctrl)
            db.flush()
    except IntegrityError:
        pass
    stmt_after = select(QueueControlState).where(
        QueueControlState.hospital_id == hospital_id,
        QueueControlState.doctor_id == doctor_id,
        QueueControlState.queue_date == queue_date,
    )
    if lock:
        stmt_after = stmt_after.with_for_update()
    resolved = db.scalar(stmt_after)
    if resolved is None:
        raise HTTPException(
            status_code=500,
            detail={"code": "QUEUE_CONTROL_ERROR", "message": "Could not acquire doctor queue control."},
        )
    return resolved


def allocate_queue_entry(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID | None,
    doctor_id: UUID,
    patient_id: UUID,
    queue_date: date,
    initial_status: str = "scheduled",
) -> QueueEntry:
    """Atomically allocate the next sequential queue token for a hospital and date.

    Defaults to `scheduled` so newly booked appointments do not enter the active waiting
    queue until authorized check-in.
    """
    if initial_status not in LEGAL_QUEUE_TRANSITIONS:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_QUEUE_STATUS", "message": "Invalid initial queue status."},
        )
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
            queue_order=next_seq,
            token_number=_format_token(next_seq),
            status=initial_status,
            checked_in_at=datetime.now(timezone.utc) if initial_status in {"checked_in", "waiting"} else None,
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


def count_patients_ahead_for_entry(db: Session, entry: QueueEntry) -> int:
    """Count eligible waiting patients ahead of `entry` in the SAME doctor's queue for that date."""
    if entry.status not in ELIGIBLE_WAITING_STATUSES:
        return 0
    order_val = _entry_sort_key(entry)
    effective_order = func.coalesce(QueueEntry.queue_order, QueueEntry.token_sequence)
    ahead = (
        db.scalar(
            select(func.count())
            .select_from(QueueEntry)
            .where(
                QueueEntry.hospital_id == entry.hospital_id,
                QueueEntry.doctor_id == entry.doctor_id,
                QueueEntry.queue_date == entry.queue_date,
                QueueEntry.status.in_(ELIGIBLE_WAITING_STATUSES),
                or_(
                    effective_order < order_val,
                    (effective_order == order_val) & (QueueEntry.token_sequence < entry.token_sequence),
                ),
            )
        )
        or 0
    )
    return int(ahead)


def _doctor_median_consult_minutes(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    fallback_minutes: int = ESTIMATED_MINUTES_PER_PATIENT,
) -> float:
    completed_rows = db.execute(
        select(QueueEntry.serving_started_at, QueueEntry.completed_at)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.doctor_id == doctor_id,
            QueueEntry.status == "completed",
            QueueEntry.serving_started_at.is_not(None),
            QueueEntry.completed_at.is_not(None),
        )
        .order_by(QueueEntry.completed_at.desc())
        .limit(30)
    ).all()
    durations = [
        (_as_utc(end) - _as_utc(start)).total_seconds() / 60.0
        for start, end in completed_rows
        if start is not None and end is not None and end > start
    ]
    valid = [d for d in durations if 1.0 <= d <= 120.0]
    if len(valid) >= 3:
        return float(statistics.median(valid))
    return float(fallback_minutes)


def estimate_wait_for_entry(
    db: Session,
    *,
    entry: QueueEntry,
    ahead: int,
    control: QueueControlState | None,
) -> tuple[int, str, bool, int]:
    """Return (estimated_wait_minutes, estimated_wait_range, is_paused, delay_minutes)."""
    is_paused = bool(control.is_paused) if control is not None else False
    delay_minutes = int(control.delay_minutes) if control is not None else 0
    default_mins = int(control.default_consult_minutes) if control is not None else ESTIMATED_MINUTES_PER_PATIENT

    if entry.status == "scheduled":
        return 0, "Check in to see live wait", is_paused, delay_minutes

    if entry.status in {"called", "serving"}:
        return 0, "Your turn now", False, delay_minutes

    if is_paused:
        return 0, "Paused", True, delay_minutes

    if entry.status not in ELIGIBLE_WAITING_STATUSES:
        return 0, "0 min", False, delay_minutes

    per_patient = _doctor_median_consult_minutes(
        db,
        hospital_id=entry.hospital_id,
        doctor_id=entry.doctor_id,
        fallback_minutes=default_mins,
    )

    remaining_active = 0.0
    active_serving = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == entry.hospital_id,
            QueueEntry.doctor_id == entry.doctor_id,
            QueueEntry.queue_date == entry.queue_date,
            QueueEntry.status == "serving",
            QueueEntry.serving_started_at.is_not(None),
        )
        .order_by(QueueEntry.serving_started_at.desc())
        .limit(1)
    )
    if active_serving is not None and active_serving.serving_started_at is not None:
        elapsed = max(0.0, (datetime.now(timezone.utc) - _as_utc(active_serving.serving_started_at)).total_seconds() / 60.0)
        remaining_active = max(0.0, per_patient - elapsed)

    est = max(0, round((ahead * per_patient) + remaining_active + delay_minutes))
    low = max(0, est - 5) if est >= 5 else 0
    high = est + 5 if est > 0 else 5
    return est, f"{low}–{high} min", False, delay_minutes


def evaluate_checkin_eligibility(
    db: Session,
    *,
    entry: QueueEntry,
    appointment: Appointment | None = None,
    window_minutes: int = 120,
    late_grace_minutes: int = 30,
    now: datetime | None = None,
    allow_override: bool = False,
) -> dict[str, object]:
    """Server-side check-in window and policy evaluation in hospital-local timezone."""
    if entry.status in {"waiting", "called", "serving"}:
        return {"allowed": True, "code": None, "message": None, "opens_at": None, "closes_at": None}

    if entry.status in TERMINAL_QUEUE_STATUSES:
        return {
            "allowed": False,
            "code": "INVALID_QUEUE_TRANSITION",
            "message": "Cannot check in a cancelled, completed, or closed appointment.",
            "opens_at": None,
            "closes_at": None,
        }

    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == entry.hospital_id))
    if hospital is None or not hospital.is_active:
        return {
            "allowed": False,
            "code": "HOSPITAL_INACTIVE",
            "message": "Hospital is currently closed for check-in.",
            "opens_at": None,
            "closes_at": None,
        }

    doctor = db.scalar(
        select(Doctor).where(
            Doctor.hospital_id == entry.hospital_id,
            Doctor.doctor_id == entry.doctor_id,
        )
    )
    if doctor is None or not doctor.is_active:
        return {
            "allowed": False,
            "code": "DOCTOR_UNAVAILABLE",
            "message": "The assigned doctor is currently unavailable. Please contact reception.",
            "opens_at": None,
            "closes_at": None,
        }

    if appointment is None and entry.appointment_id is not None:
        appointment = db.scalar(
            select(Appointment).where(
                Appointment.hospital_id == entry.hospital_id,
                Appointment.appointment_id == entry.appointment_id,
            )
        )

    if appointment is None:
        return {"allowed": True, "code": None, "message": None, "opens_at": None, "closes_at": None}

    if appointment.status in {"cancelled", "completed", "no_show"}:
        return {
            "allowed": False,
            "code": "APPOINTMENT_CLOSED",
            "message": "This appointment is no longer active for check-in.",
            "opens_at": None,
            "closes_at": None,
        }

    try:
        tz: ZoneInfo | timezone = ZoneInfo(hospital.timezone)
    except ZoneInfoNotFoundError:
        tz = timezone.utc

    now_utc = _as_utc(now) if now is not None else datetime.now(timezone.utc)
    starts_utc = _as_utc(appointment.starts_at)
    ends_utc = _as_utc(appointment.ends_at)
    opens_utc = starts_utc - timedelta(minutes=window_minutes)
    closes_utc = ends_utc + timedelta(minutes=late_grace_minutes)

    now_local_date = now_utc.astimezone(tz).date()
    appt_local_date = starts_utc.astimezone(tz).date()

    if allow_override:
        return {
            "allowed": True,
            "code": None,
            "message": None,
            "opens_at": opens_utc.isoformat(),
            "closes_at": closes_utc.isoformat(),
        }

    if appt_local_date > now_local_date:
        return {
            "allowed": False,
            "code": "CHECKIN_FUTURE_DATE",
            "message": f"Check-in opens on {appt_local_date.isoformat()}, {window_minutes} minutes before your appointment.",
            "opens_at": opens_utc.isoformat(),
            "closes_at": closes_utc.isoformat(),
        }

    if now_utc < opens_utc:
        return {
            "allowed": False,
            "code": "CHECKIN_TOO_EARLY",
            "message": f"Check-in is not open yet. It opens {window_minutes} minutes before your appointment.",
            "opens_at": opens_utc.isoformat(),
            "closes_at": closes_utc.isoformat(),
        }

    if now_utc > closes_utc:
        return {
            "allowed": False,
            "code": "CHECKIN_TOO_LATE",
            "message": "The check-in window for this appointment has passed. Please speak with reception.",
            "opens_at": opens_utc.isoformat(),
            "closes_at": closes_utc.isoformat(),
        }

    return {
        "allowed": True,
        "code": None,
        "message": None,
        "opens_at": opens_utc.isoformat(),
        "closes_at": closes_utc.isoformat(),
    }


def get_public_queue_snapshot(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
    doctor_id: UUID | None = None,
) -> dict[str, object]:
    target_date = queue_date or get_hospital_local_date(db, hospital_id)
    serving_stmt = select(QueueEntry.token_number).where(
        QueueEntry.hospital_id == hospital_id,
        QueueEntry.queue_date == target_date,
        QueueEntry.status.in_(("serving", "called")),
    )
    waiting_stmt = select(func.count()).select_from(QueueEntry).where(
        QueueEntry.hospital_id == hospital_id,
        QueueEntry.queue_date == target_date,
        QueueEntry.status.in_(ELIGIBLE_WAITING_STATUSES),
    )
    if doctor_id is not None:
        serving_stmt = serving_stmt.where(QueueEntry.doctor_id == doctor_id)
        waiting_stmt = waiting_stmt.where(QueueEntry.doctor_id == doctor_id)

    serving = db.scalar(
        serving_stmt.order_by(QueueEntry.called_at.desc(), QueueEntry.token_sequence.desc()).limit(1)
    )
    waiting_count = db.scalar(waiting_stmt) or 0
    ctrl = (
        get_queue_control(db, hospital_id=hospital_id, doctor_id=doctor_id, queue_date=target_date)
        if doctor_id is not None
        else None
    )
    return {
        "event": "queue.updated",
        "hospital_id": str(hospital_id),
        "doctor_id": str(doctor_id) if doctor_id is not None else None,
        "queue_date": target_date.isoformat(),
        "current_serving_token": serving,
        "waiting_count": int(waiting_count),
        "is_paused": bool(ctrl.is_paused) if ctrl else False,
        "delay_minutes": int(ctrl.delay_minutes) if ctrl else 0,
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
    by_public_token = False
    if appointment_id is not None:
        stmt = stmt.where(QueueEntry.appointment_id == appointment_id)
    elif token_number:
        by_public_token = True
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
            QueueEntry.doctor_id == entry.doctor_id,
            QueueEntry.queue_date == entry.queue_date,
            QueueEntry.status.in_(("serving", "called")),
        )
        .order_by(QueueEntry.called_at.desc(), QueueEntry.token_sequence.desc())
        .limit(1)
    )
    ahead = count_patients_ahead_for_entry(db, entry)
    control = get_queue_control(
        db,
        hospital_id=hospital_id,
        doctor_id=entry.doctor_id,
        queue_date=entry.queue_date,
    )
    est_mins, est_range, is_paused, delay_mins = estimate_wait_for_entry(
        db,
        entry=entry,
        ahead=ahead,
        control=control,
    )

    payload: dict[str, object] = {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
        "current_serving_token": current_serving,
        "patients_ahead": ahead,
        "estimated_wait_minutes": est_mins,
        "estimated_wait_range": est_range,
        "queue_paused": is_paused,
        "pause_reason": control.pause_reason if (control and is_paused) else None,
        "delay_minutes": delay_mins,
        "doctor_name": doctor_name,
        "doctor_specialty": doctor_specialty,
        "department_name": department_name,
    }
    if not by_public_token:
        payload["appointment_id"] = entry.appointment_id
        payload["starts_at"] = starts_at.isoformat() if starts_at else None
    else:
        payload["appointment_id"] = None
        payload["starts_at"] = None
    return payload


def list_staff_queue(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
    doctor_id: UUID | None = None,
    department_id: UUID | None = None,
) -> list[dict[str, object]]:
    target_date = queue_date or get_hospital_local_date(db, hospital_id)
    effective_order = func.coalesce(QueueEntry.queue_order, QueueEntry.token_sequence)
    stmt = (
        select(
            QueueEntry,
            Patient.full_name,
            Doctor.display_name,
            Doctor.specialty,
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
    )
    if doctor_id is not None:
        stmt = stmt.where(QueueEntry.doctor_id == doctor_id)
    if department_id is not None:
        stmt = stmt.where(Doctor.department_id == department_id)

    rows = db.execute(stmt.order_by(effective_order.asc(), QueueEntry.token_sequence.asc())).all()
    return [
        {
            "queue_entry_id": entry.queue_entry_id,
            "appointment_id": entry.appointment_id,
            "patient_id": entry.patient_id,
            "patient_name": patient_name,
            "doctor_id": entry.doctor_id,
            "doctor_name": doctor_name,
            "doctor_specialty": doctor_specialty,
            "department_name": department_name,
            "queue_date": entry.queue_date.isoformat(),
            "token_number": entry.token_number,
            "token_sequence": entry.token_sequence,
            "status": entry.status,
            "starts_at": starts_at.isoformat() if starts_at else None,
            "checked_in_at": entry.checked_in_at.isoformat() if entry.checked_in_at else None,
            "called_at": entry.called_at.isoformat() if entry.called_at else None,
            "serving_started_at": entry.serving_started_at.isoformat() if entry.serving_started_at else None,
        }
        for entry, patient_name, doctor_name, doctor_specialty, department_name, starts_at in rows
    ]


def _recalculate_near_turn_notifications(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    queue_date: date,
) -> None:
    try:
        from app.services.notifications import evaluate_near_turn_notifications_for_queue

        evaluate_near_turn_notifications_for_queue(
            db,
            hospital_id=hospital_id,
            doctor_id=doctor_id,
            queue_date=queue_date,
        )
    except ImportError:
        pass


def check_in_queue_entry(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    now: datetime | None = None,
    window_minutes: int = 120,
    late_grace_minutes: int = 30,
    allow_override: bool = False,
) -> QueueEntry:
    """Idempotently check in a patient's appointment into their doctor's active queue."""
    entry = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment_id,
        )
        .with_for_update()
    )
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."},
        )
    if entry.status in {"waiting", "called", "serving"}:
        return entry

    eligibility = evaluate_checkin_eligibility(
        db,
        entry=entry,
        window_minutes=window_minutes,
        late_grace_minutes=late_grace_minutes,
        now=now,
        allow_override=allow_override,
    )
    if not eligibility["allowed"]:
        raise HTTPException(
            status_code=409,
            detail={"code": str(eligibility["code"] or "CHECKIN_UNAVAILABLE"), "message": str(eligibility["message"])},
        )

    current_time = _as_utc(now) if now is not None else datetime.now(timezone.utc)
    entry.status = "waiting"
    if entry.checked_in_at is None:
        entry.checked_in_at = current_time
    db.flush()
    _recalculate_near_turn_notifications(
        db,
        hospital_id=hospital_id,
        doctor_id=entry.doctor_id,
        queue_date=entry.queue_date,
    )
    return entry


def call_next_patient(
    db: Session,
    *,
    hospital_id: UUID,
    queue_date: date | None = None,
    doctor_id: UUID | None = None,
) -> QueueEntry | None:
    target_date = queue_date or get_hospital_local_date(db, hospital_id)
    effective_order = func.coalesce(QueueEntry.queue_order, QueueEntry.token_sequence)

    resolved_doctor_id = doctor_id
    if resolved_doctor_id is None:
        resolved_doctor_id = db.scalar(
            select(QueueEntry.doctor_id)
            .where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.queue_date == target_date,
                QueueEntry.status.in_(ELIGIBLE_WAITING_STATUSES),
            )
            .order_by(effective_order.asc(), QueueEntry.token_sequence.asc())
            .limit(1)
        )
        if resolved_doctor_id is None:
            return None

    # Serialize concurrent Call Next requests per (hospital_id, doctor_id, queue_date)
    ctrl = get_or_create_queue_control(
        db,
        hospital_id=hospital_id,
        doctor_id=resolved_doctor_id,
        queue_date=target_date,
        lock=True,
    )
    if ctrl.is_paused:
        raise HTTPException(
            status_code=409,
            detail={"code": "QUEUE_PAUSED", "message": "This doctor's queue is currently paused."},
        )

    active_other = db.scalar(
        select(QueueEntry.queue_entry_id)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.doctor_id == resolved_doctor_id,
            QueueEntry.queue_date == target_date,
            QueueEntry.status.in_(("called", "serving")),
        )
        .limit(1)
    )
    if active_other is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ACTIVE_CONSULTATION_IN_PROGRESS",
                "message": "A patient is already called or in consultation for this doctor.",
            },
        )

    entry = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.doctor_id == resolved_doctor_id,
            QueueEntry.queue_date == target_date,
            QueueEntry.status.in_(ELIGIBLE_WAITING_STATUSES),
        )
        .order_by(effective_order.asc(), QueueEntry.token_sequence.asc())
        .limit(1)
        .with_for_update()
    )
    if entry is None:
        return None

    entry.status = "called"
    entry.called_at = datetime.now(timezone.utc)
    db.flush()
    _recalculate_near_turn_notifications(
        db,
        hospital_id=hospital_id,
        doctor_id=entry.doctor_id,
        queue_date=entry.queue_date,
    )
    return entry


def update_queue_entry_status(
    db: Session,
    *,
    hospital_id: UUID,
    queue_entry_id: UUID,
    new_status: str,
    window_minutes: int = 120,
    late_grace_minutes: int = 30,
    allow_override: bool = False,
    allow_with_active_encounter: bool = False,
) -> QueueEntry:
    if new_status not in LEGAL_QUEUE_TRANSITIONS:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_QUEUE_STATUS", "message": "Invalid queue status."},
        )
    entry = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_entry_id == queue_entry_id,
        )
        .with_for_update()
    )
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."},
        )
    if entry.status != new_status and new_status not in LEGAL_QUEUE_TRANSITIONS.get(entry.status, set()):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_QUEUE_TRANSITION",
                "message": f"Cannot transition queue entry from '{entry.status}' to '{new_status}'.",
            },
        )

    # Prevent bypassing check-in window via generic status update
    if entry.status == "scheduled" and new_status in {"checked_in", "waiting"}:
        eligibility = evaluate_checkin_eligibility(
            db,
            entry=entry,
            window_minutes=window_minutes,
            late_grace_minutes=late_grace_minutes,
            allow_override=allow_override,
        )
        if not eligibility["allowed"]:
            raise HTTPException(
                status_code=409,
                detail={"code": str(eligibility["code"] or "CHECKIN_UNAVAILABLE"), "message": str(eligibility["message"])},
            )

    # Enforce single active called/serving patient per doctor queue
    if new_status in {"called", "serving"} and entry.status not in {"called", "serving"}:
        get_or_create_queue_control(
            db,
            hospital_id=hospital_id,
            doctor_id=entry.doctor_id,
            queue_date=entry.queue_date,
            lock=True,
        )
        other_active = db.scalar(
            select(QueueEntry.queue_entry_id)
            .where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.doctor_id == entry.doctor_id,
                QueueEntry.queue_date == entry.queue_date,
                QueueEntry.queue_entry_id != entry.queue_entry_id,
                QueueEntry.status.in_(("called", "serving")),
            )
            .limit(1)
        )
        if other_active is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ACTIVE_CONSULTATION_IN_PROGRESS",
                    "message": "Another patient is already called or in consultation for this doctor.",
                },
            )

    # Prevent generic queue controls from bypassing clinical completion when an active encounter exists
    if new_status == "completed" and not allow_with_active_encounter and entry.appointment_id is not None:
        from app.models import Encounter

        active_enc = db.scalar(
            select(Encounter.encounter_id)
            .where(
                Encounter.hospital_id == hospital_id,
                Encounter.appointment_id == entry.appointment_id,
                Encounter.status.in_(("in_progress", "draft", "awaiting_review")),
            )
            .limit(1)
        )
        if active_enc is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ENCOUNTER_NOT_FINALIZED",
                    "message": "Complete and finalize the active clinical encounter before closing this queue entry.",
                },
            )

    now = datetime.now(timezone.utc)
    entry.status = new_status
    if new_status in {"checked_in", "waiting"} and entry.checked_in_at is None:
        entry.checked_in_at = now
    if new_status in {"called", "serving"} and entry.called_at is None:
        entry.called_at = now
    if new_status == "serving" and entry.serving_started_at is None:
        entry.serving_started_at = now
    if new_status in TERMINAL_QUEUE_STATUSES:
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
            elif new_status in {"cancelled", "rescheduled"} and appointment.status in {"scheduled", "confirmed"}:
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
    _recalculate_near_turn_notifications(
        db,
        hospital_id=hospital_id,
        doctor_id=entry.doctor_id,
        queue_date=entry.queue_date,
    )
    return entry
