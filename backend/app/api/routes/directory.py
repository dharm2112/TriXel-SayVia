from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Department, Doctor
from app.schemas import DepartmentResponse, DoctorResponse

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
        )
        for doctor, department_name in results
    ]
