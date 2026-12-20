from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.db import get_db
from app.models import Appointment, Department, Doctor, Patient
from app.schemas import (
    PatientAppointmentHistoryItem,
    PatientProfileResponse,
    PatientRegistrationRequest,
    PatientSearchRequest,
    PatientSummaryResponse,
    PatientUpdateRequest,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/staff/patients", tags=["staff patients"])


def _is_duplicate_patient_identity(exc: IntegrityError) -> bool:
    constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint_name == "uq_patients_duplicate_identity":
        return True
    return (
        "uq_patients_duplicate_identity" in str(exc.orig)
        or (
            "UNIQUE constraint failed: patients.hospital_id, patients.full_name_key, "
            "patients.date_of_birth, patients.mobile_number"
        )
        in str(exc.orig)
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _mask_mobile_number(value: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    return f"••••{digits[-4:]}"


def _patient_summary(patient: Patient) -> PatientSummaryResponse:
    return PatientSummaryResponse(
        patient_id=patient.patient_id,
        full_name=patient.full_name,
        date_of_birth=patient.date_of_birth,
        masked_mobile_number=_mask_mobile_number(patient.mobile_number),
        status=patient.status,
        created_at=_as_utc(patient.created_at),
    )


def _patient_profile(
    db: Session,
    patient: Patient,
    hospital_id: UUID,
) -> PatientProfileResponse:
    history = db.execute(
        select(Appointment, Department.name, Doctor.display_name)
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
            Appointment.patient_id == patient.patient_id,
        )
        .order_by(Appointment.starts_at.desc())
    ).all()
    return PatientProfileResponse(
        patient_id=patient.patient_id,
        full_name=patient.full_name,
        date_of_birth=patient.date_of_birth,
        gender=patient.gender,
        mobile_number=patient.mobile_number,
        email=patient.email,
        address=patient.address,
        emergency_contact_name=patient.emergency_contact_name,
        emergency_contact_mobile=patient.emergency_contact_mobile,
        status=patient.status,
        created_at=_as_utc(patient.created_at),
        appointments=[
            PatientAppointmentHistoryItem(
                appointment_id=appointment.appointment_id,
                department_name=department_name,
                doctor_name=doctor_name,
                starts_at=_as_utc(appointment.starts_at),
                ends_at=_as_utc(appointment.ends_at),
                status=appointment.status,
            )
            for appointment, department_name, doctor_name in history
        ],
    )


@router.post(
    "",
    response_model=PatientProfileResponse,
    status_code=201,
)
def register_patient(
    body: PatientRegistrationRequest,
    context: StaffContext = Depends(require_permission("patients:register")),
    db: Session = Depends(get_db),
) -> PatientProfileResponse:
    hospital_id = context.hospital.hospital_id
    actor_user_id = context.user.user_id
    full_name_key = body.full_name.casefold()
    duplicate = db.scalar(
        select(Patient.patient_id)
        .where(
            Patient.hospital_id == hospital_id,
            Patient.full_name_key == full_name_key,
            Patient.date_of_birth == body.date_of_birth,
            Patient.mobile_number == body.mobile_number,
        )
        .limit(1)
    )
    if duplicate is not None:
        record_audit_event(
            db,
            "patient.registration.duplicate",
            "failure",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            reason_code="POSSIBLE_DUPLICATE_PATIENT",
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "POSSIBLE_DUPLICATE_PATIENT",
                "message": "A patient with these identifying details may already be registered.",
            },
        )

    patient = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=body.full_name,
        full_name_key=full_name_key,
        date_of_birth=body.date_of_birth,
        identity_verification_status="verified",
        gender=body.gender.value,
        mobile_number=body.mobile_number,
        email=str(body.email) if body.email is not None else None,
        address=body.address,
        emergency_contact_name=body.emergency_contact_name,
        emergency_contact_mobile=body.emergency_contact_mobile,
        status="active",
    )
    db.add(patient)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if not _is_duplicate_patient_identity(exc):
            raise
        record_audit_event(
            db,
            "patient.registration.duplicate",
            "failure",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            reason_code="POSSIBLE_DUPLICATE_PATIENT",
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "POSSIBLE_DUPLICATE_PATIENT",
                "message": "A patient with these identifying details may already be registered.",
            },
        ) from exc

    record_audit_event(
        db,
        "patient.registered",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="patient",
        target_id=patient.patient_id,
        details={"status": "active"},
        commit=False,
    )
    db.commit()
    return _patient_profile(db, patient, hospital_id)


@router.post("/search", response_model=list[PatientSummaryResponse])
def search_patients(
    body: PatientSearchRequest,
    context: StaffContext = Depends(require_permission("patients:read")),
    db: Session = Depends(get_db),
) -> list[PatientSummaryResponse]:
    statement = select(Patient).where(Patient.hospital_id == context.hospital.hospital_id)
    search_fields: list[str] = []
    if body.patient_id is not None:
        statement = statement.where(Patient.patient_id == body.patient_id)
        search_fields.append("patient_id")
    if body.name is not None:
        normalized_name = body.name.casefold()
        escaped_name = normalized_name.replace("%", r"\%").replace("_", r"\_")
        statement = statement.where(
            Patient.full_name_key.ilike(f"%{escaped_name}%", escape="\\")
        )
        search_fields.append("name")
    if body.mobile_number is not None:
        statement = statement.where(Patient.mobile_number == body.mobile_number)
        search_fields.append("mobile_number")

    patients = db.scalars(statement.order_by(Patient.full_name).limit(20)).all()
    record_audit_event(
        db,
        "patient.search",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        details={"search_fields": ",".join(search_fields)},
    )
    return [_patient_summary(patient) for patient in patients]


@router.get("/{patient_id}", response_model=PatientProfileResponse)
def get_patient_profile(
    patient_id: UUID,
    context: StaffContext = Depends(require_permission("patients:read")),
    db: Session = Depends(get_db),
) -> PatientProfileResponse:
    patient = db.scalar(
        select(Patient).where(
            Patient.patient_id == patient_id,
            Patient.hospital_id == context.hospital.hospital_id,
        )
    )
    if patient is None:
        record_audit_event(
            db,
            "patient.profile.denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="patient",
            target_id=patient_id,
            reason_code="PATIENT_NOT_FOUND_IN_HOSPITAL",
        )
        raise HTTPException(
            status_code=404,
            detail={"code": "PATIENT_NOT_FOUND", "message": "Patient record was not found."},
        )

    record_audit_event(
        db,
        "patient.profile.viewed",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="patient",
        target_id=patient.patient_id,
    )
    return _patient_profile(db, patient, context.hospital.hospital_id)


@router.patch("/{patient_id}", response_model=PatientProfileResponse)
def update_patient(
    patient_id: UUID,
    body: PatientUpdateRequest,
    context: StaffContext = Depends(require_permission("patients:update")),
    db: Session = Depends(get_db),
) -> PatientProfileResponse:
    patient = db.scalar(
        select(Patient).where(
            Patient.patient_id == patient_id,
            Patient.hospital_id == context.hospital.hospital_id,
        )
    )
    if patient is None:
        record_audit_event(
            db,
            "patient.update.denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="patient",
            target_id=patient_id,
            reason_code="PATIENT_NOT_FOUND_IN_HOSPITAL",
        )
        raise HTTPException(
            status_code=404,
            detail={"code": "PATIENT_NOT_FOUND", "message": "Patient record was not found."},
        )

    changes = body.model_dump(exclude_unset=True)
    changed_fields = [
        field for field, value in changes.items()
        if getattr(patient, field) != (value.value if hasattr(value, "value") else value)
    ]
    if not changed_fields:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PATIENT_CHANGE", "message": "No patient changes were provided."},
        )

    for field in changed_fields:
        value = changes[field]
        if hasattr(value, "value"):
            value = value.value
        setattr(patient, field, value)
    if "full_name" in changed_fields:
        patient.full_name_key = patient.full_name.casefold()

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if not _is_duplicate_patient_identity(exc):
            raise
        record_audit_event(
            db,
            "patient.update.duplicate",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="patient",
            target_id=patient_id,
            reason_code="POSSIBLE_DUPLICATE_PATIENT",
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "POSSIBLE_DUPLICATE_PATIENT",
                "message": "These patient details match another record at this hospital.",
            },
        ) from exc

    record_audit_event(
        db,
        "patient.updated",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="patient",
        target_id=patient.patient_id,
        details={"changed_fields": ",".join(sorted(changed_fields))},
        commit=False,
    )
    db.commit()
    return _patient_profile(db, patient, context.hospital.hospital_id)
