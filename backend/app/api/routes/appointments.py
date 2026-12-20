from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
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
from pydantic import BaseModel, ConfigDict
from app.services.booking import (
    BookingConflictError,
    BookingNotFoundError,
    BookingValidationError,
    book_appointment_atomic,
    get_eligible_available_slots,
    reschedule_appointment_atomic,
)
from app.services.tracking import rotate_tracking_credential
from app.services.queue import get_public_queue_snapshot, update_queue_entry_status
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
    rows = get_eligible_available_slots(
        db,
        hospital_id=context.hospital.hospital_id,
        department_id=department_id,
        doctor_id=doctor_id,
        start_utc=start_utc,
        end_utc=end_utc,
        limit=100,
    )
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
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> AppointmentResponse:
    hospital_id = context.hospital.hospital_id
    try:
        booking = await book_appointment_atomic(
            db,
            hospital_id=hospital_id,
            patient_id=body.patient_id,
            department_id=body.department_id,
            doctor_id=body.doctor_id,
            slot_id=body.slot_id,
            scope="staff",
            actor_user_id=context.user.user_id,
            initial_status=AppointmentStatus.SCHEDULED.value,
            idempotency_key=idempotency_key,
            audit_action="appointment.booked",
        )
    except BookingValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except BookingNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except BookingConflictError as exc:
        _record_booking_conflict(db, context, exc.code)
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    row = _appointment_row(db, hospital_id, booking.appointment.appointment_id)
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

    queue_entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment.appointment_id,
        )
    )
    if queue_entry is not None:
        update_queue_entry_status(
            db,
            hospital_id=hospital_id,
            queue_entry_id=queue_entry.queue_entry_id,
            new_status="cancelled",
        )
    else:
        appointment.status = AppointmentStatus.CANCELLED.value
        slot.status = "available"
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
        update_queue_entry_status(
            db,
            hospital_id=hospital_id,
            queue_entry_id=queue_entry.queue_entry_id,
            new_status=next_status,
        )
    else:
        appointment.status = next_status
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


class StaffRescheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: UUID
    doctor_id: UUID | None = None


@router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentResponse,
)
async def staff_reschedule_appointment(
    appointment_id: UUID,
    body: StaffRescheduleRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> AppointmentResponse:
    hospital_id = context.hospital.hospital_id
    try:
        await reschedule_appointment_atomic(
            db,
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            new_slot_id=body.slot_id,
            new_doctor_id=body.doctor_id,
            actor_user_id=context.user.user_id,
            audit_action="appointment.staff_rescheduled",
        )
    except BookingNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message}) from exc
    except BookingConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc
    row = _appointment_row(db, hospital_id, appointment_id)
    if row is None:
        raise HTTPException(
            status_code=500,
            detail={"code": "APPOINTMENT_RESPONSE_UNAVAILABLE", "message": "Appointment was saved but could not be loaded."},
        )
    return _appointment_response(row)


@router.post("/appointments/{appointment_id}/reissue-tracking")
def staff_reissue_tracking_credential(
    appointment_id: UUID,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    hospital_id = context.hospital.hospital_id
    ref, raw_secret = rotate_tracking_credential(
        db,
        hospital_id=hospital_id,
        appointment_id=appointment_id,
        actor_user_id=context.user.user_id,
        reason="staff_assisted_recovery",
    )
    return {
        "tracking_reference": ref,
        "tracking_secret": raw_secret,
    }
