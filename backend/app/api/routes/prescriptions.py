"""Authenticated doctor prescription and medication catalog API routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import DoctorContext, StaffContext, require_doctor_context, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.services.prescription_pdf import generate_prescription_pdf
from app.services.prescriptions import (
    amend_prescription,
    approve_prescription,
    cancel_prescription,
    confirm_prescription_item_review,
    get_encounter_prescriptions,
    get_prescription_detail,
    get_prescription_handoff,
    save_prescription_draft,
    search_medication_catalog,
    upsert_medication_catalog_item,
)

router = APIRouter(prefix="/doctor", tags=["prescriptions"])


class MedicationCatalogUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generic_name: str = Field(..., min_length=1, max_length=200)
    brand_names: list[str] = Field(default_factory=list)
    available_formulations: list[str] = Field(default_factory=list)
    available_strengths: list[str] = Field(default_factory=list)
    default_unit: str = Field(default="mg", max_length=32)


class PrescriptionItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    medication_catalog_id: UUID | None = None
    medication_name: str = Field(..., min_length=1, max_length=200)
    generic_name: str | None = Field(default=None, max_length=200)
    brand_name: str | None = Field(default=None, max_length=200)
    formulation: str | None = Field(default=None, max_length=64)
    strength: str | None = Field(default=None, max_length=32)
    strength_unit: str | None = Field(default=None, max_length=32)
    dose: str | None = Field(default=None, max_length=32)
    dose_unit: str | None = Field(default=None, max_length=32)
    route: str | None = Field(default=None, max_length=64)
    frequency: str | None = Field(default=None, max_length=64)
    timing: str | None = Field(default=None, max_length=64)
    duration: str | None = Field(default=None, max_length=32)
    duration_unit: str | None = Field(default=None, max_length=32)
    quantity: str | None = Field(default=None, max_length=32)
    quantity_unit: str | None = Field(default=None, max_length=32)
    as_needed: bool = False
    max_limit: str | None = Field(default=None, max_length=120)
    patient_instructions: str | None = Field(default=None, max_length=1000)
    additional_notes: str | None = Field(default=None, max_length=1000)
    original_dictated_text: str | None = Field(default=None, max_length=1000)
    source_provenance: str = Field(default="manual", max_length=32)
    uncertain_flags: list[str] = Field(default_factory=list)
    clinician_confirmed: bool = False


class SavePrescriptionDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prescription_id: UUID | None = None
    expected_record_version: int | None = Field(default=None, ge=1)
    items: list[PrescriptionItemInput] = Field(..., min_length=1)


class ApprovePrescriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_version: int = Field(..., ge=1)
    confirm: bool
    acknowledge_warnings: bool = False
    idempotency_key: str | None = Field(default=None, max_length=120)
    allergy_override_reason: str | None = Field(default=None, max_length=400)


class AmendPrescriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_version: int = Field(..., ge=1)
    amendment_reason: str = Field(..., min_length=5, max_length=400)
    items: list[PrescriptionItemInput] = Field(..., min_length=1)
    acknowledge_warnings: bool = False


class CancelPrescriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=3, max_length=400)


class ConfirmPrescriptionItemReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_version: int = Field(..., ge=1)
    reviewed_fields: list[str] = Field(..., min_length=1)


@router.get("/medications/catalog")
def doctor_search_medication_catalog(
    response: Response,
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return search_medication_catalog(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        query=q,
        limit=limit,
    )


@router.post("/medications/catalog", status_code=201)
def admin_upsert_medication_catalog(
    payload: MedicationCatalogUpsertRequest,
    response: Response,
    staff: StaffContext = Depends(require_permission("directory:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return upsert_medication_catalog_item(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        generic_name=payload.generic_name,
        brand_names=payload.brand_names,
        available_formulations=payload.available_formulations,
        available_strengths=payload.available_strengths,
        default_unit=payload.default_unit,
    )


@router.get("/encounters/{encounter_id}/prescriptions")
def doctor_list_encounter_prescriptions(
    encounter_id: UUID,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return get_encounter_prescriptions(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
    )


@router.post("/encounters/{encounter_id}/prescriptions")
def doctor_save_prescription_draft(
    encounter_id: UUID,
    payload: SavePrescriptionDraftRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return save_prescription_draft(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        prescription_id=payload.prescription_id,
        expected_record_version=payload.expected_record_version,
        items=[item.model_dump(mode="json") for item in payload.items],
    )


@router.get("/prescriptions/{prescription_id}")
def doctor_get_prescription(
    prescription_id: UUID,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_prescription_detail(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
    )


@router.post("/prescriptions/{prescription_id}/items/{item_id}/confirm")
def doctor_confirm_prescription_item_review(
    prescription_id: UUID,
    item_id: UUID,
    payload: ConfirmPrescriptionItemReviewRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return confirm_prescription_item_review(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        item_id=item_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        expected_record_version=payload.expected_record_version,
        reviewed_fields=payload.reviewed_fields,
    )


@router.post("/prescriptions/{prescription_id}/approve")
def doctor_approve_prescription(
    prescription_id: UUID,
    payload: ApprovePrescriptionRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return approve_prescription(
        db,
        settings=settings,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        expected_record_version=payload.expected_record_version,
        confirm=payload.confirm,
        acknowledge_warnings=payload.acknowledge_warnings,
        idempotency_key=payload.idempotency_key,
        allergy_override_reason=payload.allergy_override_reason,
    )


@router.post("/prescriptions/{prescription_id}/amend")
def doctor_amend_prescription(
    prescription_id: UUID,
    payload: AmendPrescriptionRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return amend_prescription(
        db,
        settings=settings,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        expected_record_version=payload.expected_record_version,
        amendment_reason=payload.amendment_reason,
        items=[item.model_dump(mode="json") for item in payload.items],
        acknowledge_warnings=payload.acknowledge_warnings,
    )


@router.post("/prescriptions/{prescription_id}/cancel")
def doctor_cancel_prescription(
    prescription_id: UUID,
    payload: CancelPrescriptionRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return cancel_prescription(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        reason=payload.reason,
    )


@router.get("/prescriptions/{prescription_id}/handoff")
def doctor_get_prescription_handoff(
    prescription_id: UUID,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_prescription_handoff(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
    )


@router.get("/prescriptions/{prescription_id}/pdf")
def doctor_download_prescription_pdf(
    prescription_id: UUID,
    version: int | None = Query(default=None, ge=1),
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf_bytes, filename = generate_prescription_pdf(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        prescription_id=prescription_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        version_number=version,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
