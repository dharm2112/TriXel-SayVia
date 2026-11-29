from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.db import get_db
from app.models import AppointmentSlot, Department, Doctor, Hospital
from app.services.audit import record_audit_event

router = APIRouter(prefix="/staff", tags=["staff catalog"])


class DoctorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID
    display_name: str = Field(min_length=2, max_length=160)
    specialty: str = Field(min_length=2, max_length=120)
    profile_summary: str = Field(min_length=4, max_length=500)
    room_number: str | None = Field(default=None, max_length=40)
    floor_number: str | None = Field(default=None, max_length=40)
    building_name: str | None = Field(default=None, max_length=120)
    wing: str | None = Field(default=None, max_length=80)
    location_description: str | None = Field(default=None, max_length=400)
    is_active: bool = True


class DoctorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: UUID | None = None
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    specialty: str | None = Field(default=None, min_length=2, max_length=120)
    profile_summary: str | None = Field(default=None, min_length=4, max_length=500)
    room_number: str | None = Field(default=None, max_length=40)
    floor_number: str | None = Field(default=None, max_length=40)
    building_name: str | None = Field(default=None, max_length=120)
    wing: str | None = Field(default=None, max_length=80)
    location_description: str | None = Field(default=None, max_length=400)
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
        room_number=body.room_number.strip() if body.room_number else None,
        floor_number=body.floor_number.strip() if body.floor_number else None,
        building_name=body.building_name.strip() if body.building_name else None,
        wing=body.wing.strip() if body.wing else None,
        location_description=body.location_description.strip() if body.location_description else None,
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
        "room_number": doctor.room_number,
        "floor_number": doctor.floor_number,
        "building_name": doctor.building_name,
        "wing": doctor.wing,
        "location_description": doctor.location_description,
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
    if body.room_number is not None:
        doctor.room_number = body.room_number.strip() or None
    if body.floor_number is not None:
        doctor.floor_number = body.floor_number.strip() or None
    if body.building_name is not None:
        doctor.building_name = body.building_name.strip() or None
    if body.wing is not None:
        doctor.wing = body.wing.strip() or None
    if body.location_description is not None:
        doctor.location_description = body.location_description.strip() or None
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
        "room_number": doctor.room_number,
        "floor_number": doctor.floor_number,
        "building_name": doctor.building_name,
        "wing": doctor.wing,
        "location_description": doctor.location_description,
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


class DepartmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=4, max_length=500)


class DepartmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, min_length=4, max_length=500)
    is_active: bool | None = None


class HospitalInfoUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=160)
    address: str | None = Field(default=None, min_length=4, max_length=300)
    phone: str | None = Field(default=None, min_length=4, max_length=40)
    opening_hours: str | None = Field(default=None, min_length=4, max_length=200)


@router.post("/departments", status_code=201)
def create_department(
    body: DepartmentCreateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    department = Department(
        department_id=uuid4(),
        hospital_id=hospital_id,
        name=body.name.strip(),
        description=body.description.strip(),
        is_active=True,
    )
    db.add(department)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DEPARTMENT_ALREADY_EXISTS", "message": "Department already exists."},
        ) from exc
    record_audit_event(
        db,
        "department.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="department",
        target_id=department.department_id,
        commit=False,
    )
    db.commit()
    return {
        "department_id": department.department_id,
        "name": department.name,
        "description": department.description,
        "is_active": department.is_active,
    }


@router.patch("/departments/{department_id}")
def update_department(
    department_id: UUID,
    body: DepartmentUpdateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    department = db.scalar(
        select(Department).where(
            Department.hospital_id == hospital_id,
            Department.department_id == department_id,
        )
    )
    if department is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DEPARTMENT_NOT_FOUND", "message": "Department was not found."},
        )
    if body.name is not None:
        department.name = body.name.strip()
    if body.description is not None:
        department.description = body.description.strip()
    if body.is_active is not None:
        department.is_active = body.is_active
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DEPARTMENT_CONFLICT", "message": "Department name conflicts with an existing record."},
        ) from exc
    record_audit_event(
        db,
        "department.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="department",
        target_id=department.department_id,
        commit=False,
    )
    db.commit()
    return {
        "department_id": department.department_id,
        "name": department.name,
        "description": department.description,
        "is_active": department.is_active,
    }


@router.patch("/hospital-info")
def update_hospital_info(
    body: HospitalInfoUpdateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital = db.scalar(
        select(Hospital).where(Hospital.hospital_id == context.hospital.hospital_id)
    )
    if hospital is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital was not found."},
        )
    if body.name is not None:
        hospital.name = body.name.strip()
    if body.address is not None:
        hospital.address = body.address.strip()
    if body.phone is not None:
        hospital.phone = body.phone.strip()
    if body.opening_hours is not None:
        hospital.opening_hours = body.opening_hours.strip()
    record_audit_event(
        db,
        "hospital.updated",
        "success",
        hospital_id=hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="hospital",
        target_id=hospital.hospital_id,
        commit=False,
    )
    db.commit()
    return {
        "hospital_id": hospital.hospital_id,
        "name": hospital.name,
        "address": hospital.address,
        "phone": hospital.phone,
        "opening_hours": hospital.opening_hours,
        "timezone": hospital.timezone,
    }
