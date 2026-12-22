"""Consultation/encounter lifecycle, clinical draft autosave, vitals, finalization, and amendments."""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    ClinicalNote,
    ClinicalNoteVersion,
    Department,
    Doctor,
    Encounter,
    FollowUp,
    Hospital,
    Patient,
    PatientAllergy,
    PatientCondition,
    PatientMedicationHistory,
    PatientVital,
    Prescription,
    QueueEntry,
)
from app.services.audit import record_audit_event
from app.services.medical_file import ensure_patient_mrn, resolve_canonical_patient_id
from app.services.queue import (
    _doctor_median_consult_minutes,
    get_hospital_local_date,
    get_public_queue_snapshot,
    get_queue_control,
    update_queue_entry_status,
)
from app.services.ws_queue import queue_ws_manager


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_doctor_dashboard_summary(
    db: Session,
    *,
    hospital_id: UUID,
    doctor: Doctor,
    department: Department,
    hospital: Hospital,
    queue_date: date | None = None,
) -> dict[str, object]:
    target_date = queue_date or get_hospital_local_date(db, hospital_id)
    rows = db.execute(
        select(QueueEntry, Patient.full_name, Patient.medical_record_number, Patient.identity_verification_status, Appointment.starts_at)
        .join(Patient, (Patient.hospital_id == QueueEntry.hospital_id) & (Patient.patient_id == QueueEntry.patient_id))
        .outerjoin(Appointment, Appointment.appointment_id == QueueEntry.appointment_id)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.doctor_id == doctor.doctor_id,
            QueueEntry.queue_date == target_date,
        )
        .order_by(QueueEntry.queue_order.asc(), QueueEntry.token_sequence.asc())
    ).all()

    total = len(rows)
    scheduled = sum(1 for e, *_ in rows if e.status == "scheduled")
    waiting = sum(1 for e, *_ in rows if e.status in {"checked_in", "waiting"})
    called = sum(1 for e, *_ in rows if e.status == "called")
    serving = sum(1 for e, *_ in rows if e.status == "serving")
    completed = sum(1 for e, *_ in rows if e.status == "completed")
    missed = sum(1 for e, *_ in rows if e.status in {"no_show", "skipped"})

    ctrl = get_queue_control(db, hospital_id=hospital_id, doctor_id=doctor.doctor_id, queue_date=target_date)
    avg_consult = round(_doctor_median_consult_minutes(db, hospital_id=hospital_id, doctor_id=doctor.doctor_id), 1)

    active_encounter = db.scalar(
        select(Encounter)
        .where(
            Encounter.hospital_id == hospital_id,
            Encounter.doctor_id == doctor.doctor_id,
            Encounter.status.in_(("in_progress", "draft", "awaiting_review")),
        )
        .order_by(Encounter.started_at.desc())
        .limit(1)
    )
    upcoming_follow_ups = db.execute(
        select(FollowUp, Patient.full_name, Patient.medical_record_number)
        .join(Patient, (Patient.hospital_id == FollowUp.hospital_id) & (Patient.patient_id == FollowUp.patient_id))
        .where(
            FollowUp.hospital_id == hospital_id,
            FollowUp.doctor_id == doctor.doctor_id,
            FollowUp.status == "pending",
        )
        .order_by(FollowUp.suggested_date.asc(), FollowUp.created_at.desc())
        .limit(10)
    ).all()

    recent_encounters = db.execute(
        select(Encounter, Patient.full_name, Patient.medical_record_number)
        .join(Patient, (Patient.hospital_id == Encounter.hospital_id) & (Patient.patient_id == Encounter.patient_id))
        .where(
            Encounter.hospital_id == hospital_id,
            Encounter.doctor_id == doctor.doctor_id,
            Encounter.status.in_(("finalized", "amended")),
        )
        .order_by(Encounter.completed_at.desc())
        .limit(8)
    ).all()

    return {
        "doctor": {
            "doctor_id": str(doctor.doctor_id),
            "display_name": doctor.display_name,
            "specialty": doctor.specialty,
            "department_name": department.name,
            "hospital_name": hospital.name,
        },
        "queue_date": target_date.isoformat(),
        "stats": {
            "total_appointments": total,
            "scheduled": scheduled,
            "waiting": waiting,
            "called": called,
            "serving": serving,
            "completed": completed,
            "missed": missed,
            "avg_consult_minutes": avg_consult,
            "is_paused": bool(ctrl.is_paused) if ctrl else False,
            "delay_minutes": int(ctrl.delay_minutes) if ctrl else 0,
        },
        "active_encounter_id": str(active_encounter.encounter_id) if active_encounter else None,
        "queue": [
            {
                "queue_entry_id": str(e.queue_entry_id),
                "appointment_id": str(e.appointment_id) if e.appointment_id else None,
                "patient_id": str(e.patient_id),
                "medical_record_number": mrn,
                "patient_name": p_name,
                "identity_verification_status": ver_status,
                "token_number": e.token_number,
                "status": e.status,
                "starts_at": _as_utc(starts_at).isoformat() if starts_at else None,
            }
            for e, p_name, mrn, ver_status, starts_at in rows
        ],
        "upcoming_follow_ups": [
            {
                "follow_up_id": str(fu.follow_up_id),
                "patient_id": str(fu.patient_id),
                "patient_name": p_name,
                "medical_record_number": mrn,
                "suggested_date": fu.suggested_date.isoformat() if fu.suggested_date else None,
                "interval_label": fu.interval_label,
                "reason": fu.reason,
                "status": fu.status,
            }
            for fu, p_name, mrn in upcoming_follow_ups
        ],
        "recent_consultations": [
            {
                "encounter_id": str(enc.encounter_id),
                "patient_id": str(enc.patient_id),
                "patient_name": p_name,
                "medical_record_number": mrn,
                "status": enc.status,
                "completed_at": _as_utc(enc.completed_at).isoformat() if enc.completed_at else None,
            }
            for enc, p_name, mrn in recent_encounters
        ],
    }


async def start_or_resume_encounter(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    department_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID,
    encounter_type: str = "new_consultation",
    emergency_override: bool = False,
    override_reason: str | None = None,
) -> Encounter:
    """Atomically start or idempotently resume a clinical encounter and mark queue serving."""
    appt = db.scalar(
        select(Appointment)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
        .with_for_update()
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."})
    if appt.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "DOCTOR_OWNERSHIP_REQUIRED", "message": "This appointment belongs to another doctor."})
    if appt.status in {"cancelled", "no_show"}:
        raise HTTPException(status_code=409, detail={"code": "APPOINTMENT_CLOSED", "message": "Cannot start consultation for a cancelled or no-show appointment."})

    existing = db.scalar(
        select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.appointment_id == appointment_id,
        )
    )
    if existing is not None:
        return existing

    canonical_patient_id = resolve_canonical_patient_id(db, hospital_id=hospital_id, patient_id=appt.patient_id)
    patient = db.scalar(
        select(Patient).where(Patient.hospital_id == hospital_id, Patient.patient_id == canonical_patient_id)
    )
    if patient is None or patient.status != "active":
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Active canonical patient file was not found."})

    if patient.identity_verification_status != "verified":
        if not emergency_override:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "PATIENT_IDENTITY_UNVERIFIED",
                    "message": "Patient identity must be verified or reconciled before starting a routine consultation.",
                },
            )
        if not (override_reason and override_reason.strip()):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "EMERGENCY_OVERRIDE_REASON_REQUIRED",
                    "message": "An explicit clinical reason is required for emergency unverified-identity override.",
                },
            )
        record_audit_event(
            db,
            "encounter.emergency_identity_override",
            "success",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="patient",
            target_id=canonical_patient_id,
            details={"appointment_id": str(appointment_id), "reason": override_reason.strip()},
            commit=False,
        )

    ensure_patient_mrn(db, patient=patient)

    queue_entry = db.scalar(
        select(QueueEntry)
        .where(QueueEntry.hospital_id == hospital_id, QueueEntry.appointment_id == appointment_id)
        .with_for_update()
    )
    if queue_entry is not None and queue_entry.status != "serving":
        if queue_entry.status == "scheduled":
            raise HTTPException(
                status_code=409,
                detail={"code": "CHECKIN_REQUIRED", "message": "Patient must be checked in before starting consultation."},
            )
        update_queue_entry_status(
            db,
            hospital_id=hospital_id,
            queue_entry_id=queue_entry.queue_entry_id,
            new_status="serving",
        )

    enc = Encounter(
        hospital_id=hospital_id,
        patient_id=canonical_patient_id,
        appointment_id=appointment_id,
        doctor_id=doctor_id,
        department_id=department_id,
        encounter_type=encounter_type,
        status="in_progress",
        created_by_user_id=actor_user_id,
        record_version=1,
    )
    db.add(enc)
    db.flush()

    note = ClinicalNote(
        hospital_id=hospital_id,
        encounter_id=enc.encounter_id,
        finding_provenance={},
        is_finalized=False,
        version=1,
        updated_by_user_id=actor_user_id,
    )
    db.add(note)
    record_audit_event(
        db,
        "encounter.started",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        details={"appointment_id": str(appointment_id)},
        commit=False,
    )
    from app.services.billing_pricing import emit_billing_ws_event, record_consultation_charges_for_appointment

    created_charges = record_consultation_charges_for_appointment(
        db,
        hospital_id=hospital_id,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        encounter_id=enc.encounter_id,
        is_followup=(encounter_type == "follow_up"),
        commit=False,
    )
    db.commit()
    for ch in created_charges:
        emit_billing_ws_event(
            hospital_id,
            "billing.charge_created",
            {"charge_id": str(ch.charge_id), "patient_id": str(ch.patient_id), "net_amount": str(ch.net_amount)},
            appointment_id=appointment_id,
        )
    db.refresh(enc)

    if queue_entry is not None:
        try:
            snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=queue_entry.queue_date, doctor_id=doctor_id)
            await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=doctor_id, appointment_id=appointment_id)
        except Exception:
            pass
    return enc


def get_encounter_detail(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    enc = db.scalar(
        select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.encounter_id == encounter_id,
        )
    )
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
    if enc.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})

    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == enc.encounter_id))
    versions = db.scalars(
        select(ClinicalNoteVersion)
        .where(ClinicalNoteVersion.encounter_id == enc.encounter_id)
        .order_by(ClinicalNoteVersion.version_number.desc())
    ).all()
    q_entry = (
        db.scalar(select(QueueEntry).where(QueueEntry.hospital_id == hospital_id, QueueEntry.appointment_id == enc.appointment_id))
        if enc.appointment_id
        else None
    )
    follow_up = db.scalar(select(FollowUp).where(FollowUp.encounter_id == enc.encounter_id))
    vitals = db.scalars(
        select(PatientVital)
        .where(PatientVital.hospital_id == hospital_id, PatientVital.encounter_id == enc.encounter_id)
        .order_by(PatientVital.recorded_at.desc())
    ).all()

    record_audit_event(
        db,
        "encounter.viewed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        commit=True,
    )

    return {
        "encounter_id": str(enc.encounter_id),
        "patient_id": str(enc.patient_id),
        "appointment_id": str(enc.appointment_id) if enc.appointment_id else None,
        "doctor_id": str(enc.doctor_id),
        "department_id": str(enc.department_id),
        "encounter_type": enc.encounter_type,
        "status": enc.status,
        "started_at": _as_utc(enc.started_at).isoformat(),
        "completed_at": _as_utc(enc.completed_at).isoformat() if enc.completed_at else None,
        "record_version": enc.record_version,
        "token_number": q_entry.token_number if q_entry else None,
        "queue_status": q_entry.status if q_entry else None,
        "note": {
            "chief_complaint": note.chief_complaint if note else None,
            "presenting_history": note.presenting_history if note else None,
            "past_medical_history": note.past_medical_history if note else None,
            "examination_findings": note.examination_findings if note else None,
            "assessment": note.assessment if note else None,
            "diagnosis": note.diagnosis if note else None,
            "management_plan": note.management_plan if note else None,
            "patient_instructions": note.patient_instructions if note else None,
            "finding_provenance": note.finding_provenance if note else {},
            "is_finalized": note.is_finalized if note else False,
            "version": note.version if note else 1,
            "updated_at": _as_utc(note.updated_at).isoformat() if note else None,
        },
        "versions": [
            {
                "version_number": v.version_number,
                "snapshot_json": v.snapshot_json,
                "amendment_reason": v.amendment_reason,
                "created_at": _as_utc(v.created_at).isoformat(),
            }
            for v in versions
        ],
        "vitals": [
            {
                "vital_id": str(vt.vital_id),
                "systolic_bp_mmhg": vt.systolic_bp_mmhg,
                "diastolic_bp_mmhg": vt.diastolic_bp_mmhg,
                "heart_rate_bpm": vt.heart_rate_bpm,
                "temperature_c": vt.temperature_c,
                "spo2_percent": vt.spo2_percent,
                "respiratory_rate_bpm": vt.respiratory_rate_bpm,
                "height_cm": vt.height_cm,
                "weight_kg": vt.weight_kg,
                "bmi_kg_m2": vt.bmi_kg_m2,
                "recorded_at": _as_utc(vt.recorded_at).isoformat(),
            }
            for vt in vitals
        ],
        "follow_up": {
            "follow_up_id": str(follow_up.follow_up_id),
            "recommended": follow_up.recommended,
            "suggested_date": follow_up.suggested_date.isoformat() if follow_up.suggested_date else None,
            "interval_label": follow_up.interval_label,
            "reason": follow_up.reason,
            "patient_instructions": follow_up.patient_instructions,
            "status": follow_up.status,
        }
        if follow_up
        else None,
    }


def save_clinical_draft(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    expected_version: int,
    fields: dict[str, object],
) -> dict[str, object]:
    enc = db.scalar(
        select(Encounter)
        .where(Encounter.hospital_id == hospital_id, Encounter.encounter_id == encounter_id)
        .with_for_update()
    )
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
    if enc.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})
    if enc.status in {"finalized", "amended", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "ENCOUNTER_FINALIZED", "message": "Finalized clinical records cannot be overwritten. Use an amendment."})
    if enc.record_version != expected_version:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "VERSION_CONFLICT",
                "message": "This clinical draft was updated in another session. Reload before saving.",
                "current_version": enc.record_version,
            },
        )

    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == enc.encounter_id).with_for_update())
    if note is None:
        note = ClinicalNote(hospital_id=hospital_id, encounter_id=enc.encounter_id, finding_provenance={}, version=1)
        db.add(note)

    for key in (
        "chief_complaint",
        "presenting_history",
        "past_medical_history",
        "examination_findings",
        "assessment",
        "diagnosis",
        "management_plan",
        "patient_instructions",
    ):
        if key in fields:
            setattr(note, key, fields[key])
    if "finding_provenance" in fields and isinstance(fields["finding_provenance"], dict):
        note.finding_provenance = fields["finding_provenance"]

    note.updated_by_user_id = actor_user_id
    note.version += 1
    enc.status = "draft"
    enc.record_version += 1

    record_audit_event(
        db,
        "encounter.draft_saved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        details={"record_version": enc.record_version},
        commit=False,
    )
    db.commit()
    db.refresh(enc)
    db.refresh(note)
    return {
        "encounter_id": str(enc.encounter_id),
        "record_version": enc.record_version,
        "status": enc.status,
        "updated_at": _as_utc(note.updated_at).isoformat(),
    }


def record_patient_vitals(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    payload: dict[str, object],
) -> PatientVital:
    enc = db.scalar(select(Encounter).where(Encounter.hospital_id == hospital_id, Encounter.encounter_id == encounter_id))
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
    if enc.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})

    height_cm = payload.get("height_cm")
    weight_kg = payload.get("weight_kg")
    bmi: float | None = None
    if isinstance(height_cm, (int, float)) and isinstance(weight_kg, (int, float)) and height_cm > 0:
        h_m = float(height_cm) / 100.0
        bmi = round(float(weight_kg) / (h_m * h_m), 1)

    vt = PatientVital(
        hospital_id=hospital_id,
        patient_id=enc.patient_id,
        encounter_id=enc.encounter_id,
        systolic_bp_mmhg=payload.get("systolic_bp_mmhg"),  # type: ignore[arg-type]
        diastolic_bp_mmhg=payload.get("diastolic_bp_mmhg"),  # type: ignore[arg-type]
        heart_rate_bpm=payload.get("heart_rate_bpm"),  # type: ignore[arg-type]
        temperature_c=payload.get("temperature_c"),  # type: ignore[arg-type]
        spo2_percent=payload.get("spo2_percent"),  # type: ignore[arg-type]
        respiratory_rate_bpm=payload.get("respiratory_rate_bpm"),  # type: ignore[arg-type]
        height_cm=height_cm,  # type: ignore[arg-type]
        weight_kg=weight_kg,  # type: ignore[arg-type]
        bmi_kg_m2=bmi,
        provenance=str(payload.get("provenance") or "clinician_confirmed"),
        recorded_by_user_id=actor_user_id,
    )
    db.add(vt)
    record_audit_event(
        db,
        "patient.vitals_recorded",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        commit=False,
    )
    db.commit()
    db.refresh(vt)
    return vt


async def finalize_encounter(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    expected_version: int,
    confirm: bool,
    follow_up: dict[str, object] | None = None,
) -> dict[str, object]:
    if not confirm:
        raise HTTPException(status_code=422, detail={"code": "CONFIRMATION_REQUIRED", "message": "Explicit confirmation is required to finalize consultation."})

    enc = db.scalar(
        select(Encounter)
        .where(Encounter.hospital_id == hospital_id, Encounter.encounter_id == encounter_id)
        .with_for_update()
    )
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
    if enc.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})
    if enc.status in {"finalized", "amended"}:
        raise HTTPException(status_code=409, detail={"code": "ALREADY_FINALIZED", "message": "Consultation is already finalized."})
    if enc.record_version != expected_version:
        raise HTTPException(
            status_code=409,
            detail={"code": "VERSION_CONFLICT", "message": "Encounter was modified in another session.", "current_version": enc.record_version},
        )

    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == enc.encounter_id).with_for_update())
    if note is None:
        raise HTTPException(status_code=404, detail={"code": "NOTE_NOT_FOUND", "message": "Clinical note was not found."})

    pending_rx = db.scalar(
        select(Prescription.prescription_id).where(
            Prescription.hospital_id == hospital_id,
            Prescription.encounter_id == enc.encounter_id,
            Prescription.status.in_(["draft", "awaiting_review"]),
        )
    )
    if pending_rx is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DRAFT_PRESCRIPTION_UNAPPROVED",
                "message": "Approve or cancel the draft prescription before finalizing this consultation.",
            },
        )

    now = datetime.now(timezone.utc)
    snapshot = {
        "chief_complaint": note.chief_complaint,
        "presenting_history": note.presenting_history,
        "past_medical_history": note.past_medical_history,
        "examination_findings": note.examination_findings,
        "assessment": note.assessment,
        "diagnosis": note.diagnosis,
        "management_plan": note.management_plan,
        "patient_instructions": note.patient_instructions,
        "finding_provenance": note.finding_provenance,
    }
    db.add(
        ClinicalNoteVersion(
            hospital_id=hospital_id,
            encounter_id=enc.encounter_id,
            version_number=1,
            snapshot_json=snapshot,
            amendment_reason=None,
            author_user_id=actor_user_id,
        )
    )
    note.is_finalized = True
    enc.status = "finalized"
    enc.completed_at = now
    enc.finalized_by_user_id = actor_user_id
    enc.record_version += 1

    if follow_up and follow_up.get("recommended"):
        db.add(
            FollowUp(
                hospital_id=hospital_id,
                encounter_id=enc.encounter_id,
                patient_id=enc.patient_id,
                doctor_id=enc.doctor_id,
                department_id=enc.department_id,
                recommended=True,
                suggested_date=follow_up.get("suggested_date"),  # type: ignore[arg-type]
                interval_label=follow_up.get("interval_label"),  # type: ignore[arg-type]
                reason=follow_up.get("reason"),  # type: ignore[arg-type]
                patient_instructions=follow_up.get("patient_instructions"),  # type: ignore[arg-type]
                status="pending",
            )
        )

    q_entry = None
    if enc.appointment_id is not None:
        q_entry = db.scalar(
            select(QueueEntry)
            .where(QueueEntry.hospital_id == hospital_id, QueueEntry.appointment_id == enc.appointment_id)
            .with_for_update()
        )
        if q_entry is not None and q_entry.status != "completed":
            update_queue_entry_status(
                db,
                hospital_id=hospital_id,
                queue_entry_id=q_entry.queue_entry_id,
                new_status="completed",
                allow_with_active_encounter=True,
            )

    record_audit_event(
        db,
        "encounter.finalized",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        commit=False,
    )
    db.commit()

    if q_entry is not None:
        try:
            snap = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_entry.queue_date, doctor_id=doctor_id)
            await queue_ws_manager.broadcast(hospital_id, snap, doctor_id=doctor_id, appointment_id=enc.appointment_id)
        except Exception:
            pass

    return {
        "encounter_id": str(enc.encounter_id),
        "status": enc.status,
        "completed_at": _as_utc(now).isoformat(),
        "record_version": enc.record_version,
    }


def amend_finalized_encounter(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    amendment_reason: str,
    fields: dict[str, object],
) -> dict[str, object]:
    reason = amendment_reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail={"code": "AMENDMENT_REASON_REQUIRED", "message": "An amendment reason is required."})

    enc = db.scalar(
        select(Encounter)
        .where(Encounter.hospital_id == hospital_id, Encounter.encounter_id == encounter_id)
        .with_for_update()
    )
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
    if enc.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})
    if enc.status not in {"finalized", "amended"}:
        raise HTTPException(status_code=409, detail={"code": "ENCOUNTER_NOT_FINALIZED", "message": "Only finalized encounters can be amended."})

    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == enc.encounter_id).with_for_update())
    if note is None:
        raise HTTPException(status_code=404, detail={"code": "NOTE_NOT_FOUND", "message": "Clinical note was not found."})

    pending_rx = db.scalar(
        select(Prescription.prescription_id).where(
            Prescription.hospital_id == hospital_id,
            Prescription.encounter_id == enc.encounter_id,
            Prescription.status.in_(["draft", "awaiting_review"]),
        )
    )
    if pending_rx is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DRAFT_PRESCRIPTION_UNAPPROVED",
                "message": "Approve or cancel the draft prescription before finalizing this consultation.",
            },
        )

    latest_ver = (
        db.scalar(
            select(ClinicalNoteVersion.version_number)
            .where(ClinicalNoteVersion.encounter_id == enc.encounter_id)
            .order_by(ClinicalNoteVersion.version_number.desc())
            .limit(1)
        )
        or 1
    )
    next_ver = latest_ver + 1

    for key in (
        "chief_complaint",
        "presenting_history",
        "past_medical_history",
        "examination_findings",
        "assessment",
        "diagnosis",
        "management_plan",
        "patient_instructions",
    ):
        if key in fields:
            setattr(note, key, fields[key])

    snapshot = {
        "chief_complaint": note.chief_complaint,
        "presenting_history": note.presenting_history,
        "past_medical_history": note.past_medical_history,
        "examination_findings": note.examination_findings,
        "assessment": note.assessment,
        "diagnosis": note.diagnosis,
        "management_plan": note.management_plan,
        "patient_instructions": note.patient_instructions,
        "finding_provenance": note.finding_provenance,
    }
    db.add(
        ClinicalNoteVersion(
            hospital_id=hospital_id,
            encounter_id=enc.encounter_id,
            version_number=next_ver,
            snapshot_json=snapshot,
            amendment_reason=reason,
            author_user_id=actor_user_id,
        )
    )
    note.version = next_ver
    note.updated_by_user_id = actor_user_id
    enc.status = "amended"
    enc.record_version += 1

    record_audit_event(
        db,
        "encounter.amended",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="encounter",
        target_id=enc.encounter_id,
        details={"version_number": next_ver, "reason": reason},
        commit=False,
    )
    db.commit()
    return {"encounter_id": str(enc.encounter_id), "status": enc.status, "version_number": next_ver}
