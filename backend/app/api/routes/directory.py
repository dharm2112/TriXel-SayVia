from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Department, Doctor
from app.schemas import DepartmentResponse, DoctorLocationResponse, DoctorResponse

router = APIRouter(tags=["directory"])


@router.get("/departments", response_model=list[DepartmentResponse])
def list_departments(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[DepartmentResponse]:
    try:
        departments = db.scalars(
            select(Department)
            .where(
                Department.hospital_id == settings.hospital_id,
                Department.is_active.is_(True),
            )
            .order_by(Department.name)
        ).all()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Department information is unavailable."},
        ) from exc

    return [
        DepartmentResponse(
            department_id=item.department_id,
            name=item.name,
            description=item.description,
        )
        for item in departments
    ]


@router.get("/doctors", response_model=list[DoctorResponse])
def list_doctors(
    department_id: UUID | None = None,
    specialty: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[DoctorResponse]:
    normalized_specialty = specialty.strip() if specialty is not None else None
    if specialty is not None and not normalized_specialty:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SPECIALTY", "message": "Specialty cannot be blank."},
        )

    statement = (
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
    )
    if department_id is not None:
        statement = statement.where(Doctor.department_id == department_id)
    if normalized_specialty:
        escaped_specialty = normalized_specialty.replace("%", r"\%").replace("_", r"\_")
        statement = statement.where(
            Doctor.specialty.ilike(f"%{escaped_specialty}%", escape="\\")
        )

    try:
        results = db.execute(statement.order_by(Doctor.display_name)).all()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Doctor information is unavailable."},
        ) from exc

    return [
        DoctorResponse(
            doctor_id=doctor.doctor_id,
            department_id=doctor.department_id,
            department_name=department_name,
            display_name=doctor.display_name,
            specialty=doctor.specialty,
            profile_summary=doctor.profile_summary,
            room_number=doctor.room_number,
            floor_number=doctor.floor_number,
            building_name=doctor.building_name,
            wing=doctor.wing,
            location_description=doctor.location_description,
        )
        for doctor, department_name in results
    ]


def _to_doctor_location(doctor: Doctor, department_name: str) -> DoctorLocationResponse:
    return DoctorLocationResponse(
        doctor_id=doctor.doctor_id,
        display_name=doctor.display_name,
        specialty=doctor.specialty,
        department_id=doctor.department_id,
        department_name=department_name,
        room_number=doctor.room_number,
        floor_number=doctor.floor_number,
        building_name=doctor.building_name,
        wing=doctor.wing,
        location_description=doctor.location_description,
    )


@router.get("/doctors/search", response_model=list[DoctorLocationResponse])
def search_doctors(
    q: str = Query(min_length=1, max_length=120),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[DoctorLocationResponse]:
    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_QUERY", "message": "Search query cannot be blank."},
        )
    escaped = cleaned.replace("%", r"\%").replace("_", r"\_")
    pattern = f"%{escaped}%"
    results = db.execute(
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
            or_(
                Doctor.display_name.ilike(pattern, escape="\\"),
                Doctor.specialty.ilike(pattern, escape="\\"),
                Department.name.ilike(pattern, escape="\\"),
            ),
        )
        .order_by(Doctor.display_name)
    ).all()
    return [_to_doctor_location(doctor, dept_name) for doctor, dept_name in results]


@router.get("/doctors/{doctor_id}/location", response_model=DoctorLocationResponse)
def get_doctor_location(
    doctor_id: UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DoctorLocationResponse:
    row = db.execute(
        select(Doctor, Department.name)
        .join(
            Department,
            (Department.department_id == Doctor.department_id)
            & (Department.hospital_id == Doctor.hospital_id),
        )
        .where(
            Doctor.hospital_id == settings.hospital_id,
            Doctor.doctor_id == doctor_id,
            Doctor.is_active.is_(True),
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "DOCTOR_NOT_FOUND", "message": "Doctor was not found."},
        )
    doctor, dept_name = row
    return _to_doctor_location(doctor, dept_name)
