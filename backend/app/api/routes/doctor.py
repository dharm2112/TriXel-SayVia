"""Phase 3 routes: doctor identity mapping, patient reconciliation, doctor dashboard/queue, medical file, and encounters."""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import DoctorContext, StaffContext, require_doctor_context, require_permission
from app.auth.permissions import StaffRole
from app.db import get_db
from app.models import (
    Doctor,
    DoctorStaffAssignment,
    Encounter,
    FollowUp,
    HospitalMembership,
    Patient,
    PatientAllergy,
    PatientCondition,
    PatientMedicationHistory,
    QueueEntry,
    StaffUser,
)
from app.services.audit import record_audit_event
from app.services.encounters import (
    amend_finalized_encounter,
    finalize_encounter,
    get_doctor_dashboard_summary,
    get_encounter_detail,
    record_patient_vitals,
    save_clinical_draft,
    start_or_resume_encounter,
)
from app.services.medical_file import (
    assert_doctor_patient_access,
    get_patient_medical_file,
    link_provisional_to_existing_patient,
    search_reconciliation_candidates,
    verify_new_patient_identity,
)
from app.services.queue import (
    call_next_patient,
    get_hospital_local_date,
    get_or_create_queue_control,
    get_public_queue_snapshot,
    update_queue_entry_status,
)
from app.services.ws_queue import queue_ws_manager

router = APIRouter(tags=["doctor workspace"])


class DoctorAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    doctor_id: UUID


class VerifyPatientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date_of_birth: date | None = None


class LinkPatientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_patient_id: UUID
    reason: str | None = Field(default=None, max_length=400)


class ClinicalDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    chief_complaint: str | None = None
    presenting_history: str | None = None
    past_medical_history: str | None = None
    examination_findings: str | None = None
    assessment: str | None = None
    diagnosis: str | None = None
    management_plan: str | None = None
    patient_instructions: str | None = None
    finding_provenance: dict[str, object] | None = None


class VitalsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    systolic_bp_mmhg: int | None = Field(default=None, ge=40, le=300)
    diastolic_bp_mmhg: int | None = Field(default=None, ge=20, le=200)
    heart_rate_bpm: int | None = Field(default=None, ge=20, le=260)
    temperature_c: float | None = Field(default=None, ge=30.0, le=45.0)
    spo2_percent: int | None = Field(default=None, ge=40, le=100)
    respiratory_rate_bpm: int | None = Field(default=None, ge=5, le=80)
    height_cm: float | None = Field(default=None, ge=30.0, le=260.0)
    weight_kg: float | None = Field(default=None, ge=0.5, le=400.0)
    provenance: str = Field(default="clinician_confirmed", pattern="^(patient_reported|clinician_confirmed)$")


class AllergyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: UUID | None = None
    substance: str = Field(min_length=1, max_length=160)
    reaction: str | None = Field(default=None, max_length=240)
    severity: str | None = Field(default=None, max_length=32)
    verification_status: str = Field(
        default="clinician_confirmed",
        pattern="^(unknown|not_assessed|patient_reported|clinician_confirmed|explicit_negative)$",
    )


class ConditionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    clinical_status: str = Field(default="active", max_length=32)
    verification_status: str = Field(
        default="clinician_confirmed",
        pattern="^(unknown|not_assessed|patient_reported|clinician_confirmed|explicit_negative)$",
    )


class MedicationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: UUID | None = None
    medication_name: str = Field(min_length=1, max_length=200)
    dosage_text: str | None = Field(default=None, max_length=160)
    status: str = Field(default="active", max_length=24)
    verification_status: str = Field(
        default="patient_reported",
        pattern="^(unknown|not_assessed|patient_reported|clinician_confirmed|explicit_negative)$",
    )


class FollowUpInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommended: bool = True
    suggested_date: date | None = None
    interval_label: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=400)
    patient_instructions: str | None = None


class FinalizeEncounterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    confirm: bool
    follow_up: FollowUpInput | None = None


class AmendEncounterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amendment_reason: str = Field(min_length=3, max_length=400)
    chief_complaint: str | None = None
    presenting_history: str | None = None
    past_medical_history: str | None = None
    examination_findings: str | None = None
    assessment: str | None = None
    diagnosis: str | None = None
    management_plan: str | None = None
    patient_instructions: str | None = None


class DoctorQueuePauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queue_date: date | None = None
    pause_reason: str | None = Field(default=None, max_length=240)


class DoctorQueueDelayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queue_date: date | None = None
    delay_minutes: int = Field(ge=0, le=240)


class DoctorQueueStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(pattern="^(waiting|skipped|no_show)$")


# ---------------------------------------------------------------------------
# Staff Admin: Doctor Identity Mapping & Patient Reconciliation
# ---------------------------------------------------------------------------


@router.get("/staff/doctor-assignments")
def list_doctor_assignments(
    context: StaffContext = Depends(require_permission("staff:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.execute(
        select(DoctorStaffAssignment, StaffUser.email, StaffUser.display_name, Doctor.display_name)
        .join(StaffUser, StaffUser.user_id == DoctorStaffAssignment.user_id)
        .join(Doctor, (Doctor.hospital_id == DoctorStaffAssignment.hospital_id) & (Doctor.doctor_id == DoctorStaffAssignment.doctor_id))
        .where(DoctorStaffAssignment.hospital_id == context.hospital.hospital_id)
    ).all()
    return [
        {
            "assignment_id": str(a.assignment_id),
            "user_id": str(a.user_id),
            "staff_email": email,
            "staff_name": s_name,
            "doctor_id": str(a.doctor_id),
            "doctor_name": d_name,
            "is_active": a.is_active,
        }
        for a, email, s_name, d_name in rows
    ]


@router.post("/staff/doctor-assignments")
def assign_doctor_to_staff_user(
    body: DoctorAssignmentRequest,
    context: StaffContext = Depends(require_permission("staff:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == body.user_id,
            HospitalMembership.is_active.is_(True),
        )
    )
    if membership is None or membership.role != StaffRole.DOCTOR.value:
        raise HTTPException(status_code=422, detail={"code": "DOCTOR_MEMBERSHIP_REQUIRED", "message": "User must have an active doctor membership in this hospital."})

    doctor = db.scalar(
        select(Doctor).where(Doctor.hospital_id == hospital_id, Doctor.doctor_id == body.doctor_id, Doctor.is_active.is_(True))
    )
    if doctor is None:
        raise HTTPException(status_code=404, detail={"code": "DOCTOR_NOT_FOUND", "message": "Active doctor record was not found."})

    existing = db.scalar(
        select(DoctorStaffAssignment).where(
            DoctorStaffAssignment.hospital_id == hospital_id,
            DoctorStaffAssignment.user_id == body.user_id,
        )
    )
    if existing is not None:
        existing.doctor_id = body.doctor_id
        existing.is_active = True
        existing.assigned_by_user_id = context.user.user_id
        assignment = existing
    else:
        assignment = DoctorStaffAssignment(
            hospital_id=hospital_id,
            user_id=body.user_id,
            doctor_id=body.doctor_id,
            is_active=True,
            assigned_by_user_id=context.user.user_id,
        )
        db.add(assignment)

    record_audit_event(
        db,
        "doctor.assignment_updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=body.doctor_id,
        details={"user_id": str(body.user_id)},
        commit=False,
    )
    db.commit()
    return {"assignment_id": str(assignment.assignment_id), "user_id": str(body.user_id), "doctor_id": str(body.doctor_id)}


@router.get("/staff/patients/{patient_id}/reconciliation-candidates")
def get_reconciliation_candidates(
    patient_id: UUID,
    context: StaffContext = Depends(require_permission("patients:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return search_reconciliation_candidates(
        db,
        hospital_id=context.hospital.hospital_id,
        source_patient_id=patient_id,
    )


@router.post("/staff/patients/{patient_id}/verify")
def verify_patient_record(
    patient_id: UUID,
    body: VerifyPatientRequest | None = None,
    context: StaffContext = Depends(require_permission("patients:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    p = verify_new_patient_identity(
        db,
        hospital_id=context.hospital.hospital_id,
        patient_id=patient_id,
        actor_user_id=context.user.user_id,
        date_of_birth=body.date_of_birth if body else None,
    )
    return {
        "patient_id": str(p.patient_id),
        "medical_record_number": p.medical_record_number,
        "identity_verification_status": p.identity_verification_status,
    }


@router.post("/staff/patients/{patient_id}/link")
def link_patient_record(
    patient_id: UUID,
    body: LinkPatientRequest,
    context: StaffContext = Depends(require_permission("patients:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    target = link_provisional_to_existing_patient(
        db,
        hospital_id=context.hospital.hospital_id,
        source_patient_id=patient_id,
        target_patient_id=body.target_patient_id,
        actor_user_id=context.user.user_id,
        reason=body.reason,
    )
    return {
        "canonical_patient_id": str(target.patient_id),
        "medical_record_number": target.medical_record_number,
        "identity_verification_status": target.identity_verification_status,
    }


# ---------------------------------------------------------------------------
# Doctor Workspace: Dashboard, Live Queue, Medical File, Encounters
# ---------------------------------------------------------------------------


@router.get("/doctor/dashboard")
def doctor_dashboard(
    response: Response,
    queue_date: date | None = Query(default=None, alias="date"),
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_doctor_dashboard_summary(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        doctor=doctor_ctx.doctor,
        department=doctor_ctx.department,
        hospital=doctor_ctx.staff.hospital,
        queue_date=queue_date,
    )


@router.post("/doctor/queue/call-next")
async def doctor_call_next(
    response: Response,
    queue_date: date | None = Query(default=None),
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    entry = call_next_patient(
        db,
        hospital_id=hospital_id,
        queue_date=queue_date,
        doctor_id=doctor_ctx.doctor.doctor_id,
    )
    if entry is None:
        raise HTTPException(status_code=404, detail={"code": "NO_WAITING_PATIENTS", "message": "No waiting patients in your queue."})
    record_audit_event(
        db,
        "doctor.queue_called_next",
        "success",
        hospital_id=hospital_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        target_type="queue_entry",
        target_id=entry.queue_entry_id,
        details={"token_number": entry.token_number},
        commit=False,
    )
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date, doctor_id=entry.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=entry.doctor_id, appointment_id=entry.appointment_id)
    return {"queue_entry_id": str(entry.queue_entry_id), "token_number": entry.token_number, "status": entry.status}


@router.post("/doctor/queue/{queue_entry_id}/recall")
async def doctor_recall_patient(
    queue_entry_id: UUID,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    entry = db.scalar(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_entry_id == queue_entry_id,
            QueueEntry.doctor_id == doctor_ctx.doctor.doctor_id,
        )
        .with_for_update()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."})
    if entry.status != "called":
        raise HTTPException(status_code=409, detail={"code": "INVALID_QUEUE_TRANSITION", "message": "Only a called patient can be recalled."})
    entry.called_at = datetime.now(timezone.utc)
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date, doctor_id=entry.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=entry.doctor_id, appointment_id=entry.appointment_id)
    return {"queue_entry_id": str(entry.queue_entry_id), "token_number": entry.token_number, "status": entry.status}


@router.patch("/doctor/queue/{queue_entry_id}")
async def doctor_update_queue_status(
    queue_entry_id: UUID,
    body: DoctorQueueStatusRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    existing = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_entry_id == queue_entry_id,
            QueueEntry.doctor_id == doctor_ctx.doctor.doctor_id,
        )
    )
    if existing is None:
        raise HTTPException(status_code=404, detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."})
    entry = update_queue_entry_status(db, hospital_id=hospital_id, queue_entry_id=queue_entry_id, new_status=body.status)
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date, doctor_id=entry.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=entry.doctor_id, appointment_id=entry.appointment_id)
    return {"queue_entry_id": str(entry.queue_entry_id), "status": entry.status}


@router.post("/doctor/queue/pause")
async def doctor_pause_queue(
    body: DoctorQueuePauseRequest,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=doctor_ctx.doctor.doctor_id, queue_date=q_date)
    ctrl.is_paused = True
    ctrl.pause_reason = body.pause_reason
    ctrl.updated_by_user_id = doctor_ctx.staff.user.user_id
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=doctor_ctx.doctor.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=doctor_ctx.doctor.doctor_id)
    return {"is_paused": True, "pause_reason": ctrl.pause_reason}


@router.post("/doctor/queue/resume")
async def doctor_resume_queue(
    body: DoctorQueuePauseRequest,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    from app.services.notifications import evaluate_near_turn_notifications_for_queue

    hospital_id = doctor_ctx.staff.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=doctor_ctx.doctor.doctor_id, queue_date=q_date)
    ctrl.is_paused = False
    ctrl.pause_reason = None
    ctrl.updated_by_user_id = doctor_ctx.staff.user.user_id
    evaluate_near_turn_notifications_for_queue(db, hospital_id=hospital_id, doctor_id=doctor_ctx.doctor.doctor_id, queue_date=q_date)
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=doctor_ctx.doctor.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=doctor_ctx.doctor.doctor_id)
    return {"is_paused": False}


@router.post("/doctor/queue/delay")
async def doctor_delay_queue(
    body: DoctorQueueDelayRequest,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=doctor_ctx.doctor.doctor_id, queue_date=q_date)
    ctrl.delay_minutes = body.delay_minutes
    ctrl.updated_by_user_id = doctor_ctx.staff.user.user_id
    db.commit()
    snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=doctor_ctx.doctor.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=doctor_ctx.doctor.doctor_id)
    return {"delay_minutes": ctrl.delay_minutes}


@router.get("/doctor/patients/{patient_id}/medical-file")
def doctor_get_medical_file(
    patient_id: UUID,
    response: Response,
    department_id: UUID | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_patient_medical_file(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        patient_id=patient_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        department_id=department_id,
        limit=limit,
        offset=offset,
    )


def _validate_clinical_write_encounter(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    patient_id: UUID,
    encounter_id: UUID | None,
) -> None:
    if encounter_id is None:
        return
    enc = db.scalar(
        select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.encounter_id == encounter_id,
            Encounter.doctor_id == doctor_id,
            Encounter.patient_id == patient_id,
        )
    )
    if enc is None:
        raise HTTPException(
            status_code=403,
            detail={"code": "ENCOUNTER_MISMATCH", "message": "Encounter does not belong to this patient and doctor."},
        )


@router.post("/doctor/patients/{patient_id}/allergies", status_code=201)
def doctor_add_allergy(
    patient_id: UUID,
    body: AllergyCreateRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    canonical = assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=patient_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        action="allergy.write",
    )
    _validate_clinical_write_encounter(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
    )
    item = PatientAllergy(
        hospital_id=hospital_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
        substance=body.substance.strip(),
        reaction=body.reaction,
        severity=body.severity,
        verification_status=body.verification_status,
        recorded_by_user_id=doctor_ctx.staff.user.user_id,
    )
    db.add(item)
    db.commit()
    return {"allergy_id": str(item.allergy_id), "substance": item.substance, "verification_status": item.verification_status}


@router.post("/doctor/patients/{patient_id}/conditions", status_code=201)
def doctor_add_condition(
    patient_id: UUID,
    body: ConditionCreateRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    canonical = assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=patient_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        action="condition.write",
    )
    _validate_clinical_write_encounter(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
    )
    item = PatientCondition(
        hospital_id=hospital_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
        name=body.name.strip(),
        clinical_status=body.clinical_status,
        verification_status=body.verification_status,
        recorded_by_user_id=doctor_ctx.staff.user.user_id,
    )
    db.add(item)
    db.commit()
    return {"condition_id": str(item.condition_id), "name": item.name}


@router.post("/doctor/patients/{patient_id}/medications", status_code=201)
def doctor_add_medication(
    patient_id: UUID,
    body: MedicationCreateRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hospital_id = doctor_ctx.staff.hospital.hospital_id
    canonical = assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=patient_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        action="medication.write",
    )
    _validate_clinical_write_encounter(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
    )
    item = PatientMedicationHistory(
        hospital_id=hospital_id,
        patient_id=canonical,
        encounter_id=body.encounter_id,
        medication_name=body.medication_name.strip(),
        dosage_text=body.dosage_text,
        status=body.status,
        verification_status=body.verification_status,
        recorded_by_user_id=doctor_ctx.staff.user.user_id,
    )
    db.add(item)
    db.commit()
    return {"medication_id": str(item.medication_id), "medication_name": item.medication_name}


class StartConsultationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emergency_override: bool = False
    override_reason: str | None = Field(default=None, max_length=400)


@router.post("/doctor/appointments/{appointment_id}/start")
async def doctor_start_consultation(
    appointment_id: UUID,
    response: Response,
    body: StartConsultationRequest | None = None,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    enc = await start_or_resume_encounter(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        department_id=doctor_ctx.department.department_id,
        appointment_id=appointment_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        emergency_override=body.emergency_override if body else False,
        override_reason=body.override_reason if body else None,
    )
    return {"encounter_id": str(enc.encounter_id), "patient_id": str(enc.patient_id), "status": enc.status}


@router.get("/doctor/encounters/{encounter_id}")
def doctor_get_encounter(
    encounter_id: UUID,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_encounter_detail(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
    )


@router.patch("/doctor/encounters/{encounter_id}/draft")
def doctor_save_draft(
    encounter_id: UUID,
    body: ClinicalDraftRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    fields = body.model_dump(exclude={"expected_version"}, exclude_unset=True)
    return save_clinical_draft(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        expected_version=body.expected_version,
        fields=fields,
    )


@router.post("/doctor/encounters/{encounter_id}/vitals", status_code=201)
def doctor_record_vitals(
    encounter_id: UUID,
    body: VitalsRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    vt = record_patient_vitals(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        payload=body.model_dump(),
    )
    return {"vital_id": str(vt.vital_id), "bmi_kg_m2": vt.bmi_kg_m2, "recorded_at": vt.recorded_at.isoformat()}


@router.post("/doctor/encounters/{encounter_id}/finalize")
async def doctor_finalize_encounter(
    encounter_id: UUID,
    body: FinalizeEncounterRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return await finalize_encounter(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        expected_version=body.expected_version,
        confirm=body.confirm,
        follow_up=body.follow_up.model_dump() if body.follow_up else None,
    )


@router.post("/doctor/encounters/{encounter_id}/amend")
def doctor_amend_encounter(
    encounter_id: UUID,
    body: AmendEncounterRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    fields = body.model_dump(exclude={"amendment_reason"}, exclude_unset=True)
    return amend_finalized_encounter(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        amendment_reason=body.amendment_reason,
        fields=fields,
    )


@router.get("/doctor/follow-ups")
def doctor_list_follow_ups(
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(
        select(FollowUp, Patient.full_name, Patient.medical_record_number)
        .join(Patient, (Patient.hospital_id == FollowUp.hospital_id) & (Patient.patient_id == FollowUp.patient_id))
        .where(
            FollowUp.hospital_id == doctor_ctx.staff.hospital.hospital_id,
            FollowUp.doctor_id == doctor_ctx.doctor.doctor_id,
        )
        .order_by(FollowUp.suggested_date.asc(), FollowUp.created_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "follow_up_id": str(fu.follow_up_id),
            "encounter_id": str(fu.encounter_id),
            "patient_id": str(fu.patient_id),
            "patient_name": p_name,
            "medical_record_number": mrn,
            "suggested_date": fu.suggested_date.isoformat() if fu.suggested_date else None,
            "interval_label": fu.interval_label,
            "reason": fu.reason,
            "patient_instructions": fu.patient_instructions,
            "status": fu.status,
        }
        for fu, p_name, mrn in rows
    ]


@router.get("/doctor/history")
def doctor_list_consultations(
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute(
        select(Encounter, Patient.full_name, Patient.medical_record_number)
        .join(Patient, (Patient.hospital_id == Encounter.hospital_id) & (Patient.patient_id == Encounter.patient_id))
        .where(
            Encounter.hospital_id == doctor_ctx.staff.hospital.hospital_id,
            Encounter.doctor_id == doctor_ctx.doctor.doctor_id,
        )
        .order_by(Encounter.started_at.desc())
        .limit(50)
    ).all()
    return [
        {
            "encounter_id": str(e.encounter_id),
            "patient_id": str(e.patient_id),
            "patient_name": p_name,
            "medical_record_number": mrn,
            "encounter_type": e.encounter_type,
            "status": e.status,
            "started_at": e.started_at.isoformat(),
            "completed_at": e.completed_at.isoformat() if e.completed_at else None,
        }
        for e, p_name, mrn in rows
    ]
