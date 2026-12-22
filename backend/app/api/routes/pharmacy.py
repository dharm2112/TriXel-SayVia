"""Authenticated pharmacist portal and doctor-clarification API routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import DoctorContext, StaffContext, require_doctor_context, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.services.pharmacy import (
    dispense_medications_atomic,
    get_authorized_pharmacy_order,
    get_pharmacy_dashboard,
    list_doctor_clarifications,
    prepare_pharmacy_order,
    reconcile_amendment_order,
    record_dispense_correction,
    request_pharmacy_clarification,
    resolve_doctor_clarification,
    scan_pharmacy_qr,
    verify_pharmacy_patient,
)

router = APIRouter(tags=["pharmacy"])


class PharmacyScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    qr_payload: str = Field(..., min_length=3, max_length=200)


class VerifyPatientRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verification_method: str = Field(..., min_length=2, max_length=64)
    verification_note: str | None = Field(default=None, max_length=300)


class PrepareItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pharmacy_order_item_id: UUID
    preparing_quantity: str = Field(..., min_length=1, max_length=32)
    preparation_verified: bool = False


class PrepareOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[PrepareItemInput] = Field(..., min_length=1)
    mark_ready: bool = False


class DispenseItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pharmacy_order_item_id: UUID
    supplied_quantity: str = Field(..., min_length=1, max_length=32)
    quantity_unit: str = Field(..., min_length=1, max_length=32)
    medication_identity_reference: str | None = Field(default=None, max_length=200)
    batch_reference: str | None = Field(default=None, max_length=64)
    scanned_barcode: str | None = Field(default=None, max_length=128)
    scanned_batch_number: str | None = Field(default=None, max_length=80)
    batch_scans: list[dict[str, str]] | None = None
    barcode_override_reason: str | None = Field(default=None, max_length=300)


class DispenseOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_version: int = Field(..., ge=1)
    confirm_handover: bool
    verification_method: str = Field(default="staff_verified", max_length=64)
    items: list[DispenseItemInput] = Field(..., min_length=1)


class ClarificationRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pharmacy_order_item_id: UUID | None = None
    reason_category: str = Field(..., min_length=2, max_length=48)
    explanation: str = Field(..., min_length=3, max_length=1000)


class ResolveClarificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution_note: str = Field(..., min_length=3, max_length=1000)


class DispenseCorrectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dispense_item_id: UUID
    correction_type: str = Field(..., min_length=3, max_length=32)
    quantity_delta: str = Field(..., min_length=1, max_length=32)
    reason: str = Field(..., min_length=5, max_length=400)


@router.get("/pharmacy/dashboard")
def pharmacy_dashboard(
    response: Response,
    status: str | None = Query(default=None, max_length=36),
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    staff: StaffContext = Depends(require_permission("pharmacy:worklist:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_pharmacy_dashboard(
        db,
        hospital_id=staff.hospital.hospital_id,
        status_filter=status,
        search_query=q,
        limit=limit,
        offset=offset,
    )


@router.post("/pharmacy/scan")
def pharmacy_scan_qr(
    payload: PharmacyScanRequest,
    response: Response,
    staff: StaffContext = Depends(require_permission("prescriptions:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return scan_pharmacy_qr(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        qr_payload=payload.qr_payload,
    )


@router.get("/pharmacy/orders/{order_id}")
def pharmacy_get_order(
    order_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("prescriptions:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_authorized_pharmacy_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
    )


@router.post("/pharmacy/orders/{order_id}/verify-patient")
def pharmacy_verify_patient(
    order_id: UUID,
    payload: VerifyPatientRequest,
    response: Response,
    staff: StaffContext = Depends(require_permission("pharmacy:patient:verify")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return verify_pharmacy_patient(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        verification_method=payload.verification_method,
        verification_note=payload.verification_note,
    )


@router.post("/pharmacy/orders/{order_id}/prepare")
def pharmacy_prepare_order(
    order_id: UUID,
    payload: PrepareOrderRequest,
    response: Response,
    staff: StaffContext = Depends(require_permission("pharmacy:prepare")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return prepare_pharmacy_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        items=[i.model_dump(mode="json") for i in payload.items],
        mark_ready=payload.mark_ready,
    )


@router.post("/pharmacy/orders/{order_id}/dispense")
def pharmacy_dispense_order(
    order_id: UUID,
    payload: DispenseOrderRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("prescriptions:dispense")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    from app.auth.permissions import ROLE_PERMISSIONS, StaffRole

    perms = ROLE_PERMISSIONS.get(StaffRole(staff.membership.role), frozenset())
    return dispense_medications_atomic(
        db,
        settings=settings,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        expected_record_version=payload.expected_record_version,
        confirm_handover=payload.confirm_handover,
        verification_method=payload.verification_method,
        items=[i.model_dump(mode="json") for i in payload.items],
        idempotency_key=idempotency_key,
        can_override_barcode=("inventory:barcode:override" in perms),
    )


@router.post("/pharmacy/dispenses/{dispense_id}/correct")
def pharmacy_correct_dispense(
    dispense_id: UUID,
    payload: DispenseCorrectionInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("pharmacy:dispense:correct")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return record_dispense_correction(
        db,
        hospital_id=staff.hospital.hospital_id,
        dispense_id=dispense_id,
        dispense_item_id=payload.dispense_item_id,
        actor_user_id=staff.user.user_id,
        correction_type=payload.correction_type,
        quantity_delta=payload.quantity_delta,
        reason=payload.reason,
    )


class ReconcileAmendmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reconciliation_note: str = Field(..., min_length=5, max_length=1000)


@router.post("/pharmacy/orders/{order_id}/reconcile-amendment")
def pharmacy_reconcile_amendment(
    order_id: UUID,
    payload: ReconcileAmendmentInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("pharmacy:prepare")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return reconcile_amendment_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        reconciliation_note=payload.reconciliation_note,
    )


@router.post("/pharmacy/orders/{order_id}/clarifications")
def pharmacy_request_clarification(
    order_id: UUID,
    payload: ClarificationRequestInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("pharmacy:clarification:create")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return request_pharmacy_clarification(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        reason_category=payload.reason_category,
        explanation=payload.explanation,
        pharmacy_order_item_id=payload.pharmacy_order_item_id,
    )


@router.get("/doctor/clarifications")
def doctor_list_clarifications(
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_doctor_clarifications(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
    )


@router.post("/doctor/clarifications/{clarification_id}/resolve")
def doctor_resolve_clarification(
    clarification_id: UUID,
    payload: ResolveClarificationInput,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return resolve_doctor_clarification(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        clarification_id=clarification_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        resolution_note=payload.resolution_note,
    )
