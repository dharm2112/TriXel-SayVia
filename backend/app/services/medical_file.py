"""Verified hospital-scoped patient medical file, MRN generation, and safe identity reconciliation."""

from __future__ import annotations

from datetime import date, datetime, timezone
import secrets
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentNotificationPreference,
    ClinicalNote,
    ClinicalNoteVersion,
    Department,
    Doctor,
    Encounter,
    FollowUp,
    Patient,
    PatientAllergy,
    PatientCondition,
    PatientMedicationHistory,
    PatientReconciliationEvent,
    PatientVital,
    PharmacyDispense,
    PharmacyDispenseItem,
    PharmacyOrder,
    PharmacyOrderItem,
    Prescription,
    PrescriptionItem,
    QueueEntry,
)
from app.services.audit import record_audit_event

_MRN_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_canonical_patient_id(db: Session, *, hospital_id: UUID, patient_id: UUID) -> UUID:
    """Follow reconciled_into_patient_id chain (max 3 hops) to the canonical patient file."""
    current = patient_id
    for _ in range(3):
        next_id = db.scalar(
            select(Patient.reconciled_into_patient_id).where(
                Patient.hospital_id == hospital_id,
                Patient.patient_id == current,
            )
        )
        if next_id is None:
            return current
        current = next_id
    return current


def ensure_patient_mrn(db: Session, *, patient: Patient) -> str:
    if patient.medical_record_number:
        return patient.medical_record_number
    for _ in range(10):
        candidate = "SV-P-" + "".join(secrets.choice(_MRN_ALPHABET) for _ in range(6))
        exists = db.scalar(
            select(Patient.patient_id).where(
                Patient.hospital_id == patient.hospital_id,
                Patient.medical_record_number == candidate,
            )
        )
        if exists is None:
            patient.medical_record_number = candidate
            db.flush()
            return candidate
    raise HTTPException(status_code=500, detail={"code": "MRN_GENERATION_FAILED", "message": "Could not generate MRN."})


def search_reconciliation_candidates(
    db: Session,
    *,
    hospital_id: UUID,
    source_patient_id: UUID,
) -> list[dict[str, object]]:
    """Find potential duplicate verified patients for manual staff review (never auto-merged)."""
    src = db.scalar(
        select(Patient).where(
            Patient.hospital_id == hospital_id,
            Patient.patient_id == source_patient_id,
        )
    )
    if src is None:
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Patient was not found."})

    last4 = src.mobile_number[-4:] if src.mobile_number and len(src.mobile_number) >= 4 else ""
    first_token = src.full_name_key.split(" ")[0] if src.full_name_key else ""
    conditions = [Patient.mobile_number == src.mobile_number]
    if last4:
        conditions.append(Patient.mobile_number.like(f"%{last4}"))
    if first_token:
        conditions.append(Patient.full_name_key.like(f"{first_token}%"))

    candidates = db.scalars(
        select(Patient)
        .where(
            Patient.hospital_id == hospital_id,
            Patient.patient_id != source_patient_id,
            Patient.status == "active",
            Patient.reconciled_into_patient_id.is_(None),
            or_(*conditions),
        )
        .order_by(Patient.created_at.desc())
        .limit(15)
    ).all()

    return [
        {
            "patient_id": str(c.patient_id),
            "medical_record_number": c.medical_record_number,
            "full_name": c.full_name,
            "date_of_birth": c.date_of_birth.isoformat() if c.date_of_birth else None,
            "reported_age_years": c.reported_age_years,
            "mobile_number": c.mobile_number,
            "identity_verification_status": c.identity_verification_status,
            "same_mobile": c.mobile_number == src.mobile_number,
            "same_name": c.full_name_key == src.full_name_key,
        }
        for c in candidates
    ]


def verify_new_patient_identity(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    actor_user_id: UUID,
    date_of_birth: date | None = None,
) -> Patient:
    patient = db.scalar(
        select(Patient)
        .where(
            Patient.hospital_id == hospital_id,
            Patient.patient_id == patient_id,
        )
        .with_for_update()
    )
    if patient is None:
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Patient was not found."})
    if patient.reconciled_into_patient_id is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "PATIENT_ALREADY_RECONCILED", "message": "Patient record was already linked to another file."},
        )

    now = datetime.now(timezone.utc)
    if date_of_birth is not None:
        patient.date_of_birth = date_of_birth
    patient.identity_verification_status = "verified"
    patient.verified_by_user_id = actor_user_id
    patient.verified_at = now
    mrn = ensure_patient_mrn(db, patient=patient)

    db.add(
        PatientReconciliationEvent(
            hospital_id=hospital_id,
            source_patient_id=patient.patient_id,
            target_patient_id=patient.patient_id,
            action="verified_new",
            reason="Staff verified patient identity",
            performed_by_user_id=actor_user_id,
        )
    )
    record_audit_event(
        db,
        "patient.identity_verified",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="patient",
        target_id=patient.patient_id,
        details={"medical_record_number": mrn},
        commit=False,
    )
    db.commit()
    db.refresh(patient)
    return patient


def link_provisional_to_existing_patient(
    db: Session,
    *,
    hospital_id: UUID,
    source_patient_id: UUID,
    target_patient_id: UUID,
    actor_user_id: UUID,
    reason: str | None = None,
) -> Patient:
    """Safely link a provisional voice registration to an existing canonical verified patient."""
    if source_patient_id == target_patient_id:
        raise HTTPException(status_code=422, detail={"code": "SAME_PATIENT", "message": "Source and target patient must differ."})

    # Lock in deterministic UUID order to prevent deadlocks
    ordered = sorted([source_patient_id, target_patient_id], key=str)
    locked = db.scalars(
        select(Patient)
        .where(Patient.hospital_id == hospital_id, Patient.patient_id.in_(ordered))
        .with_for_update()
    ).all()
    by_id = {p.patient_id: p for p in locked}
    source = by_id.get(source_patient_id)
    target = by_id.get(target_patient_id)
    if source is None or target is None:
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Patient record was not found."})
    if source.reconciled_into_patient_id is not None:
        raise HTTPException(status_code=409, detail={"code": "ALREADY_RECONCILED", "message": "Provisional record is already linked."})
    if source.identity_verification_status == "verified":
        raise HTTPException(status_code=409, detail={"code": "SOURCE_ALREADY_VERIFIED", "message": "Cannot overwrite an already verified patient file."})
    if target.status != "active" or target.reconciled_into_patient_id is not None:
        raise HTTPException(status_code=409, detail={"code": "TARGET_INACTIVE", "message": "Target patient file is not active."})
    if target.identity_verification_status != "verified":
        raise HTTPException(
            status_code=409,
            detail={"code": "TARGET_UNVERIFIED", "message": "Target patient identity must be verified before linking."},
        )

    # Prevent automatic merge if both records already hold independent clinical history
    src_has_clinical = (
        db.scalar(select(Encounter.encounter_id).where(Encounter.hospital_id == hospital_id, Encounter.patient_id == source.patient_id).limit(1)) is not None
        or db.scalar(select(Prescription.prescription_id).where(Prescription.hospital_id == hospital_id, Prescription.patient_id == source.patient_id).limit(1)) is not None
    )
    tgt_has_clinical = (
        db.scalar(select(Encounter.encounter_id).where(Encounter.hospital_id == hospital_id, Encounter.patient_id == target.patient_id).limit(1)) is not None
        or db.scalar(select(Prescription.prescription_id).where(Prescription.hospital_id == hospital_id, Prescription.patient_id == target.patient_id).limit(1)) is not None
    )
    if src_has_clinical and tgt_has_clinical:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "CLINICAL_HISTORY_REQUIRES_REVIEW",
                "message": "Both records contain independent clinical history and require dedicated clinical review before merging.",
            },
        )

    # Check appointment overlap conflicts on target patient before re-pointing
    src_appts = db.scalars(
        select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.patient_id == source.patient_id,
            Appointment.status.in_(("scheduled", "confirmed")),
        )
    ).all()
    for appt in src_appts:
        conflict = db.scalar(
            select(Appointment.appointment_id)
            .where(
                Appointment.hospital_id == hospital_id,
                Appointment.patient_id == target.patient_id,
                Appointment.status.in_(("scheduled", "confirmed")),
                Appointment.starts_at < appt.ends_at,
                Appointment.ends_at > appt.starts_at,
            )
            .limit(1)
        )
        if conflict is not None:
            raise HTTPException(
                status_code=409,
                detail={"code": "APPOINTMENT_CONFLICT", "message": "Target patient already has an overlapping active appointment."},
            )

    mrn = ensure_patient_mrn(db, patient=target)
    db.execute(
        update(Appointment)
        .where(Appointment.hospital_id == hospital_id, Appointment.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(QueueEntry)
        .where(QueueEntry.hospital_id == hospital_id, QueueEntry.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(AppointmentNotificationPreference)
        .where(AppointmentNotificationPreference.hospital_id == hospital_id, AppointmentNotificationPreference.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(Encounter)
        .where(Encounter.hospital_id == hospital_id, Encounter.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(Prescription)
        .where(Prescription.hospital_id == hospital_id, Prescription.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(FollowUp)
        .where(FollowUp.hospital_id == hospital_id, FollowUp.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(PatientAllergy)
        .where(PatientAllergy.hospital_id == hospital_id, PatientAllergy.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(PatientCondition)
        .where(PatientCondition.hospital_id == hospital_id, PatientCondition.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(PatientMedicationHistory)
        .where(PatientMedicationHistory.hospital_id == hospital_id, PatientMedicationHistory.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )
    db.execute(
        update(PatientVital)
        .where(PatientVital.hospital_id == hospital_id, PatientVital.patient_id == source.patient_id)
        .values(patient_id=target.patient_id)
    )

    source.reconciled_into_patient_id = target.patient_id
    source.status = "inactive"
    db.add(
        PatientReconciliationEvent(
            hospital_id=hospital_id,
            source_patient_id=source.patient_id,
            target_patient_id=target.patient_id,
            action="linked_existing",
            reason=reason or "Linked provisional voice registration to canonical patient",
            performed_by_user_id=actor_user_id,
        )
    )
    record_audit_event(
        db,
        "patient.reconciled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="patient",
        target_id=target.patient_id,
        details={"source_patient_id": str(source.patient_id), "medical_record_number": mrn},
        commit=False,
    )
    db.commit()
    db.refresh(target)
    return target


def assert_doctor_patient_access(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    patient_id: UUID,
    actor_user_id: UUID,
    action: str = "clinical.read",
) -> UUID:
    """Verify doctor-patient treatment relationship (appointment or encounter) in this hospital."""
    canonical_id = resolve_canonical_patient_id(db, hospital_id=hospital_id, patient_id=patient_id)
    has_appt = db.scalar(
        select(Appointment.appointment_id)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.doctor_id == doctor_id,
            Appointment.patient_id == canonical_id,
        )
        .limit(1)
    )
    has_enc = db.scalar(
        select(Encounter.encounter_id)
        .where(
            Encounter.hospital_id == hospital_id,
            Encounter.doctor_id == doctor_id,
            Encounter.patient_id == canonical_id,
        )
        .limit(1)
    )
    if has_appt is None and has_enc is None:
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="patient",
            target_id=canonical_id,
            reason_code="DOCTOR_PATIENT_RELATIONSHIP_REQUIRED",
            details={"action": action},
            commit=True,
        )
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CLINICAL_ACCESS_DENIED",
                "message": "You do not have an authorized treatment relationship with this patient.",
            },
        )
    return canonical_id


def get_patient_medical_file(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    actor_user_id: UUID,
    doctor_id: UUID | None = None,
    department_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, object]:
    """Load the longitudinal hospital-scoped medical file for a patient and audit the view."""
    if doctor_id is not None:
        canonical_id = assert_doctor_patient_access(
            db,
            hospital_id=hospital_id,
            doctor_id=doctor_id,
            patient_id=patient_id,
            actor_user_id=actor_user_id,
            action="medical_file.view",
        )
    else:
        canonical_id = resolve_canonical_patient_id(db, hospital_id=hospital_id, patient_id=patient_id)
    patient = db.scalar(
        select(Patient).where(
            Patient.hospital_id == hospital_id,
            Patient.patient_id == canonical_id,
        )
    )
    if patient is None:
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Patient was not found."})

    enc_stmt = (
        select(Encounter, Doctor.display_name, Department.name, ClinicalNote)
        .join(Doctor, (Doctor.hospital_id == Encounter.hospital_id) & (Doctor.doctor_id == Encounter.doctor_id))
        .join(Department, (Department.hospital_id == Encounter.hospital_id) & (Department.department_id == Encounter.department_id))
        .outerjoin(ClinicalNote, ClinicalNote.encounter_id == Encounter.encounter_id)
        .where(
            Encounter.hospital_id == hospital_id,
            Encounter.patient_id == canonical_id,
        )
    )
    if department_id is not None:
        enc_stmt = enc_stmt.where(Encounter.department_id == department_id)

    enc_rows = db.execute(enc_stmt.order_by(Encounter.started_at.desc()).offset(offset).limit(limit)).all()
    encounter_ids = [e.encounter_id for e, _, _, _ in enc_rows]

    versions_by_enc: dict[UUID, list[ClinicalNoteVersion]] = {}
    if encounter_ids:
        for v in db.scalars(
            select(ClinicalNoteVersion)
            .where(ClinicalNoteVersion.hospital_id == hospital_id, ClinicalNoteVersion.encounter_id.in_(encounter_ids))
            .order_by(ClinicalNoteVersion.version_number.desc())
        ).all():
            versions_by_enc.setdefault(v.encounter_id, []).append(v)

    allergies = db.scalars(
        select(PatientAllergy)
        .where(PatientAllergy.hospital_id == hospital_id, PatientAllergy.patient_id == canonical_id)
        .order_by(PatientAllergy.created_at.desc())
    ).all()
    conditions = db.scalars(
        select(PatientCondition)
        .where(PatientCondition.hospital_id == hospital_id, PatientCondition.patient_id == canonical_id)
        .order_by(PatientCondition.created_at.desc())
    ).all()
    medications = db.scalars(
        select(PatientMedicationHistory)
        .where(PatientMedicationHistory.hospital_id == hospital_id, PatientMedicationHistory.patient_id == canonical_id)
        .order_by(PatientMedicationHistory.created_at.desc())
    ).all()
    vitals = db.scalars(
        select(PatientVital)
        .where(PatientVital.hospital_id == hospital_id, PatientVital.patient_id == canonical_id)
        .order_by(PatientVital.recorded_at.desc())
        .limit(20)
    ).all()
    follow_ups = db.scalars(
        select(FollowUp)
        .where(FollowUp.hospital_id == hospital_id, FollowUp.patient_id == canonical_id)
        .order_by(FollowUp.created_at.desc())
        .limit(20)
    ).all()

    prior_completed = (
        db.scalar(
            select(func.count())
            .select_from(Encounter)
            .where(
                Encounter.hospital_id == hospital_id,
                Encounter.patient_id == canonical_id,
                Encounter.status.in_(("finalized", "amended")),
            )
        )
        or 0
    )

    record_audit_event(
        db,
        "medical_file.viewed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="patient",
        target_id=canonical_id,
        commit=True,
    )

    return {
        "patient": {
            "patient_id": str(patient.patient_id),
            "medical_record_number": patient.medical_record_number,
            "full_name": patient.full_name,
            "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
            "reported_age_years": patient.reported_age_years,
            "gender": patient.gender,
            "mobile_number": patient.mobile_number,
            "identity_verification_status": patient.identity_verification_status,
            "is_returning_patient": prior_completed > 0,
            "prior_completed_visits": int(prior_completed),
        },
        "allergies": [
            {
                "allergy_id": str(a.allergy_id),
                "substance": a.substance,
                "reaction": a.reaction,
                "severity": a.severity,
                "verification_status": a.verification_status,
                "created_at": _as_utc(a.created_at).isoformat(),
            }
            for a in allergies
        ],
        "conditions": [
            {
                "condition_id": str(c.condition_id),
                "name": c.name,
                "clinical_status": c.clinical_status,
                "verification_status": c.verification_status,
                "created_at": _as_utc(c.created_at).isoformat(),
            }
            for c in conditions
        ],
        "medications": [
            {
                "medication_id": str(m.medication_id),
                "medication_name": m.medication_name,
                "dosage_text": m.dosage_text,
                "status": m.status,
                "verification_status": m.verification_status,
                "created_at": _as_utc(m.created_at).isoformat(),
            }
            for m in medications
        ],
        "vitals": [
            {
                "vital_id": str(v.vital_id),
                "encounter_id": str(v.encounter_id) if v.encounter_id else None,
                "systolic_bp_mmhg": v.systolic_bp_mmhg,
                "diastolic_bp_mmhg": v.diastolic_bp_mmhg,
                "heart_rate_bpm": v.heart_rate_bpm,
                "temperature_c": v.temperature_c,
                "spo2_percent": v.spo2_percent,
                "respiratory_rate_bpm": v.respiratory_rate_bpm,
                "height_cm": v.height_cm,
                "weight_kg": v.weight_kg,
                "bmi_kg_m2": v.bmi_kg_m2,
                "provenance": v.provenance,
                "recorded_at": _as_utc(v.recorded_at).isoformat(),
            }
            for v in vitals
        ],
        "encounters": [
            {
                "encounter_id": str(enc.encounter_id),
                "appointment_id": str(enc.appointment_id) if enc.appointment_id else None,
                "doctor_name": doc_name,
                "department_name": dept_name,
                "encounter_type": enc.encounter_type,
                "status": enc.status,
                "started_at": _as_utc(enc.started_at).isoformat(),
                "completed_at": _as_utc(enc.completed_at).isoformat() if enc.completed_at else None,
                "record_version": enc.record_version,
                "note": {
                    "chief_complaint": note.chief_complaint,
                    "presenting_history": note.presenting_history,
                    "past_medical_history": note.past_medical_history,
                    "examination_findings": note.examination_findings,
                    "assessment": note.assessment,
                    "diagnosis": note.diagnosis,
                    "management_plan": note.management_plan,
                    "patient_instructions": note.patient_instructions,
                    "is_finalized": note.is_finalized,
                    "version": note.version,
                }
                if note
                else None,
                "versions": [
                    {
                        "version_number": ver.version_number,
                        "amendment_reason": ver.amendment_reason,
                        "created_at": _as_utc(ver.created_at).isoformat(),
                    }
                    for ver in versions_by_enc.get(enc.encounter_id, [])
                ],
            }
            for enc, doc_name, dept_name, note in enc_rows
        ],
        "follow_ups": [
            {
                "follow_up_id": str(f.follow_up_id),
                "encounter_id": str(f.encounter_id),
                "recommended": f.recommended,
                "suggested_date": f.suggested_date.isoformat() if f.suggested_date else None,
                "interval_label": f.interval_label,
                "reason": f.reason,
                "patient_instructions": f.patient_instructions,
                "status": f.status,
            }
            for f in follow_ups
        ],
        "prescriptions": [
            {
                "prescription_id": str(rx.prescription_id),
                "prescription_reference": rx.prescription_reference,
                "encounter_id": str(rx.encounter_id),
                "status": rx.status,
                "current_version": rx.current_version,
                "approved_at": _as_utc(rx.approved_at).isoformat() if rx.approved_at else None,
                "created_at": _as_utc(rx.created_at).isoformat(),
                "items": [
                    {
                        "medication_name": item.medication_name,
                        "strength": item.strength,
                        "strength_unit": item.strength_unit,
                        "dose": item.dose,
                        "dose_unit": item.dose_unit,
                        "frequency": item.frequency,
                        "duration": item.duration,
                        "duration_unit": item.duration_unit,
                        "as_needed": item.as_needed,
                        "patient_instructions": item.patient_instructions,
                    }
                    for item in db.scalars(
                        select(PrescriptionItem)
                        .where(PrescriptionItem.prescription_id == rx.prescription_id)
                        .order_by(PrescriptionItem.sort_order.asc())
                    ).all()
                ],
            }
            for rx in db.scalars(
                select(Prescription)
                .where(
                    Prescription.hospital_id == hospital_id,
                    Prescription.patient_id == canonical_id,
                )
                .order_by(Prescription.created_at.desc())
            ).all()
        ],
        "dispense_history": [
            {
                "dispense_id": str(disp.dispense_id),
                "receipt_reference": disp.receipt_reference,
                "pharmacy_reference": order.pharmacy_reference,
                "handover_timestamp": _as_utc(disp.handover_timestamp).isoformat(),
                "status": order.fulfillment_status,
                "items": [
                    {
                        "medication_name": oi.medication_name,
                        "supplied_quantity": str(di.supplied_quantity),
                        "quantity_unit": di.quantity_unit,
                    }
                    for di, oi in db.execute(
                        select(PharmacyDispenseItem, PharmacyOrderItem)
                        .join(PharmacyOrderItem, PharmacyOrderItem.pharmacy_order_item_id == PharmacyDispenseItem.pharmacy_order_item_id)
                        .where(PharmacyDispenseItem.dispense_id == disp.dispense_id)
                    ).all()
                ],
            }
            for disp, order in db.execute(
                select(PharmacyDispense, PharmacyOrder)
                .join(PharmacyOrder, PharmacyOrder.pharmacy_order_id == PharmacyDispense.pharmacy_order_id)
                .where(
                    PharmacyOrder.hospital_id == hospital_id,
                    PharmacyOrder.patient_id == canonical_id,
                )
                .order_by(PharmacyDispense.handover_timestamp.desc())
                .limit(20)
            ).all()
        ],
    }
