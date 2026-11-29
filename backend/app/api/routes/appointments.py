from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.db import get_db
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    Patient,
    QueueEntry,
)
from app.schemas import (
    AppointmentCreateRequest,
    AppointmentOptionsResponse,
    AppointmentResponse,
    AppointmentSlotResponse,
    AppointmentStatus,
    AppointmentStatusUpdateRequest,
    DepartmentOption,
    DoctorOption,
)
from app.services.audit import record_audit_event
from app.services.queue import allocate_queue_entry, get_public_queue_snapshot
from app.services.ws_queue import queue_ws_manager

router = APIRouter(prefix="/staff", tags=["staff appointments"])


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _appointment_row(db: Session, hospital_id: UUID, appointment_id: UUID):
    return db.execute(
        select(
            Appointment,
            Patient.full_name,
            Department.department_id,
            Department.name,
            Doctor.display_name,
        )
        .join(
            Patient,
            (Patient.hospital_id == Appointment.hospital_id)
            & (Patient.patient_id == Appointment.patient_id),
        )
        .join(
            Doctor,
            (Doctor.hospital_id == Appointment.hospital_id)
            & (Doctor.doctor_id == Appointment.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
    ).one_or_none()


def _appointment_response(row) -> AppointmentResponse:
    appointment, patient_name, department_id, department_name, doctor_name = row
    return AppointmentResponse(
        appointment_id=appointment.appointment_id,
        patient_id=appointment.patient_id,
        patient_name=patient_name,
        department_id=department_id,
        department_name=department_name,
        doctor_id=appointment.doctor_id,
        doctor_name=doctor_name,
        slot_id=appointment.slot_id,
        starts_at=_as_utc(appointment.starts_at),
        ends_at=_as_utc(appointment.ends_at),
        status=appointment.status,
        created_at=_as_utc(appointment.created_at),
    )


def _record_booking_conflict(
    db: Session,
    context: StaffContext,
    reason_code: str,
) -> None:
    record_audit_event(
        db,
        "appointment.booking.denied",
        "failure",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        reason_code=reason_code,
    )


def _is_active_slot_conflict(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == "uq_appointments_active_slot":
        return True
    return (
        "uq_appointments_active_slot" in str(exc.orig)
        or "UNIQUE constraint failed: appointments.slot_id" in str(exc.orig)
    )


@router.get(
    "/appointment-options",
    response_model=AppointmentOptionsResponse,
)
def get_appointment_options(
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> AppointmentOptionsResponse:
    hospital_id = context.hospital.hospital_id
    departments = db.scalars(
        select(Department)
        .where(
            Department.hospital_id == hospital_id,
            Department.is_active.is_(True),
        )
        .order_by(Department.name)
    ).all()
    doctors = db.execute(
        select(Doctor, Department.name)
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .where(
            Doctor.hospital_id == hospital_id,
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
        )
        .order_by(Doctor.display_name)
    ).all()
    return AppointmentOptionsResponse(
        departments=[
            DepartmentOption(department_id=item.department_id, name=item.name)
            for item in departments
        ],
        doctors=[
            DoctorOption(
                doctor_id=doctor.doctor_id,
                department_id=doctor.department_id,
                department_name=department_name,
                display_name=doctor.display_name,
                specialty=doctor.specialty,
            )
            for doctor, department_name in doctors
        ],
    )


@router.get(
    "/appointment-slots",
    response_model=list[AppointmentSlotResponse],
)
def list_available_slots(
    slot_date: date = Query(alias="date"),
    department_id: UUID | None = None,
    doctor_id: UUID | None = None,
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> list[AppointmentSlotResponse]:
    try:
        hospital_timezone = ZoneInfo(context.hospital.timezone)
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "HOSPITAL_TIMEZONE_UNAVAILABLE",
                "message": "Appointment availability is temporarily unavailable.",
            },
        ) from exc

    local_start = datetime.combine(slot_date, time.min, tzinfo=hospital_timezone)
    local_end = local_start + timedelta(days=1)
    start_utc = local_start.astimezone(timezone.utc)
    end_utc = local_end.astimezone(timezone.utc)
    statement = (
        select(AppointmentSlot, Doctor, Department.name)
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
            AppointmentSlot.hospital_id == context.hospital.hospital_id,
            AppointmentSlot.status == "available",
            AppointmentSlot.starts_at >= start_utc,
            AppointmentSlot.starts_at < end_utc,
            AppointmentSlot.starts_at > datetime.now(timezone.utc),
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
        )
    )
    if department_id is not None:
        statement = statement.where(Doctor.department_id == department_id)
    if doctor_id is not None:
        statement = statement.where(Doctor.doctor_id == doctor_id)

    rows = db.execute(statement.order_by(AppointmentSlot.starts_at).limit(100)).all()
    return [
        AppointmentSlotResponse(
            slot_id=slot.slot_id,
            doctor_id=doctor.doctor_id,
            doctor_name=doctor.display_name,
            department_id=doctor.department_id,
            department_name=department_name,
            starts_at=_as_utc(slot.starts_at),
            ends_at=_as_utc(slot.ends_at),
            is_demo_schedule=slot.is_demo_schedule,
        )
        for slot, doctor, department_name in rows
    ]


@router.post("/appointments", response_model=AppointmentResponse, status_code=201)
async def book_appointment(
    body: AppointmentCreateRequest,
    context: StaffContext = Depends(require_permission("appointments:book")),
    db: Session = Depends(get_db),
) -> AppointmentResponse:
    hospital_id = context.hospital.hospital_id
    patient = db.scalar(
        select(Patient)
        .where(
            Patient.patient_id == body.patient_id,
            Patient.hospital_id == hospital_id,
        )
        .with_for_update()
    )
    if patient is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "PATIENT_NOT_FOUND", "message": "Patient record was not found."},
        )
    if patient.status != "active":
        raise HTTPException(
            status_code=409,
            detail={"code": "PATIENT_INACTIVE", "message": "Appointments cannot be booked for an inactive patient."},
        )

    slot = db.scalar(
        select(AppointmentSlot)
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
            AppointmentSlot.slot_id == body.slot_id,
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.doctor_id == body.doctor_id,
            Doctor.department_id == body.department_id,
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
        )
        .with_for_update()
    )
    if slot is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "APPOINTMENT_SLOT_NOT_FOUND", "message": "Appointment slot was not found."},
        )
    if slot.status != "available" or _as_utc(slot.starts_at) <= datetime.now(timezone.utc):
        _record_booking_conflict(db, context, "SLOT_UNAVAILABLE")
        raise HTTPException(
            status_code=409,
            detail={"code": "SLOT_UNAVAILABLE", "message": "That appointment time is no longer available."},
        )

    claim = db.execute(
        update(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == body.slot_id,
            AppointmentSlot.status == "available",
        )
        .values(status="booked")
    )
    if claim.rowcount != 1:
        db.rollback()
        _record_booking_conflict(db, context, "SLOT_UNAVAILABLE")
        raise HTTPException(
            status_code=409,
            detail={"code": "SLOT_UNAVAILABLE", "message": "That appointment time is no longer available."},
        )

    appointment = Appointment(
        appointment_id=uuid4(),
        hospital_id=hospital_id,
        patient_id=patient.patient_id,
        doctor_id=body.doctor_id,
        slot_id=slot.slot_id,
        starts_at=slot.starts_at,
        ends_at=slot.ends_at,
        status=AppointmentStatus.SCHEDULED.value,
        created_by_user_id=context.user.user_id,
    )
    db.add(appointment)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if not _is_active_slot_conflict(exc):
            raise
        _record_booking_conflict(db, context, "SLOT_UNAVAILABLE")
        raise HTTPException(
            status_code=409,
            detail={"code": "SLOT_UNAVAILABLE", "message": "That appointment time is no longer available."},
        ) from exc

    queue_date = _as_utc(slot.starts_at).astimezone(ZoneInfo(context.hospital.timezone)).date()
    queue_entry = allocate_queue_entry(
        db,
        hospital_id=hospital_id,
        appointment_id=appointment.appointment_id,
        doctor_id=body.doctor_id,
        patient_id=patient.patient_id,
        queue_date=queue_date,
    )
    record_audit_event(
        db,
        "appointment.booked",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="appointment",
        target_id=appointment.appointment_id,
        details={"status": AppointmentStatus.SCHEDULED.value, "token_number": queue_entry.token_number},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=queue_date)
    await queue_ws_manager.broadcast(hospital_id, snapshot)
    row = _appointment_row(db, hospital_id, appointment.appointment_id)
    if row is None:
        raise HTTPException(
            status_code=500,
            detail={"code": "APPOINTMENT_RESPONSE_UNAVAILABLE", "message": "Appointment was saved but could not be loaded."},
        )
    return _appointment_response(row)


@router.get("/appointments", response_model=list[AppointmentResponse])
def list_appointments(
    patient_id: UUID | None = None,
    doctor_id: UUID | None = None,
    appointment_date: date | None = Query(default=None, alias="date"),
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> list[AppointmentResponse]:
    statement = (
        select(
            Appointment,
            Patient.full_name,
            Department.department_id,
            Department.name,
            Doctor.display_name,
        )
        .join(
            Patient,
            (Patient.hospital_id == Appointment.hospital_id)
            & (Patient.patient_id == Appointment.patient_id),
        )
        .join(
            Doctor,
            (Doctor.hospital_id == Appointment.hospital_id)
            & (Doctor.doctor_id == Appointment.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id)
            & (Department.department_id == Doctor.department_id),
        )
        .where(Appointment.hospital_id == context.hospital.hospital_id)
    )
    if patient_id is not None:
        statement = statement.where(Appointment.patient_id == patient_id)
    if doctor_id is not None:
        statement = statement.where(Appointment.doctor_id == doctor_id)
    if appointment_date is not None:
        try:
            hospital_timezone = ZoneInfo(context.hospital.timezone)
        except ZoneInfoNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "HOSPITAL_TIMEZONE_UNAVAILABLE",
                    "message": "Appointment information is temporarily unavailable.",
                },
            ) from exc
        local_start = datetime.combine(
            appointment_date,
            time.min,
            tzinfo=hospital_timezone,
        )
        start_utc = local_start.astimezone(timezone.utc)
        end_utc = (local_start + timedelta(days=1)).astimezone(timezone.utc)
        statement = statement.where(
            Appointment.starts_at >= start_utc,
            Appointment.starts_at < end_utc,
        )

    rows = db.execute(
        statement.order_by(Appointment.starts_at.desc()).limit(100)
    ).all()
    record_audit_event(
        db,
        "appointment.search",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        details={
            "filters": ",".join(
                field
                for field, value in (
                    ("patient_id", patient_id),
                    ("doctor_id", doctor_id),
                    ("date", appointment_date),
                )
                if value is not None
            )
        },
    )
    return [_appointment_response(row) for row in rows]


@router.get("/appointments/{appointment_id}", response_model=AppointmentResponse)
def get_appointment(
    appointment_id: UUID,
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> AppointmentResponse:
    row = _appointment_row(db, context.hospital.hospital_id, appointment_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."},
        )
    record_audit_event(
        db,
        "appointment.viewed",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="appointment",
        target_id=appointment_id,
    )
    return _appointment_response(row)


@router.post(
    "/appointments/{appointment_id}/cancel",
    response_model=AppointmentResponse,
)
async def cancel_appointment(
    appointment_id: UUID,
    context: StaffContext = Depends(require_permission("appointments:cancel")),
    db: Session = Depends(get_db),
) -> AppointmentResponse:
    hospital_id = context.hospital.hospital_id
    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.appointment_id == appointment_id,
            Appointment.hospital_id == hospital_id,
        )
        .with_for_update()
    )
    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."},
        )
    if appointment.status not in {
        AppointmentStatus.SCHEDULED.value,
        AppointmentStatus.CONFIRMED.value,
    }:
        raise HTTPException(
            status_code=409,
            detail={"code": "APPOINTMENT_NOT_CANCELLABLE", "message": "This appointment cannot be cancelled."},
        )

    slot = db.scalar(
        select(AppointmentSlot)
        .where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.doctor_id == appointment.doctor_id,
            AppointmentSlot.slot_id == appointment.slot_id,
        )
        .with_for_update()
    )
    if slot is None or slot.status != "booked":
        raise HTTPException(
            status_code=409,
            detail={"code": "APPOINTMENT_STATE_CONFLICT", "message": "Appointment availability could not be updated."},
        )

    appointment.status = AppointmentStatus.CANCELLED.value
    slot.status = "available"
    queue_entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment.appointment_id,
        )
    )
    if queue_entry is not None:
        queue_entry.status = "cancelled"
        queue_entry.completed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "appointment.cancelled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="appointment",
        target_id=appointment.appointment_id,
        details={"status": AppointmentStatus.CANCELLED.value},
        commit=False,
    )
    db.commit()
    q_date = queue_entry.queue_date if queue_entry is not None else None
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date)
    await queue_ws_manager.broadcast(hospital_id, snapshot)
    row = _appointment_row(db, hospital_id, appointment_id)
    if row is None:
        raise HTTPException(
            status_code=500,
            detail={"code": "APPOINTMENT_RESPONSE_UNAVAILABLE", "message": "Appointment was saved but could not be loaded."},
        )
    return _appointment_response(row)


@router.patch(
    "/appointments/{appointment_id}/status",
    response_model=AppointmentResponse,
)
async def update_appointment_status(
    appointment_id: UUID,
    body: AppointmentStatusUpdateRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> AppointmentResponse:
    hospital_id = context.hospital.hospital_id
    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.appointment_id == appointment_id,
            Appointment.hospital_id == hospital_id,
        )
        .with_for_update()
    )
    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."},
        )

    valid_transitions = {
        AppointmentStatus.SCHEDULED.value: {AppointmentStatus.CONFIRMED.value},
        AppointmentStatus.CONFIRMED.value: {
            AppointmentStatus.COMPLETED.value,
            AppointmentStatus.NO_SHOW.value,
        },
    }
    next_status = body.status.value
    if next_status not in valid_transitions.get(appointment.status, set()):
        raise HTTPException(
            status_code=409,
            detail={"code": "INVALID_APPOINTMENT_TRANSITION", "message": "The appointment status cannot be changed that way."},
        )

    old_status = appointment.status
    appointment.status = next_status
    queue_entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment.appointment_id,
        )
    )
    if queue_entry is not None and next_status in {
        AppointmentStatus.COMPLETED.value,
        AppointmentStatus.NO_SHOW.value,
    }:
        queue_entry.status = next_status
        queue_entry.completed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "appointment.status.changed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="appointment",
        target_id=appointment.appointment_id,
        details={"old_status": old_status, "new_status": next_status},
        commit=False,
    )
    db.commit()
    q_date = queue_entry.queue_date if queue_entry is not None else None
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date)
    await queue_ws_manager.broadcast(hospital_id, snapshot)
    row = _appointment_row(db, hospital_id, appointment_id)
    if row is None:
        raise HTTPException(
            status_code=500,
            detail={"code": "APPOINTMENT_RESPONSE_UNAVAILABLE", "message": "Appointment was saved but could not be loaded."},
        )
    return _appointment_response(row)
