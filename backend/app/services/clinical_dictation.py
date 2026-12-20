"""Authorized doctor voice dictation service: in-memory audio preprocessing, STT, LangGraph extraction, and confirmed draft application."""

from __future__ import annotations

import time
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.clinical.graph import run_clinical_extraction
from app.ai.clinical.schemas import ClinicalExtractionResult
from app.audio.preprocessing import SilentAudioError, preprocess_wav_audio_async
from app.config import Settings
from app.models.clinical import ClinicalNote, Encounter
from app.models.prescription import DictationDraft, MedicationCatalog, Prescription, PrescriptionItem
from app.services.audit import record_audit_event
from app.services.medical_file import assert_doctor_patient_access
from app.services.speech import (
    SpeechCreditsExhaustedError,
    SpeechProvider,
    SpeechProviderError,
    SpeechRateLimitedError,
    SpeechServiceNotConfigured,
)
from app.schemas import AssistantLanguage


def _verify_encounter_for_dictation(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    action: str,
    lock: bool = False,
) -> Encounter:
    stmt = select(Encounter).where(
        Encounter.hospital_id == hospital_id,
        Encounter.encounter_id == encounter_id,
    )
    if lock:
        stmt = stmt.with_for_update()
    enc = db.scalar(stmt)
    if enc is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."},
        )
    if enc.doctor_id != doctor_id:
        record_audit_event(
            db,
            "authorization.denied",
            "denied",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="encounter",
            target_id=encounter_id,
            reason_code="doctor_mismatch",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."},
        )
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=enc.patient_id,
        actor_user_id=actor_user_id,
        action=action,
    )
    if enc.status == "cancelled":
        raise HTTPException(
            status_code=409,
            detail={"code": "ENCOUNTER_CANCELLED", "message": "Cancelled encounters cannot accept dictation."},
        )
    return enc


async def transcribe_doctor_audio(
    db: Session,
    *,
    settings: Settings,
    speech: SpeechProvider,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    audio_bytes: bytes,
    locale: AssistantLanguage,
) -> dict[str, object]:
    if not settings.clinical_ai_enabled:
        raise HTTPException(
            status_code=503,
            detail={"code": "CLINICAL_AI_DISABLED", "message": "Clinical dictation AI is currently disabled."},
        )
    enc = _verify_encounter_for_dictation(
        db,
        hospital_id=hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_id,
        actor_user_id=actor_user_id,
        action="clinical_dictation_transcribe",
    )
    if not audio_bytes:
        raise HTTPException(
            status_code=422,
            detail={"code": "EMPTY_AUDIO", "message": "The recording was empty. Please try again."},
        )
    if len(audio_bytes) > settings.clinical_max_audio_bytes:
        raise HTTPException(
            status_code=413,
            detail={"code": "AUDIO_TOO_LARGE", "message": "Clinical recording exceeds maximum allowed size."},
        )

    started = time.perf_counter()
    try:
        preprocessed = await preprocess_wav_audio_async(audio_bytes, settings)
    except SilentAudioError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "EMPTY_AUDIO", "message": "No clear speech was detected. Please try again."},
        ) from exc

    duration_sec = getattr(preprocessed, "duration_seconds", None)
    if isinstance(duration_sec, (int, float)) and duration_sec > settings.clinical_max_audio_seconds:
        raise HTTPException(
            status_code=413,
            detail={"code": "AUDIO_TOO_LARGE", "message": "Clinical recording exceeds maximum allowed duration."},
        )

    try:
        transcript = await speech.transcribe(preprocessed.wav_bytes, locale)
    except SpeechServiceNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_PROVIDER_NOT_CONFIGURED", "message": "Speech recognition is not configured."},
        ) from exc
    except SpeechCreditsExhaustedError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_PROVIDER_CREDITS_EXHAUSTED", "message": "Speech recognition credits exhausted."},
        ) from exc
    except SpeechRateLimitedError as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "VOICE_PROVIDER_RATE_LIMITED", "message": "Speech recognition rate limit exceeded."},
        ) from exc
    except SpeechProviderError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "VOICE_PROVIDER_ERROR", "message": "Speech recognition failed. You may enter text manually."},
        ) from exc

    draft = DictationDraft(
        hospital_id=hospital_id,
        encounter_id=enc.encounter_id,
        doctor_id=doctor_id,
        locale=locale.value,
        raw_transcript=transcript,
        confirmed_transcript=transcript,
        extracted_json={},
        status="transcribed",
        created_by_user_id=actor_user_id,
    )
    db.add(draft)
    db.flush()

    record_audit_event(
        db,
        "clinical.dictation_transcribed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="dictation_draft",
        target_id=draft.dictation_id,
        details={"encounter_id": str(enc.encounter_id), "locale": locale.value, "length": str(len(transcript))},
        commit=False,
    )
    db.commit()
    db.refresh(draft)

    return {
        "dictation_id": str(draft.dictation_id),
        "encounter_id": str(enc.encounter_id),
        "locale": draft.locale,
        "raw_transcript": draft.raw_transcript,
        "confirmed_transcript": draft.confirmed_transcript,
        "status": draft.status,
        "processing_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def extract_dictation_draft(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    encounter_id: UUID,
    dictation_id: UUID | None,
    doctor_id: UUID,
    actor_user_id: UUID,
    confirmed_transcript: str,
    locale: str = "en-IN",
) -> dict[str, object]:
    if not settings.clinical_ai_enabled:
        raise HTTPException(
            status_code=503,
            detail={"code": "CLINICAL_AI_DISABLED", "message": "Clinical dictation AI is currently disabled."},
        )
    enc = _verify_encounter_for_dictation(
        db,
        hospital_id=hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_id,
        actor_user_id=actor_user_id,
        action="clinical_dictation_extract",
    )

    cleaned = confirmed_transcript.strip()
    if not cleaned:
        raise HTTPException(
            status_code=422,
            detail={"code": "TRANSCRIPT_EMPTY", "message": "Confirmed transcript cannot be empty."},
        )

    if dictation_id is not None:
        draft = db.scalar(
            select(DictationDraft)
            .where(
                DictationDraft.hospital_id == hospital_id,
                DictationDraft.encounter_id == enc.encounter_id,
                DictationDraft.dictation_id == dictation_id,
            )
            .with_for_update()
        )
        if draft is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "DICTATION_NOT_FOUND", "message": "Dictation draft was not found."},
            )
        if draft.doctor_id != doctor_id:
            raise HTTPException(
                status_code=403,
                detail={"code": "DICTATION_ACCESS_DENIED", "message": "You do not own this dictation draft."},
            )
    else:
        draft = DictationDraft(
            hospital_id=hospital_id,
            encounter_id=enc.encounter_id,
            doctor_id=doctor_id,
            locale=locale,
            raw_transcript=cleaned,
            confirmed_transcript=cleaned,
            extracted_json={},
            status="transcribed",
            created_by_user_id=actor_user_id,
        )
        db.add(draft)
        db.flush()

    extraction = run_clinical_extraction(cleaned)
    draft.confirmed_transcript = cleaned
    draft.locale = locale
    draft.extracted_json = extraction.model_dump(mode="json")
    draft.status = "extracted"

    record_audit_event(
        db,
        "clinical.dictation_extracted",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="dictation_draft",
        target_id=draft.dictation_id,
        details={
            "encounter_id": str(enc.encounter_id),
            "medication_count": str(len(extraction.medications)),
            "uncertain_count": str(len(extraction.uncertain_fields)),
        },
        commit=False,
    )
    db.commit()
    db.refresh(draft)

    return {
        "dictation_id": str(draft.dictation_id),
        "encounter_id": str(enc.encounter_id),
        "status": draft.status,
        "confirmed_transcript": draft.confirmed_transcript,
        "extraction": draft.extracted_json,
    }


def _match_catalog_medication(
    db: Session,
    *,
    hospital_id: UUID,
    medication_name: str,
) -> MedicationCatalog | None:
    needle = medication_name.strip().lower()
    if not needle:
        return None
    rows = db.scalars(
        select(MedicationCatalog).where(
            MedicationCatalog.hospital_id == hospital_id,
            MedicationCatalog.is_active.is_(True),
        )
    ).all()
    for item in rows:
        if item.generic_name.strip().lower() == needle:
            return item
        if any(b.strip().lower() == needle for b in (item.brand_names or [])):
            return item
    return None


def _generate_rx_reference(db: Session, hospital_id: UUID) -> str:
    import secrets

    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(10):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        ref = f"SV-RX-{code}"
        exists = db.scalar(
            select(Prescription.prescription_id).where(
                Prescription.hospital_id == hospital_id,
                Prescription.prescription_reference == ref,
            )
        )
        if exists is None:
            return ref
    raise HTTPException(status_code=500, detail={"code": "RX_REF_ERROR", "message": "Unable to allocate prescription reference."})


def apply_dictation_draft(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    dictation_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    accepted_fields: list[str],
    create_prescription_draft: bool = True,
) -> dict[str, object]:
    enc = _verify_encounter_for_dictation(
        db,
        hospital_id=hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_id,
        actor_user_id=actor_user_id,
        action="clinical_dictation_apply",
        lock=True,
    )
    if enc.status in {"finalized", "amended"}:
        raise HTTPException(
            status_code=409,
            detail={"code": "ENCOUNTER_FINALIZED", "message": "Finalized consultations cannot be overwritten by dictation."},
        )

    draft = db.scalar(
        select(DictationDraft)
        .where(
            DictationDraft.hospital_id == hospital_id,
            DictationDraft.encounter_id == enc.encounter_id,
            DictationDraft.dictation_id == dictation_id,
        )
        .with_for_update()
    )
    if draft is None:
        raise HTTPException(status_code=404, detail={"code": "DICTATION_NOT_FOUND", "message": "Dictation draft was not found."})
    if draft.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "DICTATION_ACCESS_DENIED", "message": "You do not own this dictation draft."})

    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == enc.encounter_id).with_for_update())
    if note is None:
        raise HTTPException(status_code=404, detail={"code": "NOTE_NOT_FOUND", "message": "Clinical note was not found."})

    extraction = ClinicalExtractionResult.model_validate(draft.extracted_json)
    accepted = set(accepted_fields)
    provenance = dict(note.finding_provenance or {})
    applied_fields: list[str] = []

    if "chief_complaint" in accepted and extraction.chief_complaint:
        note.chief_complaint = extraction.chief_complaint
        provenance["chief_complaint"] = "doctor_dictation"
        applied_fields.append("chief_complaint")
    if "presenting_history" in accepted and extraction.presenting_history:
        note.presenting_history = extraction.presenting_history
        provenance["presenting_history"] = "doctor_dictation"
        applied_fields.append("presenting_history")
    if "past_medical_history" in accepted and extraction.past_medical_history:
        note.past_medical_history = extraction.past_medical_history
        provenance["past_medical_history"] = "doctor_dictation"
        applied_fields.append("past_medical_history")
    if "examination_findings" in accepted and extraction.examination_findings:
        note.examination_findings = "; ".join(extraction.examination_findings)
        provenance["examination_findings"] = "doctor_dictation"
        applied_fields.append("examination_findings")
    if "assessment" in accepted and extraction.clinician_assessment:
        note.assessment = extraction.clinician_assessment
        provenance["assessment"] = "doctor_dictation"
        applied_fields.append("assessment")
    if "diagnosis" in accepted and extraction.clinician_stated_diagnosis:
        note.diagnosis = extraction.clinician_stated_diagnosis
        provenance["diagnosis"] = "doctor_dictation"
        applied_fields.append("diagnosis")
    if "management_plan" in accepted and extraction.management_plan:
        note.management_plan = "; ".join(extraction.management_plan)
        provenance["management_plan"] = "doctor_dictation"
        applied_fields.append("management_plan")
    if "patient_instructions" in accepted and extraction.patient_instructions:
        note.patient_instructions = "; ".join(extraction.patient_instructions)
        provenance["patient_instructions"] = "doctor_dictation"
        applied_fields.append("patient_instructions")

    note.finding_provenance = provenance
    if applied_fields:
        note.version += 1
        enc.record_version += 1
        note.updated_by_user_id = actor_user_id

    prescription_id: str | None = None
    if create_prescription_draft and "medications" in accepted and extraction.medications:
        rx = db.scalar(
            select(Prescription)
            .where(
                Prescription.hospital_id == hospital_id,
                Prescription.encounter_id == enc.encounter_id,
                Prescription.status.in_(["draft", "awaiting_review"]),
            )
            .with_for_update()
        )
        if rx is None:
            rx = Prescription(
                hospital_id=hospital_id,
                patient_id=enc.patient_id,
                encounter_id=enc.encounter_id,
                appointment_id=enc.appointment_id,
                doctor_id=doctor_id,
                prescription_reference=_generate_rx_reference(db, hospital_id),
                status="draft",
                current_version=1,
                record_version=1,
                created_by_user_id=actor_user_id,
            )
            db.add(rx)
            db.flush()

        existing_count = len(
            db.scalars(select(PrescriptionItem.item_id).where(PrescriptionItem.prescription_id == rx.prescription_id)).all()
        )
        for idx, med in enumerate(extraction.medications):
            catalog_match = _match_catalog_medication(db, hospital_id=hospital_id, medication_name=med.medication_name)
            db.add(
                PrescriptionItem(
                    hospital_id=hospital_id,
                    prescription_id=rx.prescription_id,
                    medication_catalog_id=catalog_match.catalog_id if catalog_match else None,
                    medication_name=med.medication_name,
                    generic_name=catalog_match.generic_name if catalog_match else None,
                    formulation=med.formulation,
                    strength=med.strength,
                    strength_unit=med.strength_unit,
                    dose=med.dose,
                    dose_unit=med.dose_unit,
                    route=med.route,
                    frequency=med.frequency,
                    timing=med.timing,
                    duration=med.duration,
                    duration_unit=med.duration_unit,
                    quantity=med.quantity,
                    quantity_unit=med.quantity_unit,
                    as_needed=med.as_needed,
                    max_limit=med.max_limit,
                    patient_instructions=med.instructions,
                    original_dictated_text=med.evidence_text,
                    source_provenance="doctor_dictation",
                    is_unverified_medication=catalog_match is None,
                    uncertain_flags=list(med.uncertain_fields),
                    clinician_confirmed=False,
                    sort_order=existing_count + idx,
                )
            )
        rx.record_version += 1
        prescription_id = str(rx.prescription_id)
        applied_fields.append("medications")

    draft.status = "applied"
    record_audit_event(
        db,
        "clinical.dictation_applied",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="dictation_draft",
        target_id=draft.dictation_id,
        details={"encounter_id": str(enc.encounter_id), "applied_fields": ",".join(applied_fields)},
        commit=False,
    )
    db.commit()
    db.refresh(enc)
    db.refresh(note)

    return {
        "dictation_id": str(draft.dictation_id),
        "encounter_id": str(enc.encounter_id),
        "record_version": enc.record_version,
        "applied_fields": applied_fields,
        "prescription_id": prescription_id,
        "status": draft.status,
    }
