"""Unified atomic appointment booking and slot eligibility service shared across staff and voice."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import logging
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentSlot,
    BookingIdempotencyKey,
    Department,
    Doctor,
    Hospital,
    Patient,
    QueueEntry,
)
from app.schemas import AppointmentStatus
from app.services.audit import record_audit_event
from app.services.queue import allocate_queue_entry, get_public_queue_snapshot
from app.services.ws_queue import queue_ws_manager

logger = logging.getLogger(__name__)
MAX_IDEMPOTENCY_KEY_LENGTH = 128


class BookingError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BookingNotFoundError(BookingError):
    pass


class BookingConflictError(BookingError):
    pass


class BookingValidationError(BookingError):
    pass


@dataclass(frozen=True)
class ProvisionalPatientInput:
    full_name: str
    full_name_key: str
    reported_age_years: int
    age_observed_at: date
    mobile_number: str


@dataclass(frozen=True)
class BookingResult:
    appointment: Appointment
    queue_entry: QueueEntry | None
    token_number: str
    queue_date: object
    patient_id: UUID
    tracking_reference: str | None = None
    tracking_secret: str | None = None
    is_replay: bool = False


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _compute_staff_request_hash(
    *,
    hospital_id: UUID,
    patient_id: UUID,
    department_id: UUID,
    doctor_id: UUID,
    slot_id: UUID,
) -> str:
    canonical = f"staff|{hospital_id}|{patient_id}|{department_id}|{doctor_id}|{slot_id}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_voice_confirmation_hash(
    *,
    hospital_id: UUID,
    voice_session_id: UUID | None,
    full_name_key: str,
    reported_age_years: int,
    mobile_number: str,
    department_id: UUID,
    doctor_id: UUID,
    slot_id: UUID,
) -> str:
    canonical = (
        f"voice|{hospital_id}|{voice_session_id or 'anon'}|"
        f"{full_name_key}|{reported_age_years}|{mobile_number}|"
        f"{department_id}|{doctor_id}|{slot_id}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_active_slot_conflict(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == "uq_appointments_active_slot":
        return True
    return (
        "uq_appointments_active_slot" in str(exc.orig)
        or "UNIQUE constraint failed: appointments.slot_id" in str(exc.orig)
    )


def _is_idempotency_conflict(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == "uq_booking_idempotency_key":
        return True
    return "uq_booking_idempotency_key" in str(exc.orig) or "booking_idempotency_keys" in str(exc.orig)


def _load_replay_result(
    db: Session,
    *,
    hospital_id: UUID,
    existing_key: BookingIdempotencyKey,
    tz: ZoneInfo | timezone,
) -> BookingResult:
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == existing_key.appointment_id,
        )
    )
    if appointment is None:
        raise BookingConflictError(
            "IDEMPOTENCY_KEY_CONFLICT",
            "Previous booking for this idempotency key could not be loaded.",
        )
    queue_entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment.appointment_id,
        )
    )
    from app.models import AppointmentTrackingCredential

    cred = db.scalar(
        select(AppointmentTrackingCredential).where(
            AppointmentTrackingCredential.hospital_id == hospital_id,
            AppointmentTrackingCredential.appointment_id == appointment.appointment_id,
        )
    )
    q_date = (
        queue_entry.queue_date
        if queue_entry is not None
        else _as_utc(appointment.starts_at).astimezone(tz).date()
    )
    return BookingResult(
        appointment=appointment,
        queue_entry=queue_entry,
        token_number=existing_key.token_number,
        queue_date=q_date,
        patient_id=appointment.patient_id,
        tracking_reference=cred.tracking_reference if cred else None,
        tracking_secret=None,
        is_replay=True,
    )


def get_eligible_available_slots(
    db: Session,
    *,
    hospital_id: UUID,
    department_id: UUID | None = None,
    doctor_id: UUID | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    patient_id: UUID | None = None,
    limit: int = 100,
) -> list[tuple[AppointmentSlot, Doctor, str]]:
    """Single shared slot eligibility query for staff and voice offers and conflict refreshes.

    Filters active hospital/doctor/department, future start times, available status,
    and excludes overlapping active doctor (and optional patient) appointments BEFORE limiting.
    """
    now_utc = datetime.now(timezone.utc)
    active_statuses = (AppointmentStatus.SCHEDULED.value, AppointmentStatus.CONFIRMED.value)

    doctor_overlap_exists = exists(
        select(Appointment.appointment_id).where(
            Appointment.hospital_id == hospital_id,
            Appointment.doctor_id == AppointmentSlot.doctor_id,
            Appointment.status.in_(active_statuses),
            Appointment.starts_at < AppointmentSlot.ends_at,
            Appointment.ends_at > AppointmentSlot.starts_at,
        )
    )

    statement = (
        select(AppointmentSlot, Doctor, Department.name)
        .join(
            Hospital,
            Hospital.hospital_id == AppointmentSlot.hospital_id,
        )
        .join(
            Doctor,
            (Doctor.hospital_id == AppointmentSlot.hospital_id)
            & (Doctor.doctor_id == AppointmentSlot.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .where(
            Hospital.is_active.is_(True),
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.status == "available",
            AppointmentSlot.starts_at > now_utc,
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
            ~doctor_overlap_exists,
        )
    )

    if department_id is not None:
        statement = statement.where(Doctor.department_id == department_id)
    if doctor_id is not None:
        statement = statement.where(Doctor.doctor_id == doctor_id)
    if start_utc is not None:
        statement = statement.where(AppointmentSlot.starts_at >= start_utc)
    if end_utc is not None:
        statement = statement.where(AppointmentSlot.starts_at < end_utc)
    if patient_id is not None:
        patient_overlap_exists = exists(
            select(Appointment.appointment_id).where(
                Appointment.hospital_id == hospital_id,
                Appointment.patient_id == patient_id,
                Appointment.status.in_(active_statuses),
                Appointment.starts_at < AppointmentSlot.ends_at,
                Appointment.ends_at > AppointmentSlot.starts_at,
            )
        )
        statement = statement.where(~patient_overlap_exists)

    return list(db.execute(statement.order_by(AppointmentSlot.starts_at.asc()).limit(limit)).all())


async def book_appointment_atomic(
    db: Session,
    *,
    hospital_id: UUID,
    department_id: UUID,
    doctor_id: UUID,
    slot_id: UUID,
    scope: Literal["staff", "voice"],
    patient_id: UUID | None = None,
    provisional_patient: ProvisionalPatientInput | None = None,
    actor_user_id: UUID | None = None,
    initial_status: str = AppointmentStatus.SCHEDULED.value,
    idempotency_key: str | None = None,
    voice_session_id: UUID | None = None,
    voice_fingerprint: str | None = None,
    audit_action: str = "appointment.booked",
) -> BookingResult:
    """Atomically resolve idempotency, validate eligibility, claim slot, create patient/appointment/queue, and commit."""
    cleaned_key: str | None = None
    if idempotency_key is not None:
        stripped = idempotency_key.strip()
        if len(stripped) > MAX_IDEMPOTENCY_KEY_LENGTH:
            raise BookingValidationError(
                "INVALID_IDEMPOTENCY_KEY",
                f"Idempotency-Key must be {MAX_IDEMPOTENCY_KEY_LENGTH} characters or fewer.",
            )
        if not stripped:
            raise BookingValidationError(
                "INVALID_IDEMPOTENCY_KEY",
                "Idempotency-Key cannot be blank.",
            )
        cleaned_key = stripped

    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
    if hospital is None:
        raise BookingNotFoundError("HOSPITAL_NOT_FOUND", "Hospital record was not found.")
    if not hospital.is_active:
        raise BookingConflictError("HOSPITAL_INACTIVE", "Hospital is currently inactive.")

    try:
        tz: ZoneInfo | timezone = ZoneInfo(hospital.timezone)
    except ZoneInfoNotFoundError:
        tz = timezone.utc

    if scope == "voice":
        if voice_fingerprint is None:
            raise BookingValidationError("INVALID_BOOKING_REQUEST", "Voice confirmation fingerprint is required.")
        req_hash = voice_fingerprint
    else:
        if patient_id is None:
            raise BookingValidationError("INVALID_BOOKING_REQUEST", "patient_id is required.")
        req_hash = _compute_staff_request_hash(
            hospital_id=hospital_id,
            patient_id=patient_id,
            department_id=department_id,
            doctor_id=doctor_id,
            slot_id=slot_id,
        )

    # 1. Resolve idempotency replay BEFORE creating any provisional patient or claiming any slot
    if cleaned_key is not None:
        idemp_stmt = select(BookingIdempotencyKey).where(
            BookingIdempotencyKey.hospital_id == hospital_id,
            BookingIdempotencyKey.scope == scope,
            BookingIdempotencyKey.idempotency_key == cleaned_key,
        )
        if voice_session_id is not None:
            idemp_stmt = idemp_stmt.where(BookingIdempotencyKey.voice_session_id == voice_session_id)
        existing_key = db.scalar(idemp_stmt)
        if existing_key is not None:
            if existing_key.request_hash != req_hash:
                raise BookingConflictError(
                    "IDEMPOTENCY_KEY_CONFLICT",
                    "Idempotency-Key was already used with a different booking request.",
                )
            return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)

    # 2. Validate doctor, department, and slot eligibility inside transaction
    doctor = db.scalar(
        select(Doctor).where(
            Doctor.hospital_id == hospital_id,
            Doctor.doctor_id == doctor_id,
            Doctor.department_id == department_id,
        )
    )
    if doctor is None:
        raise BookingNotFoundError("APPOINTMENT_SLOT_NOT_FOUND", "Appointment slot was not found.")
    if not doctor.is_active:
        raise BookingConflictError("DOCTOR_INACTIVE", "Selected doctor is currently inactive.")

    department = db.scalar(
        select(Department).where(
            Department.hospital_id == hospital_id,
            Department.department_id == department_id,
        )
    )
    if department is None or not department.is_active:
        raise BookingConflictError("DEPARTMENT_INACTIVE", "Selected department is currently inactive.")

    slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.slot_id == slot_id,
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.doctor_id == doctor_id,
        )
        .with_for_update()
    )
    if slot is None:
        raise BookingNotFoundError("APPOINTMENT_SLOT_NOT_FOUND", "Appointment slot was not found.")

    # Re-check idempotency AFTER acquiring the slot lock so concurrent identical requests converge.
    if cleaned_key is not None:
        idemp_stmt = select(BookingIdempotencyKey).where(
            BookingIdempotencyKey.hospital_id == hospital_id,
            BookingIdempotencyKey.scope == scope,
            BookingIdempotencyKey.idempotency_key == cleaned_key,
        )
        if voice_session_id is not None:
            idemp_stmt = idemp_stmt.where(BookingIdempotencyKey.voice_session_id == voice_session_id)
        existing_key = db.scalar(idemp_stmt)
        if existing_key is not None:
            if existing_key.request_hash != req_hash:
                db.rollback()
                raise BookingConflictError(
                    "IDEMPOTENCY_KEY_CONFLICT",
                    "Idempotency-Key was already used with a different booking request.",
                )
            return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)

    now_utc = datetime.now(timezone.utc)
    if slot.status != "available" or _as_utc(slot.starts_at) <= now_utc:
        raise BookingConflictError(
            "SLOT_UNAVAILABLE",
            "That appointment time is no longer available.",
        )

    # 3. Validate existing patient OR create provisional patient inside this transaction boundary
    resolved_patient: Patient | None = None
    if patient_id is not None:
        resolved_patient = db.scalar(
            select(Patient)
            .where(
                Patient.patient_id == patient_id,
                Patient.hospital_id == hospital_id,
            )
            .with_for_update()
        )
        if resolved_patient is None:
            raise BookingNotFoundError("PATIENT_NOT_FOUND", "Patient record was not found.")
        if resolved_patient.status != "active":
            raise BookingConflictError(
                "PATIENT_INACTIVE",
                "Appointments cannot be booked for an inactive patient.",
            )
    elif provisional_patient is not None:
        resolved_patient = Patient(
            patient_id=uuid4(),
            hospital_id=hospital_id,
            full_name=provisional_patient.full_name,
            full_name_key=provisional_patient.full_name_key,
            date_of_birth=None,
            reported_age_years=provisional_patient.reported_age_years,
            age_observed_at=provisional_patient.age_observed_at,
            identity_verification_status="unverified_voice",
            gender="prefer_not_to_say",
            mobile_number=provisional_patient.mobile_number,
            status="active",
        )
        db.add(resolved_patient)
        db.flush()
    else:
        raise BookingValidationError("INVALID_BOOKING_REQUEST", "Patient details are required.")

    # 4. Check overlapping active intervals for the same patient and doctor
    active_statuses = (AppointmentStatus.SCHEDULED.value, AppointmentStatus.CONFIRMED.value)
    patient_overlap = db.scalar(
        select(Appointment.appointment_id)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.patient_id == resolved_patient.patient_id,
            Appointment.status.in_(active_statuses),
            Appointment.starts_at < slot.ends_at,
            Appointment.ends_at > slot.starts_at,
        )
        .limit(1)
    )
    if patient_overlap is not None:
        db.rollback()
        raise BookingConflictError(
            "PATIENT_TIME_CONFLICT",
            "The patient already has an appointment overlapping this time.",
        )

    doctor_overlap = db.scalar(
        select(Appointment.appointment_id)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(active_statuses),
            Appointment.starts_at < slot.ends_at,
            Appointment.ends_at > slot.starts_at,
        )
        .limit(1)
    )
    if doctor_overlap is not None:
        db.rollback()
        raise BookingConflictError(
            "SLOT_UNAVAILABLE",
            "That appointment time is no longer available.",
        )

    # 5. Atomic conditional slot claim
    claim = db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == slot_id,
            AppointmentSlot.status == "available",
        )
        .values(status="booked")
    )
    if claim.rowcount != 1:
        db.rollback()
        if cleaned_key is not None:
            existing_key = db.scalar(
                select(BookingIdempotencyKey).where(
                    BookingIdempotencyKey.hospital_id == hospital_id,
                    BookingIdempotencyKey.scope == scope,
                    BookingIdempotencyKey.idempotency_key == cleaned_key,
                )
            )
            if existing_key is not None and existing_key.request_hash == req_hash:
                return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)
        raise BookingConflictError(
            "SLOT_UNAVAILABLE",
            "That appointment time is no longer available.",
        )

    appointment = Appointment(
        appointment_id=uuid4(),
        hospital_id=hospital_id,
        patient_id=resolved_patient.patient_id,
        doctor_id=doctor_id,
        slot_id=slot.slot_id,
        starts_at=slot.starts_at,
        ends_at=slot.ends_at,
        status=initial_status,
        created_by_user_id=actor_user_id,
    )
    db.add(appointment)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if cleaned_key is not None:
            existing_key = db.scalar(
                select(BookingIdempotencyKey).where(
                    BookingIdempotencyKey.hospital_id == hospital_id,
                    BookingIdempotencyKey.scope == scope,
                    BookingIdempotencyKey.idempotency_key == cleaned_key,
                )
            )
            if existing_key is not None and existing_key.request_hash == req_hash:
                return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)
        if not _is_active_slot_conflict(exc):
            raise
        raise BookingConflictError(
            "SLOT_UNAVAILABLE",
            "That appointment time is no longer available.",
        ) from exc

    # 6. Allocate queue token + record idempotency key + audit event inside the same transaction
    try:
        queue_date = _as_utc(slot.starts_at).astimezone(tz).date()
        queue_entry = allocate_queue_entry(
            db,
            hospital_id=hospital_id,
            appointment_id=appointment.appointment_id,
            doctor_id=doctor_id,
            patient_id=resolved_patient.patient_id,
            queue_date=queue_date,
            initial_status="scheduled",
        )
        from app.services.tracking import issue_tracking_credential

        tracking_ref, tracking_secret = issue_tracking_credential(
            db,
            hospital_id=hospital_id,
            appointment_id=appointment.appointment_id,
            appointment_starts_at=slot.starts_at,
        )
    except Exception:
        db.rollback()
        raise

    if cleaned_key is not None:
        db.add(
            BookingIdempotencyKey(
                idempotency_id=uuid4(),
                hospital_id=hospital_id,
                scope=scope,
                idempotency_key=cleaned_key,
                voice_session_id=voice_session_id,
                request_hash=req_hash,
                appointment_id=appointment.appointment_id,
                token_number=queue_entry.token_number,
            )
        )
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            if not _is_idempotency_conflict(exc):
                raise
            existing_key = db.scalar(
                select(BookingIdempotencyKey).where(
                    BookingIdempotencyKey.hospital_id == hospital_id,
                    BookingIdempotencyKey.scope == scope,
                    BookingIdempotencyKey.idempotency_key == cleaned_key,
                )
            )
            if existing_key is not None and existing_key.request_hash == req_hash:
                return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)
            raise BookingConflictError(
                "IDEMPOTENCY_KEY_CONFLICT",
                "Idempotency-Key was already used with a different booking request.",
            ) from exc

    record_audit_event(
        db,
        audit_action,
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="appointment",
        target_id=appointment.appointment_id,
        details={"status": initial_status, "token_number": queue_entry.token_number},
        commit=False,
    )
    db.commit()

    # 7. External/WebSocket broadcast happens outside locks and never fails a committed booking
    try:
        snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=queue_date)
        await queue_ws_manager.broadcast(hospital_id, snapshot)
    except Exception:
        logger.warning("Queue WebSocket broadcast failed after booking commit for appointment %s", appointment.appointment_id)

    return BookingResult(
        appointment=appointment,
        queue_entry=queue_entry,
        token_number=queue_entry.token_number,
        queue_date=queue_date,
        patient_id=resolved_patient.patient_id,
        tracking_reference=tracking_ref,
        tracking_secret=tracking_secret,
        is_replay=False,
    )


async def reschedule_appointment_atomic(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    new_slot_id: UUID,
    new_doctor_id: UUID | None = None,
    idempotency_key: str | None = None,
    actor_user_id: UUID | None = None,
    audit_action: str = "appointment.rescheduled",
) -> BookingResult:
    """Atomically reschedule (and optionally reassign doctor for) an active appointment."""
    from app.models import AppointmentNotificationPreference, AppointmentTrackingCredential, NotificationOutbox
    from app.services.queue import _format_token
    from app.services.tracking import TRACKING_CREDENTIAL_TTL

    cleaned_key: str | None = None
    if idempotency_key is not None:
        stripped = idempotency_key.strip()
        if not stripped or len(stripped) > MAX_IDEMPOTENCY_KEY_LENGTH:
            raise BookingValidationError("INVALID_IDEMPOTENCY_KEY", "Idempotency-Key is invalid.")
        cleaned_key = stripped

    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
    if hospital is None or not hospital.is_active:
        raise BookingConflictError("HOSPITAL_INACTIVE", "Hospital is currently inactive.")
    try:
        tz: ZoneInfo | timezone = ZoneInfo(hospital.timezone)
    except ZoneInfoNotFoundError:
        tz = timezone.utc

    req_hash = hashlib.sha256(
        f"reschedule|{hospital_id}|{appointment_id}|{new_slot_id}|{new_doctor_id or ''}".encode("utf-8")
    ).hexdigest()
    if cleaned_key is not None:
        existing_key = db.scalar(
            select(BookingIdempotencyKey).where(
                BookingIdempotencyKey.hospital_id == hospital_id,
                BookingIdempotencyKey.scope == "reschedule",
                BookingIdempotencyKey.idempotency_key == cleaned_key,
            )
        )
        if existing_key is not None:
            if existing_key.request_hash != req_hash:
                raise BookingConflictError("IDEMPOTENCY_KEY_CONFLICT", "Idempotency-Key was already used with a different reschedule request.")
            return _load_replay_result(db, hospital_id=hospital_id, existing_key=existing_key, tz=tz)

    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
        .with_for_update()
    )
    if appointment is None:
        raise BookingNotFoundError("APPOINTMENT_NOT_FOUND", "Appointment was not found.")
    if appointment.status not in {AppointmentStatus.SCHEDULED.value, AppointmentStatus.CONFIRMED.value}:
        raise BookingConflictError(
            "APPOINTMENT_NOT_RESCHEDULABLE",
            "Completed, cancelled, or no-show appointments cannot be rescheduled.",
        )

    queue_entry = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment.appointment_id,
        )
        .with_for_update()
    )
    if queue_entry is not None and queue_entry.status in {
        "called",
        "serving",
        "completed",
        "cancelled",
        "no_show",
        "rescheduled",
    }:
        raise BookingConflictError(
            "APPOINTMENT_NOT_RESCHEDULABLE",
            f"Cannot reschedule while appointment queue status is '{queue_entry.status}'.",
        )

    target_doctor_id = new_doctor_id or appointment.doctor_id
    doctor = db.scalar(
        select(Doctor).where(
            Doctor.hospital_id == hospital_id,
            Doctor.doctor_id == target_doctor_id,
        )
    )
    if doctor is None or not doctor.is_active:
        raise BookingConflictError("DOCTOR_INACTIVE", "Selected doctor is currently unavailable.")

    new_slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == new_slot_id,
            AppointmentSlot.doctor_id == target_doctor_id,
        )
        .with_for_update()
    )
    if new_slot is None:
        raise BookingNotFoundError("APPOINTMENT_SLOT_NOT_FOUND", "Replacement slot was not found.")

    now_utc = datetime.now(timezone.utc)
    if new_slot.slot_id == appointment.slot_id:
        raise BookingConflictError("SAME_SLOT", "Appointment is already scheduled for that slot.")
    if new_slot.status != "available" or _as_utc(new_slot.starts_at) <= now_utc:
        raise BookingConflictError("SLOT_UNAVAILABLE", "The selected replacement slot is no longer available.")

    active_statuses = (AppointmentStatus.SCHEDULED.value, AppointmentStatus.CONFIRMED.value)
    patient_overlap = db.scalar(
        select(Appointment.appointment_id)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.patient_id == appointment.patient_id,
            Appointment.appointment_id != appointment.appointment_id,
            Appointment.status.in_(active_statuses),
            Appointment.starts_at < new_slot.ends_at,
            Appointment.ends_at > new_slot.starts_at,
        )
        .limit(1)
    )
    if patient_overlap is not None:
        raise BookingConflictError("PATIENT_TIME_CONFLICT", "You already have another appointment at that time.")

    old_slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == appointment.slot_id,
        )
        .with_for_update()
    )

    claim = db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == new_slot_id,
            AppointmentSlot.status == "available",
        )
        .values(status="booked")
    )
    if claim.rowcount != 1:
        raise BookingConflictError("SLOT_UNAVAILABLE", "The selected replacement slot is no longer available.")

    if old_slot is not None and old_slot.status == "booked":
        old_slot.status = "available"

    old_doctor_id = appointment.doctor_id
    appointment.doctor_id = target_doctor_id
    appointment.slot_id = new_slot.slot_id
    appointment.starts_at = new_slot.starts_at
    appointment.ends_at = new_slot.ends_at
    appointment.status = AppointmentStatus.SCHEDULED.value

    new_q_date = _as_utc(new_slot.starts_at).astimezone(tz).date()
    old_q_date = queue_entry.queue_date if queue_entry else new_q_date
    if queue_entry is not None:
        if queue_entry.queue_date != new_q_date:
            from sqlalchemy import func as sa_func

            next_seq = (
                db.scalar(
                    select(sa_func.coalesce(sa_func.max(QueueEntry.token_sequence), 0)).where(
                        QueueEntry.hospital_id == hospital_id,
                        QueueEntry.queue_date == new_q_date,
                    )
                )
                or 0
            ) + 1
            queue_entry.queue_date = new_q_date
            queue_entry.token_sequence = next_seq
            queue_entry.queue_order = next_seq
            queue_entry.token_number = _format_token(next_seq)
        queue_entry.doctor_id = target_doctor_id
        queue_entry.status = "scheduled"
        queue_entry.checked_in_at = None
        queue_entry.called_at = None
        queue_entry.serving_started_at = None
        queue_entry.completed_at = None

    # Suppress stale outbox jobs (including claimed processing ones) and start a new notification cycle
    db.execute(
        update(NotificationOutbox)
        .where(
            NotificationOutbox.hospital_id == hospital_id,
            NotificationOutbox.appointment_id == appointment.appointment_id,
            NotificationOutbox.status.in_(("pending", "processing")),
        )
        .values(status="suppressed", last_error="rescheduled")
    )
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment.appointment_id,
        )
    )
    if pref is not None:
        pref.notification_cycle = int(pref.notification_cycle or 1) + 1
        pref.near_turn_sent_at = None

    cred = db.scalar(
        select(AppointmentTrackingCredential).where(
            AppointmentTrackingCredential.hospital_id == hospital_id,
            AppointmentTrackingCredential.appointment_id == appointment.appointment_id,
        )
    )
    if cred is not None:
        new_exp = max(now_utc, _as_utc(new_slot.starts_at)) + TRACKING_CREDENTIAL_TTL
        if _as_utc(cred.expires_at) < new_exp:
            cred.expires_at = new_exp

    if cleaned_key is not None:
        db.add(
            BookingIdempotencyKey(
                idempotency_id=uuid4(),
                hospital_id=hospital_id,
                scope="reschedule",
                idempotency_key=cleaned_key,
                request_hash=req_hash,
                appointment_id=appointment.appointment_id,
                token_number=queue_entry.token_number if queue_entry else "",
            )
        )
    record_audit_event(
        db,
        audit_action,
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="appointment",
        target_id=appointment.appointment_id,
        details={"new_slot_id": str(new_slot_id), "new_doctor_id": str(target_doctor_id)},
        commit=False,
    )
    db.commit()

    try:
        for d_id, q_d in {(old_doctor_id, old_q_date), (target_doctor_id, new_q_date)}:
            snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_d, doctor_id=d_id)
            await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=d_id, appointment_id=appointment.appointment_id)
    except Exception:
        logger.warning("WS broadcast failed after reschedule for appointment %s", appointment.appointment_id)

    return BookingResult(
        appointment=appointment,
        queue_entry=queue_entry,
        token_number=queue_entry.token_number if queue_entry else "",
        queue_date=new_q_date,
        patient_id=appointment.patient_id,
        tracking_reference=cred.tracking_reference if cred else None,
        tracking_secret=None,
        is_replay=False,
    )
