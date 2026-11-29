from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.db import get_db
from app.models import AppointmentSlot, Department, Doctor
from app.services.audit import record_audit_event

router = APIRouter(prefix="/staff", tags=["staff catalog"])


class DoctorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID
    display_name: str = Field(min_length=2, max_length=160)
    specialty: str = Field(min_length=2, max_length=120)
    profile_summary: str = Field(min_length=4, max_length=500)
    is_active: bool = True


class DoctorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID | None = None
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    specialty: str | None = Field(default=None, min_length=2, max_length=120)
    profile_summary: str | None = Field(default=None, min_length=4, max_length=500)
    is_active: bool | None = None


class SlotCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doctor_id: UUID
    starts_at: datetime
    ends_at: datetime


class SlotUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern="^(available|unavailable)$")


@router.post("/doctors", status_code=201)
def create_doctor(
    body: DoctorCreateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    department = db.scalar(
        select(Department).where(
            Department.hospital_id == hospital_id,
            Department.department_id == body.department_id,
            Department.is_active.is_(True),
        )
    )
    if department is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DEPARTMENT_NOT_FOUND", "message": "Selected department was not found."},
        )
    doctor = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=department.department_id,
        display_name=body.display_name.strip(),
        specialty=body.specialty.strip(),
        profile_summary=body.profile_summary.strip(),
        is_active=body.is_active,
    )
    db.add(doctor)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DOCTOR_ALREADY_EXISTS", "message": "Doctor already exists in this department."},
        ) from exc

    record_audit_event(
        db,
        "doctor.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=doctor.doctor_id,
        commit=False,
    )
    db.commit()
    return {
        "doctor_id": doctor.doctor_id,
        "department_id": doctor.department_id,
        "department_name": department.name,
        "display_name": doctor.display_name,
        "specialty": doctor.specialty,
        "profile_summary": doctor.profile_summary,
        "is_active": doctor.is_active,
    }


@router.patch("/doctors/{doctor_id}")
def update_doctor(
    doctor_id: UUID,
    body: DoctorUpdateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    doctor = db.scalar(
        select(Doctor).where(
            Doctor.hospital_id == hospital_id,
            Doctor.doctor_id == doctor_id,
        )
    )
    if doctor is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DOCTOR_NOT_FOUND", "message": "Doctor was not found."},
        )
    if body.department_id is not None:
        dept = db.scalar(
            select(Department).where(
                Department.hospital_id == hospital_id,
                Department.department_id == body.department_id,
            )
        )
        if dept is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "DEPARTMENT_NOT_FOUND", "message": "Department was not found."},
            )
        doctor.department_id = body.department_id
    if body.display_name is not None:
        doctor.display_name = body.display_name.strip()
    if body.specialty is not None:
        doctor.specialty = body.specialty.strip()
    if body.profile_summary is not None:
        doctor.profile_summary = body.profile_summary.strip()
    if body.is_active is not None:
        doctor.is_active = body.is_active

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DOCTOR_CONFLICT", "message": "Doctor details conflict with an existing record."},
        ) from exc

    dept_name = db.scalar(
        select(Department.name).where(
            Department.hospital_id == hospital_id,
            Department.department_id == doctor.department_id,
        )
    )
    record_audit_event(
        db,
        "doctor.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=doctor.doctor_id,
        commit=False,
    )
    db.commit()
    return {
        "doctor_id": doctor.doctor_id,
        "department_id": doctor.department_id,
        "department_name": dept_name,
        "display_name": doctor.display_name,
        "specialty": doctor.specialty,
        "profile_summary": doctor.profile_summary,
        "is_active": doctor.is_active,
    }


@router.post("/appointment-slots", status_code=201)
def create_appointment_slot(
    body: SlotCreateRequest,
    context: StaffContext = Depends(require_permission("appointments:book")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    doctor = db.scalar(
        select(Doctor).where(
            Doctor.hospital_id == hospital_id,
            Doctor.doctor_id == body.doctor_id,
            Doctor.is_active.is_(True),
        )
    )
    if doctor is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DOCTOR_NOT_FOUND", "message": "Doctor was not found."},
        )
    starts = body.starts_at if body.starts_at.tzinfo else body.starts_at.replace(tzinfo=timezone.utc)
    ends = body.ends_at if body.ends_at.tzinfo else body.ends_at.replace(tzinfo=timezone.utc)
    if starts >= ends:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SLOT_RANGE", "message": "End time must be after start time."},
        )
    slot = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hospital_id,
        doctor_id=doctor.doctor_id,
        starts_at=starts.astimezone(timezone.utc),
        ends_at=ends.astimezone(timezone.utc),
        status="available",
        is_demo_schedule=False,
    )
    db.add(slot)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "SLOT_ALREADY_EXISTS", "message": "A slot already exists at that start time."},
        ) from exc
    record_audit_event(
        db,
        "appointment_slot.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="appointment_slot",
        target_id=slot.slot_id,
        commit=False,
    )
    db.commit()
    return {
        "slot_id": slot.slot_id,
        "doctor_id": slot.doctor_id,
        "starts_at": slot.starts_at.isoformat(),
        "ends_at": slot.ends_at.isoformat(),
        "status": slot.status,
    }


@router.patch("/appointment-slots/{slot_id}")
def update_appointment_slot(
    slot_id: UUID,
    body: SlotUpdateRequest,
    context: StaffContext = Depends(require_permission("appointments:book")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    slot = db.scalar(
        select(AppointmentSlot).where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.slot_id == slot_id,
        )
    )
    if slot is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "SLOT_NOT_FOUND", "message": "Appointment slot was not found."},
        )
    if slot.status == "booked":
        raise HTTPException(
            status_code=409,
            detail={"code": "SLOT_BOOKED", "message": "Cannot modify a booked appointment slot."},
        )
    slot.status = body.status
    db.commit()
    return {
        "slot_id": slot.slot_id,
        "doctor_id": slot.doctor_id,
        "starts_at": slot.starts_at.isoformat(),
        "ends_at": slot.ends_at.isoformat(),
        "status": slot.status,
    }
