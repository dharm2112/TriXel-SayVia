"""Prescription draft, validation, approval, amendment, cancellation, and medication catalog services."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
import secrets
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.clinical import ClinicalNote, Encounter, PatientAllergy
from app.models import AuditEvent, Department, Doctor, Hospital
from app.models.patient import Patient
from app.models.prescription import (
    MedicationCatalog,
    Prescription,
    PrescriptionItem,
    PrescriptionVersion,
)
from app.services.audit import record_audit_event
from app.services.medical_file import assert_doctor_patient_access


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_rx_reference(db: Session, hospital_id: UUID) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(12):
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
    raise HTTPException(
        status_code=500,
        detail={"code": "RX_REF_ERROR", "message": "Unable to allocate prescription reference."},
    )


def search_medication_catalog(
    db: Session,
    *,
    hospital_id: UUID,
    query: str = "",
    limit: int = 20,
) -> list[dict[str, object]]:
    rows = db.scalars(
        select(MedicationCatalog)
        .where(
            MedicationCatalog.hospital_id == hospital_id,
            MedicationCatalog.is_active.is_(True),
        )
        .order_by(MedicationCatalog.generic_name.asc())
    ).all()
    q = query.strip().lower()
    matched: list[dict[str, object]] = []
    for row in rows:
        if q:
            in_generic = q in row.generic_name.lower()
            in_brands = any(q in b.lower() for b in (row.brand_names or []))
            if not (in_generic or in_brands):
                continue
        matched.append(
            {
                "catalog_id": str(row.catalog_id),
                "generic_name": row.generic_name,
                "brand_names": list(row.brand_names or []),
                "available_formulations": list(row.available_formulations or []),
                "available_strengths": list(row.available_strengths or []),
                "default_unit": row.default_unit,
                "source_provenance": row.source_provenance,
                "catalog_version": row.catalog_version,
            }
        )
        if len(matched) >= limit:
            break
    return matched


def upsert_medication_catalog_item(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    generic_name: str,
    brand_names: list[str],
    available_formulations: list[str],
    available_strengths: list[str],
    default_unit: str = "mg",
) -> dict[str, object]:
    cleaned = generic_name.strip()
    if not cleaned:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MEDICATION_NAME", "message": "Generic medication name is required."},
        )
    existing = db.scalar(
        select(MedicationCatalog).where(
            MedicationCatalog.hospital_id == hospital_id,
            MedicationCatalog.generic_name == cleaned,
        )
    )
    if existing is None:
        item = MedicationCatalog(
            hospital_id=hospital_id,
            generic_name=cleaned,
            brand_names=brand_names,
            available_formulations=available_formulations,
            available_strengths=available_strengths,
            default_unit=default_unit,
            is_active=True,
            source_provenance="hospital_catalog",
            catalog_version=1,
        )
        db.add(item)
        db.flush()
    else:
        item = existing
        item.brand_names = brand_names
        item.available_formulations = available_formulations
        item.available_strengths = available_strengths
        item.default_unit = default_unit
        item.is_active = True
        item.catalog_version += 1

    record_audit_event(
        db,
        "medication_catalog.upserted",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="medication_catalog",
        target_id=item.catalog_id,
        commit=False,
    )
    db.commit()
    db.refresh(item)
    return {
        "catalog_id": str(item.catalog_id),
        "generic_name": item.generic_name,
        "brand_names": list(item.brand_names or []),
        "available_formulations": list(item.available_formulations or []),
        "available_strengths": list(item.available_strengths or []),
        "default_unit": item.default_unit,
        "catalog_version": item.catalog_version,
    }


def _match_catalog(
    db: Session,
    *,
    hospital_id: UUID,
    medication_catalog_id: UUID | None,
    medication_name: str,
) -> MedicationCatalog | None:
    if medication_catalog_id is not None:
        row = db.scalar(
            select(MedicationCatalog).where(
                MedicationCatalog.hospital_id == hospital_id,
                MedicationCatalog.catalog_id == medication_catalog_id,
                MedicationCatalog.is_active.is_(True),
            )
        )
        if row is not None:
            return row
    needle = medication_name.strip().lower()
    if not needle:
        return None
    rows = db.scalars(
        select(MedicationCatalog).where(
            MedicationCatalog.hospital_id == hospital_id,
            MedicationCatalog.is_active.is_(True),
        )
    ).all()
    for row in rows:
        if row.generic_name.strip().lower() == needle:
            return row
        if any(b.strip().lower() == needle for b in (row.brand_names or [])):
            return row
    return None


_POSITIVE_DECIMAL_RE = re.compile(r"^\d+(?:\.\d{1,4})?$")
_MAX_CLINICAL_NUMERIC = Decimal("100000")
_PERMITTED_NON_NUMERIC_DOSES = {"as directed", "apply thinly"}


def suggest_catalog_matches(
    db: Session,
    *,
    hospital_id: UUID,
    medication_name: str,
    limit: int = 5,
) -> list[dict[str, object]]:
    """Return candidate active catalog matches without auto-selecting."""
    needle = medication_name.strip().lower()
    if len(needle) < 2:
        return []
    rows = db.scalars(
        select(MedicationCatalog).where(
            MedicationCatalog.hospital_id == hospital_id,
            MedicationCatalog.is_active.is_(True),
        )
    ).all()
    suggestions: list[dict[str, object]] = []
    for row in rows:
        g_low = row.generic_name.strip().lower()
        brands = [b.strip().lower() for b in (row.brand_names or [])]
        if needle in g_low or g_low in needle or any(needle in b or b in needle for b in brands):
            suggestions.append(
                {
                    "catalog_id": str(row.catalog_id),
                    "generic_name": row.generic_name,
                    "brand_names": list(row.brand_names or []),
                    "available_strengths": list(row.available_strengths or []),
                    "default_unit": row.default_unit,
                }
            )
            if len(suggestions) >= limit:
                break
    return suggestions


def validate_optional_positive_decimal(
    raw: object,
    field_label: str,
    *,
    allow_structured_non_numeric: bool = False,
) -> str | None:
    """Validate an optional positive decimal string without silent rounding or float coercion."""
    if raw is None:
        return None
    text = str(raw)
    if text == "":
        return None
    if not text.strip():
        return f"{field_label} cannot be whitespace-only."
    stripped = text.strip()
    if allow_structured_non_numeric and stripped.lower() in _PERMITTED_NON_NUMERIC_DOSES:
        return None
    if not _POSITIVE_DECIMAL_RE.fullmatch(stripped):
        return f"{field_label} must be a positive decimal number (max 4 decimal places, no scientific notation or commas)."
    try:
        dec = Decimal(stripped)
    except InvalidOperation:
        return f"{field_label} is not a valid decimal number."
    if dec <= Decimal("0") or dec > _MAX_CLINICAL_NUMERIC:
        return f"{field_label} must be greater than 0 and at most {_MAX_CLINICAL_NUMERIC}."
    return None


def validate_required_positive_decimal(raw: object, field_label: str) -> str | None:
    if raw is None or not str(raw).strip():
        return f"{field_label} is required and must be a positive number."
    return validate_optional_positive_decimal(raw, field_label)


def validate_prescription_items(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    items: list[dict[str, object]],
) -> dict[str, object]:
    blocking_errors: list[str] = []
    required_reviews: list[str] = []
    warnings: list[str] = []
    optional_fields: list[str] = []

    if not items:
        blocking_errors.append("At least one medication item is required.")
        return {
            "valid": False,
            "blocking_errors": blocking_errors,
            "required_reviews": required_reviews,
            "warnings": warnings,
            "optional_fields": optional_fields,
            "allergy_status": "not_assessed",
        }

    all_allergies = db.scalars(
        select(PatientAllergy).where(
            PatientAllergy.hospital_id == hospital_id,
            PatientAllergy.patient_id == patient_id,
        )
    ).all()
    if not all_allergies:
        allergy_status = "no_allergy_recorded"
    elif any(a.verification_status == "explicit_negative" for a in all_allergies):
        allergy_status = "explicit_negative"
    elif any(a.verification_status in {"clinician_confirmed", "patient_reported"} for a in all_allergies):
        allergy_status = "recorded"
    else:
        allergy_status = "unknown"

    active_allergies = [
        a for a in all_allergies if a.verification_status in {"patient_reported", "clinician_confirmed"} and a.substance
    ]

    for idx, item in enumerate(items, start=1):
        name = str(item.get("medication_name") or "").strip()
        if not name:
            blocking_errors.append(f"Item {idx}: medication name is required.")
            continue

        as_needed = bool(item.get("as_needed", False))
        formulation = str(item.get("formulation") or "").strip().lower()
        is_topical = formulation in {"cream", "ointment", "gel", "lotion"}
        frequency = str(item.get("frequency") or "").strip()
        duration = str(item.get("duration") or "").strip()
        duration_unit = str(item.get("duration_unit") or "").strip()
        strength = item.get("strength")
        strength_unit = str(item.get("strength_unit") or "").strip()
        dose = item.get("dose")
        dose_unit = str(item.get("dose_unit") or "").strip()
        quantity = item.get("quantity")
        quantity_unit = str(item.get("quantity_unit") or "").strip()

        if not frequency and not as_needed:
            blocking_errors.append(f"Item {idx} ({name}): frequency is required unless marked as needed (PRN).")
        if not duration and not as_needed:
            blocking_errors.append(f"Item {idx} ({name}): duration is required unless marked as needed (PRN).")

        if err := validate_optional_positive_decimal(strength, f"Item {idx} ({name}) strength"):
            blocking_errors.append(err)
        if strength is not None and str(strength).strip() and not strength_unit:
            blocking_errors.append(f"Item {idx} ({name}): strength unit is required when strength is provided.")

        if err := validate_optional_positive_decimal(
            dose, f"Item {idx} ({name}) dose", allow_structured_non_numeric=is_topical
        ):
            blocking_errors.append(err)
        if dose is not None and str(dose).strip() and str(dose).strip().lower() not in _PERMITTED_NON_NUMERIC_DOSES and not dose_unit:
            blocking_errors.append(f"Item {idx} ({name}): dose unit is required when numeric dose is provided.")

        if err := validate_optional_positive_decimal(duration, f"Item {idx} ({name}) duration"):
            blocking_errors.append(err)
        if duration and not duration_unit:
            blocking_errors.append(f"Item {idx} ({name}): duration unit is required when duration is provided.")

        if err := validate_optional_positive_decimal(quantity, f"Item {idx} ({name}) quantity"):
            blocking_errors.append(err)
        if quantity is not None and str(quantity).strip() and not quantity_unit:
            blocking_errors.append(f"Item {idx} ({name}): quantity unit is required when quantity is provided.")

        uncertain_flags = [str(f) for f in (item.get("uncertain_flags") or []) if str(f).strip()]
        if uncertain_flags and not bool(item.get("clinician_confirmed", False)):
            msg = f"Item {idx} ({name}): unresolved uncertain dictated fields require explicit clinician review ({', '.join(uncertain_flags)})."
            blocking_errors.append(msg)
            required_reviews.append(msg)

        if bool(item.get("is_unverified_medication", False)):
            warnings.append(f"Item {idx} ({name}): custom medication not matched to active hospital catalog.")

        lower_name = name.lower()
        lower_generic = str(item.get("generic_name") or "").strip().lower()
        for allergy in active_allergies:
            sub = allergy.substance.strip().lower()
            if not sub:
                continue
            verified_ingredient_match = bool(
                item.get("medication_catalog_id") and lower_generic and sub == lower_generic
            )
            possible_text_match = sub in lower_name
            if verified_ingredient_match or possible_text_match:
                match_kind = "verified ingredient match" if verified_ingredient_match else "possible text match"
                alert = (
                    f"ALLERGY ALERT ({allergy.verification_status}, {match_kind}): "
                    f"Item {idx} ({name}) may conflict with recorded allergy '{allergy.substance}'."
                )
                warnings.append(alert)
                required_reviews.append(alert)

        if not str(item.get("patient_instructions") or "").strip():
            optional_fields.append(f"Item {idx} ({name}): patient_instructions")

    return {
        "valid": len(blocking_errors) == 0,
        "blocking_errors": blocking_errors,
        "required_reviews": required_reviews,
        "warnings": warnings,
        "optional_fields": optional_fields,
        "allergy_status": allergy_status,
    }


def _serialize_item(item: PrescriptionItem) -> dict[str, object]:
    return {
        "item_id": str(item.item_id),
        "prescription_version_item_id": str(item.item_id),
        "medication_catalog_id": str(item.medication_catalog_id) if item.medication_catalog_id else None,
        "medication_name": item.medication_name,
        "generic_name": item.generic_name,
        "brand_name": item.brand_name,
        "formulation": item.formulation,
        "strength": item.strength,
        "strength_unit": item.strength_unit,
        "dose": item.dose,
        "dose_unit": item.dose_unit,
        "route": item.route,
        "frequency": item.frequency,
        "timing": item.timing,
        "duration": item.duration,
        "duration_unit": item.duration_unit,
        "quantity": item.quantity,
        "quantity_unit": item.quantity_unit,
        "as_needed": item.as_needed,
        "max_limit": item.max_limit,
        "patient_instructions": item.patient_instructions,
        "additional_notes": item.additional_notes,
        "original_dictated_text": item.original_dictated_text,
        "source_provenance": item.source_provenance,
        "is_unverified_medication": item.is_unverified_medication,
        "uncertain_flags": list(item.uncertain_flags or []),
        "field_reviews": list(item.field_reviews or []),
        "clinician_confirmed": item.clinician_confirmed,
        "sort_order": item.sort_order,
    }


def _serialize_prescription(db: Session, rx: Prescription) -> dict[str, object]:
    items = db.scalars(
        select(PrescriptionItem)
        .where(PrescriptionItem.prescription_id == rx.prescription_id)
        .order_by(PrescriptionItem.sort_order.asc())
    ).all()
    versions = db.scalars(
        select(PrescriptionVersion)
        .where(PrescriptionVersion.prescription_id == rx.prescription_id)
        .order_by(PrescriptionVersion.version_number.asc())
    ).all()
    item_dicts = [_serialize_item(i) for i in items]
    validation = validate_prescription_items(
        db,
        hospital_id=rx.hospital_id,
        patient_id=rx.patient_id,
        items=item_dicts,
    )
    return {
        "prescription_id": str(rx.prescription_id),
        "prescription_reference": rx.prescription_reference,
        "encounter_id": str(rx.encounter_id),
        "patient_id": str(rx.patient_id),
        "doctor_id": str(rx.doctor_id),
        "status": rx.status,
        "current_version": rx.current_version,
        "record_version": rx.record_version,
        "cancellation_reason": rx.cancellation_reason,
        "approved_at": _as_utc(rx.approved_at).isoformat() if rx.approved_at else None,
        "created_at": _as_utc(rx.created_at).isoformat(),
        "updated_at": _as_utc(rx.updated_at).isoformat(),
        "items": item_dicts,
        "validation": validation,
        "versions": [
            {
                "version_id": str(v.version_id),
                "version_number": v.version_number,
                "status_at_version": v.status_at_version,
                "amendment_reason": v.amendment_reason,
                "approved_at": _as_utc(v.approved_at).isoformat(),
            }
            for v in versions
        ],
    }


def _verify_encounter_rx_access(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    action: str,
) -> Encounter:
    enc = db.scalar(
        select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.encounter_id == encounter_id,
        )
    )
    if enc is None:
        raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter was not found."})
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
        raise HTTPException(status_code=403, detail={"code": "ENCOUNTER_ACCESS_DENIED", "message": "You are not assigned to this encounter."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=enc.patient_id,
        actor_user_id=actor_user_id,
        action=action,
    )
    return enc


def get_encounter_prescriptions(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
) -> list[dict[str, object]]:
    _verify_encounter_rx_access(
        db,
        hospital_id=hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_id,
        actor_user_id=actor_user_id,
        action="prescription_list",
    )
    rows = db.scalars(
        select(Prescription)
        .where(
            Prescription.hospital_id == hospital_id,
            Prescription.encounter_id == encounter_id,
        )
        .order_by(Prescription.created_at.desc())
    ).all()
    return [_serialize_prescription(db, rx) for rx in rows]


def get_prescription_detail(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    rx = db.scalar(
        select(Prescription).where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        record_audit_event(
            db,
            "authorization.denied",
            "denied",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="prescription",
            target_id=prescription_id,
            reason_code="doctor_mismatch",
        )
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_read",
    )
    return _serialize_prescription(db, rx)


def _item_field_value(item: PrescriptionItem, field_name: str) -> str:
    val = getattr(item, field_name, None)
    return "" if val is None else str(val)


def _has_valid_server_reviews(item: PrescriptionItem, *, draft_version: int) -> bool:
    uncertain = [str(f) for f in (item.uncertain_flags or []) if str(f).strip()]
    if not uncertain:
        return True
    reviews = [r for r in (item.field_reviews or []) if isinstance(r, dict)]
    by_field = {str(r.get("field_name")): r for r in reviews}
    for fname in uncertain:
        rev = by_field.get(fname)
        if not rev:
            return False
        if rev.get("review_decision") != "confirmed":
            return False
        if rev.get("draft_revision") != draft_version:
            return False
        if str(rev.get("reviewed_value") or "") != _item_field_value(item, fname):
            return False
    return True


def confirm_prescription_item_review(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    item_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    expected_record_version: int,
    reviewed_fields: list[str],
) -> dict[str, object]:
    """Server-authoritative field-level review confirmation bound to exact draft revision and field values."""
    if not reviewed_fields:
        raise HTTPException(status_code=422, detail={"code": "REVIEWED_FIELDS_REQUIRED", "message": "Select at least one field to confirm."})

    rx = db.scalar(
        select(Prescription)
        .where(Prescription.hospital_id == hospital_id, Prescription.prescription_id == prescription_id)
        .with_for_update()
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_item_review",
    )
    if rx.status not in {"draft", "awaiting_review"}:
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_IMMUTABLE", "message": "Approved or cancelled prescriptions cannot be reviewed."})
    if rx.record_version != expected_record_version:
        raise HTTPException(status_code=409, detail={"code": "VERSION_CONFLICT", "message": "Draft version mismatch.", "current_version": rx.record_version})

    item = db.scalar(
        select(PrescriptionItem)
        .where(PrescriptionItem.prescription_id == rx.prescription_id, PrescriptionItem.item_id == item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_ITEM_NOT_FOUND", "message": "Prescription item not found."})

    now_iso = datetime.now(timezone.utc).isoformat()
    existing = {str(r.get("field_name")): dict(r) for r in (item.field_reviews or []) if isinstance(r, dict)}
    for fname in reviewed_fields:
        cleaned = fname.strip()
        if not cleaned:
            continue
        prev = existing.get(cleaned)
        orig_val = prev.get("original_value") if prev else (item.original_dictated_text or _item_field_value(item, cleaned))
        prev_ver = int(prev.get("review_version", 0)) if prev else 0
        existing[cleaned] = {
            "prescription_id": str(rx.prescription_id),
            "medication_line_id": str(item.item_id),
            "draft_revision": rx.record_version,
            "field_name": cleaned,
            "original_value": orig_val,
            "reviewed_value": _item_field_value(item, cleaned),
            "source_evidence": item.original_dictated_text or item.source_provenance,
            "review_decision": "confirmed",
            "confirming_doctor_id": str(actor_user_id),
            "confirmed_at": now_iso,
            "review_version": prev_ver + 1,
        }

    item.field_reviews = list(existing.values())
    item.clinician_confirmed = _has_valid_server_reviews(item, draft_version=rx.record_version)

    record_audit_event(
        db,
        "prescription.field_reviewed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        details={"item_id": str(item.item_id), "fields": ",".join(reviewed_fields)},
        commit=False,
    )
    db.commit()
    db.refresh(rx)
    return _serialize_prescription(db, rx)


def _replace_prescription_items(
    db: Session,
    *,
    hospital_id: UUID,
    rx: Prescription,
    items: list[dict[str, object]],
) -> None:
    existing_items = db.scalars(
        select(PrescriptionItem).where(PrescriptionItem.prescription_id == rx.prescription_id)
    ).all()
    prev_reviews_by_name = {
        old.medication_name.strip().lower(): list(old.field_reviews or [])
        for old in existing_items
    }
    for old in existing_items:
        db.delete(old)
    db.flush()

    next_draft_version = rx.record_version + 1
    for idx, raw in enumerate(items):
        med_name = str(raw.get("medication_name") or "").strip()
        if not med_name:
            raise HTTPException(status_code=422, detail={"code": "MEDICATION_NAME_REQUIRED", "message": "Each medication item requires a name."})
        raw_cat_id = raw.get("medication_catalog_id")
        cat_uuid = UUID(str(raw_cat_id)) if raw_cat_id else None
        catalog_match = _match_catalog(
            db,
            hospital_id=hospital_id,
            medication_catalog_id=cat_uuid,
            medication_name=med_name,
        )
        uncertain_flags = [str(f) for f in (raw.get("uncertain_flags") or []) if str(f).strip()]
        prior_reviews = prev_reviews_by_name.get(med_name.lower(), [])
        kept_reviews: list[dict[str, object]] = []
        for rev in prior_reviews:
            if not isinstance(rev, dict):
                continue
            fname = str(rev.get("field_name") or "")
            if fname and str(rev.get("reviewed_value") or "") == str(raw.get(fname) or ""):
                updated_rev = dict(rev)
                updated_rev["draft_revision"] = next_draft_version
                kept_reviews.append(updated_rev)

        new_item = PrescriptionItem(
            hospital_id=hospital_id,
            prescription_id=rx.prescription_id,
            medication_catalog_id=catalog_match.catalog_id if catalog_match else None,
            medication_name=med_name,
            generic_name=str(raw.get("generic_name") or (catalog_match.generic_name if catalog_match else "") or "") or None,
            brand_name=str(raw.get("brand_name") or "") or None,
            formulation=str(raw.get("formulation") or "") or None,
            strength=str(raw.get("strength") or "") or None,
            strength_unit=str(raw.get("strength_unit") or "") or None,
            dose=str(raw.get("dose") or "") or None,
            dose_unit=str(raw.get("dose_unit") or "") or None,
            route=str(raw.get("route") or "") or None,
            frequency=str(raw.get("frequency") or "") or None,
            timing=str(raw.get("timing") or "") or None,
            duration=str(raw.get("duration") or "") or None,
            duration_unit=str(raw.get("duration_unit") or "") or None,
            quantity=str(raw.get("quantity") or "") or None,
            quantity_unit=str(raw.get("quantity_unit") or "") or None,
            as_needed=bool(raw.get("as_needed", False)),
            max_limit=str(raw.get("max_limit") or "") or None,
            patient_instructions=str(raw.get("patient_instructions") or "") or None,
            additional_notes=str(raw.get("additional_notes") or "") or None,
            original_dictated_text=str(raw.get("original_dictated_text") or "") or None,
            source_provenance=str(raw.get("source_provenance") or "manual"),
            is_unverified_medication=catalog_match is None,
            uncertain_flags=uncertain_flags,
            field_reviews=kept_reviews,
            clinician_confirmed=(
                False
                if uncertain_flags and not kept_reviews
                else bool(raw.get("clinician_confirmed", False))
            ),
            sort_order=idx,
        )
        if uncertain_flags:
            new_item.clinician_confirmed = _has_valid_server_reviews(new_item, draft_version=next_draft_version)
        db.add(new_item)


def save_prescription_draft(
    db: Session,
    *,
    hospital_id: UUID,
    encounter_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    prescription_id: UUID | None,
    expected_record_version: int | None,
    items: list[dict[str, object]],
) -> dict[str, object]:
    enc = _verify_encounter_rx_access(
        db,
        hospital_id=hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_id,
        actor_user_id=actor_user_id,
        action="prescription_draft_save",
    )
    if enc.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ENCOUNTER_CANCELLED", "message": "Cannot edit prescription for cancelled encounter."})

    if prescription_id is not None:
        rx = db.scalar(
            select(Prescription)
            .where(
                Prescription.hospital_id == hospital_id,
                Prescription.encounter_id == encounter_id,
                Prescription.prescription_id == prescription_id,
            )
            .with_for_update()
        )
        if rx is None:
            raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
        if rx.doctor_id != doctor_id:
            raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
        if rx.status not in {"draft", "awaiting_review"}:
            raise HTTPException(
                status_code=409,
                detail={"code": "PRESCRIPTION_IMMUTABLE", "message": "Approved or cancelled prescriptions cannot be edited directly. Use amendment instead."},
            )
        if expected_record_version is not None and rx.record_version != expected_record_version:
            raise HTTPException(
                status_code=409,
                detail={"code": "VERSION_CONFLICT", "message": "Prescription draft was updated elsewhere.", "current_version": rx.record_version},
            )
    else:
        rx = db.scalar(
            select(Prescription)
            .where(
                Prescription.hospital_id == hospital_id,
                Prescription.encounter_id == encounter_id,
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

    _replace_prescription_items(db, hospital_id=hospital_id, rx=rx, items=items)
    rx.record_version += 1

    record_audit_event(
        db,
        "prescription.draft_saved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        details={"item_count": str(len(items))},
        commit=False,
    )
    db.commit()
    db.refresh(rx)
    return _serialize_prescription(db, rx)


def _build_version_snapshot(db: Session, rx: Prescription, *, settings: Settings | None = None) -> dict[str, object]:
    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == rx.hospital_id))
    patient = db.scalar(select(Patient).where(Patient.patient_id == rx.patient_id))
    doctor = db.scalar(select(Doctor).where(Doctor.doctor_id == rx.doctor_id))
    dept = db.scalar(select(Department).where(Department.department_id == doctor.department_id)) if doctor else None
    note = db.scalar(select(ClinicalNote).where(ClinicalNote.encounter_id == rx.encounter_id))
    items = db.scalars(
        select(PrescriptionItem)
        .where(PrescriptionItem.prescription_id == rx.prescription_id)
        .order_by(PrescriptionItem.sort_order.asc())
    ).all()
    issuance_mode = (
        "production_authorized"
        if (settings is not None and settings.app_environment == "production" and settings.prescription_production_issuance_enabled)
        else "development_demo"
    )
    return {
        "prescription_reference": rx.prescription_reference,
        "version_number": rx.current_version,
        "issuance_mode": issuance_mode,
        "hospital_name": hospital.name if hospital else "SayVia Hospital",
        "doctor_name": doctor.display_name if doctor else "Attending Physician",
        "department_name": dept.name if dept else "",
        "patient_name": patient.full_name if patient else "Patient",
        "patient_mrn": patient.medical_record_number if patient else None,
        "patient_dob": patient.date_of_birth.isoformat() if patient and patient.date_of_birth else None,
        "patient_age_years": patient.reported_age_years if patient else None,
        "diagnosis": note.diagnosis if note else None,
        "patient_instructions": note.patient_instructions if note else None,
        "items": [_serialize_item(i) for i in items],
    }


def approve_prescription(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    expected_record_version: int,
    confirm: bool,
    acknowledge_warnings: bool = False,
    idempotency_key: str | None = None,
    allergy_override_reason: str | None = None,
) -> dict[str, object]:
    if not settings.prescription_issuance_enabled:
        raise HTTPException(
            status_code=503,
            detail={"code": "PRESCRIPTION_ISSUANCE_DISABLED", "message": "Prescription issuance is currently disabled."},
        )
    if settings.app_environment == "production" and not settings.prescription_production_issuance_enabled:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "PRODUCTION_ISSUANCE_DISABLED",
                "message": "Production prescription issuance requires verified governance configuration.",
            },
        )
    if settings.app_environment == "production" and not settings.prescription_production_issuance_enabled:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "PRODUCTION_ISSUANCE_DISABLED",
                "message": "Production prescription issuance requires verified governance configuration.",
            },
        )
    if not confirm:
        raise HTTPException(
            status_code=422,
            detail={"code": "CONFIRMATION_REQUIRED", "message": "Explicit doctor confirmation is required to approve a prescription."},
        )

    rx = db.scalar(
        select(Prescription)
        .where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
        .with_for_update()
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_approve",
    )
    if rx.status == "approved" and idempotency_key and rx.record_version == expected_record_version + 1:
        prior_audit = db.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.hospital_id == hospital_id,
                AuditEvent.action == "prescription.approved",
                AuditEvent.target_id == rx.prescription_id,
            )
            .order_by(AuditEvent.created_at.desc())
        )
        if prior_audit and (prior_audit.details or {}).get("idempotency_key") == idempotency_key:
            return _serialize_prescription(db, rx)
    if rx.status not in {"draft", "awaiting_review"}:
        raise HTTPException(
            status_code=409,
            detail={"code": "PRESCRIPTION_ALREADY_FINALIZED", "message": f"Prescription is already {rx.status}."},
        )
    if rx.record_version != expected_record_version:
        raise HTTPException(
            status_code=409,
            detail={"code": "VERSION_CONFLICT", "message": "Prescription was modified in another session.", "current_version": rx.record_version},
        )

    items = db.scalars(
        select(PrescriptionItem)
        .where(PrescriptionItem.prescription_id == rx.prescription_id)
        .order_by(PrescriptionItem.sort_order.asc())
    ).all()
    validation = validate_prescription_items(
        db,
        hospital_id=hospital_id,
        patient_id=rx.patient_id,
        items=[_serialize_item(i) for i in items],
    )
    if not validation["valid"]:
        raise HTTPException(
            status_code=422,
            detail={"code": "PRESCRIPTION_VALIDATION_FAILED", "message": "; ".join(validation["blocking_errors"]), "errors": validation["blocking_errors"]},
        )
    if validation["warnings"] and not acknowledge_warnings:
        raise HTTPException(
            status_code=422,
            detail={"code": "PRESCRIPTION_WARNINGS_UNACKNOWLEDGED", "message": "Review and acknowledge clinical warnings before approval.", "warnings": validation["warnings"]},
        )

    for item in items:
        if item.uncertain_flags and not _has_valid_server_reviews(item, draft_version=rx.record_version):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "FIELD_REVIEW_REQUIRED",
                    "message": f"Item '{item.medication_name}' has unresolved uncertain fields requiring explicit server-recorded review.",
                },
            )

    now = datetime.now(timezone.utc)

    rx.status = "approved"
    rx.approved_by_user_id = actor_user_id
    rx.approved_at = now
    rx.record_version += 1

    snapshot = _build_version_snapshot(db, rx, settings=settings)
    new_ver = PrescriptionVersion(
        hospital_id=hospital_id,
        prescription_id=rx.prescription_id,
        version_number=rx.current_version,
        status_at_version="approved",
        amendment_reason=None,
        snapshot_json=snapshot,
        approved_by_user_id=actor_user_id,
        approved_at=now,
    )
    db.add(new_ver)
    db.flush()

    from app.services.pharmacy import ensure_pharmacy_order_for_approved_version

    ensure_pharmacy_order_for_approved_version(
        db,
        prescription=rx,
        version=new_ver,
        actor_user_id=actor_user_id,
    )

    audit_details: dict[str, str] = {"version": str(rx.current_version), "item_count": str(len(items))}
    if idempotency_key:
        audit_details["idempotency_key"] = idempotency_key
    if allergy_override_reason and allergy_override_reason.strip():
        audit_details["allergy_override"] = "recorded"

    record_audit_event(
        db,
        "prescription.approved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        details=audit_details,
        commit=False,
    )
    db.commit()
    db.refresh(rx)
    return _serialize_prescription(db, rx)


def amend_prescription(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    expected_record_version: int,
    amendment_reason: str,
    items: list[dict[str, object]],
    acknowledge_warnings: bool = False,
) -> dict[str, object]:
    if not settings.prescription_issuance_enabled:
        raise HTTPException(
            status_code=503,
            detail={"code": "PRESCRIPTION_ISSUANCE_DISABLED", "message": "Prescription issuance is currently disabled."},
        )
    if settings.app_environment == "production" and not settings.prescription_production_issuance_enabled:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "PRODUCTION_ISSUANCE_DISABLED",
                "message": "Production prescription issuance requires verified governance configuration.",
            },
        )
    reason = amendment_reason.strip()
    if len(reason) < 5:
        raise HTTPException(
            status_code=422,
            detail={"code": "AMENDMENT_REASON_REQUIRED", "message": "A clear amendment reason (at least 5 characters) is required."},
        )

    rx = db.scalar(
        select(Prescription)
        .where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
        .with_for_update()
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_amend",
    )
    if rx.status != "approved":
        raise HTTPException(
            status_code=409,
            detail={"code": "PRESCRIPTION_NOT_APPROVED", "message": "Only approved prescriptions can be amended."},
        )
    if rx.record_version != expected_record_version:
        raise HTTPException(
            status_code=409,
            detail={"code": "VERSION_CONFLICT", "message": "Prescription was modified in another session.", "current_version": rx.record_version},
        )

    validation = validate_prescription_items(
        db,
        hospital_id=hospital_id,
        patient_id=rx.patient_id,
        items=items,
    )
    if not validation["valid"]:
        raise HTTPException(
            status_code=422,
            detail={"code": "PRESCRIPTION_VALIDATION_FAILED", "message": "; ".join(validation["blocking_errors"]), "errors": validation["blocking_errors"]},
        )
    if validation["warnings"] and not acknowledge_warnings:
        raise HTTPException(
            status_code=422,
            detail={"code": "PRESCRIPTION_WARNINGS_UNACKNOWLEDGED", "message": "Review and acknowledge clinical warnings before amendment.", "warnings": validation["warnings"]},
        )

    prior_versions = db.scalars(
        select(PrescriptionVersion)
        .where(PrescriptionVersion.prescription_id == rx.prescription_id)
        .with_for_update()
    ).all()
    for pv in prior_versions:
        if pv.status_at_version == "approved":
            pv.status_at_version = "superseded"

    _replace_prescription_items(db, hospital_id=hospital_id, rx=rx, items=items)
    db.flush()
    new_items = db.scalars(
        select(PrescriptionItem).where(PrescriptionItem.prescription_id == rx.prescription_id)
    ).all()
    for ni in new_items:
        if not _has_valid_server_reviews(ni, draft_version=rx.record_version):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNCERTAIN_FIELDS_UNREVIEWED",
                    "message": f"Confirm all uncertain fields for '{ni.medication_name}' before amending.",
                },
            )

    now = datetime.now(timezone.utc)
    rx.current_version += 1
    rx.record_version += 1
    rx.approved_by_user_id = actor_user_id
    rx.approved_at = now

    snapshot = _build_version_snapshot(db, rx, settings=settings)
    amended_ver = PrescriptionVersion(
        hospital_id=hospital_id,
        prescription_id=rx.prescription_id,
        version_number=rx.current_version,
        status_at_version="approved",
        amendment_reason=reason,
        snapshot_json=snapshot,
        approved_by_user_id=actor_user_id,
        approved_at=now,
    )
    db.add(amended_ver)
    db.flush()

    from app.services.pharmacy import reconcile_pharmacy_order_on_amendment

    reconcile_pharmacy_order_on_amendment(
        db,
        prescription=rx,
        new_version=amended_ver,
        actor_user_id=actor_user_id,
    )

    record_audit_event(
        db,
        "prescription.amended",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        details={"new_version": str(rx.current_version)},
        commit=False,
    )
    db.commit()
    db.refresh(rx)
    return _serialize_prescription(db, rx)


def cancel_prescription(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> dict[str, object]:
    cleaned = reason.strip()
    if len(cleaned) < 3:
        raise HTTPException(
            status_code=422,
            detail={"code": "CANCELLATION_REASON_REQUIRED", "message": "Cancellation reason is required."},
        )
    rx = db.scalar(
        select(Prescription)
        .where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
        .with_for_update()
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_cancel",
    )
    if rx.status == "cancelled":
        return _serialize_prescription(db, rx)

    rx.status = "cancelled"
    rx.cancellation_reason = cleaned
    rx.record_version += 1

    latest_ver = db.scalar(
        select(PrescriptionVersion)
        .where(PrescriptionVersion.prescription_id == rx.prescription_id)
        .order_by(PrescriptionVersion.version_number.desc())
        .with_for_update()
    )
    if latest_ver is not None:
        latest_ver.status_at_version = "cancelled"

    from app.services.pharmacy import cancel_pharmacy_orders_for_prescription

    cancel_pharmacy_orders_for_prescription(
        db,
        hospital_id=hospital_id,
        prescription_id=rx.prescription_id,
        actor_user_id=actor_user_id,
        reason=cleaned,
    )

    record_audit_event(
        db,
        "prescription.cancelled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        commit=False,
    )
    db.commit()
    db.refresh(rx)
    return _serialize_prescription(db, rx)


def get_prescription_handoff(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    rx = db.scalar(
        select(Prescription).where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_handoff_read",
    )
    if rx.status != "approved":
        raise HTTPException(
            status_code=409,
            detail={"code": "PRESCRIPTION_NOT_APPROVED", "message": "Only approved prescriptions are eligible for pharmacy handoff."},
        )
    ver = db.scalar(
        select(PrescriptionVersion)
        .where(
            PrescriptionVersion.prescription_id == rx.prescription_id,
            PrescriptionVersion.version_number == rx.current_version,
            PrescriptionVersion.status_at_version == "approved",
        )
    )
    if ver is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "PRESCRIPTION_VERSION_NOT_APPROVED", "message": "No active approved prescription version is available for handoff."},
        )
    patient = db.scalar(select(Patient).where(Patient.patient_id == rx.patient_id))
    snapshot = ver.snapshot_json
    handoff_items = [
        {
            "medication_name": it.get("medication_name"),
            "generic_name": it.get("generic_name"),
            "brand_name": it.get("brand_name"),
            "formulation": it.get("formulation"),
            "strength": it.get("strength"),
            "strength_unit": it.get("strength_unit"),
            "dose": it.get("dose"),
            "dose_unit": it.get("dose_unit"),
            "route": it.get("route"),
            "frequency": it.get("frequency"),
            "timing": it.get("timing"),
            "duration": it.get("duration"),
            "duration_unit": it.get("duration_unit"),
            "quantity": it.get("quantity"),
            "quantity_unit": it.get("quantity_unit"),
            "as_needed": bool(it.get("as_needed", False)),
            "max_limit": it.get("max_limit"),
            "patient_instructions": it.get("patient_instructions"),
            "is_unverified_medication": bool(it.get("is_unverified_medication", False)),
        }
        for it in (snapshot.get("items") or [])
        if isinstance(it, dict)
    ]
    return {
        "hospital_id": str(rx.hospital_id),
        "prescription_id": str(rx.prescription_id),
        "prescription_reference": rx.prescription_reference,
        "version_number": rx.current_version,
        "status": rx.status,
        "approved_at": _as_utc(rx.approved_at).isoformat() if rx.approved_at else None,
        "approved_by_user_id": str(rx.approved_by_user_id) if rx.approved_by_user_id else None,
        "doctor_id": str(rx.doctor_id),
        "doctor_name": snapshot.get("doctor_name"),
        "patient_mrn": snapshot.get("patient_mrn"),
        "patient_identity_verified": bool(patient and patient.identity_verification_status == "verified"),
        "items": handoff_items,
    }
