"""Phase 8 hospital-scoped Laboratory & Diagnostics API routes."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.models import (
    Appointment,
    DiagnosticAppointment,
    DiagnosticService,
    LaboratoryAlert,
    LaboratoryAttachment,
    LaboratoryDepartment,
    LaboratoryOrder,
    LaboratoryOrderItem,
    LaboratoryReport,
    LaboratoryReportVersion,
    LaboratoryResult,
    LaboratoryResultComponent,
    Patient,
    SpecimenRecord,
    SpecimenStatusHistory,
    TrackingSession,
)
from app.services.laboratory_catalog import (
    create_diagnostic_service,
    create_lab_department,
    list_diagnostic_services,
    list_lab_departments,
    update_diagnostic_service,
)
from app.services.laboratory_orders import (
    cancel_diagnostic_appointment,
    cancel_diagnostic_order,
    cancel_diagnostic_order_item,
    create_diagnostic_order,
    create_diagnostic_resource,
    list_diagnostic_appointments,
    list_diagnostic_resources,
    receive_specimen,
    register_specimen,
    reject_specimen,
    reschedule_diagnostic_appointment,
    schedule_diagnostic_appointment,
    submit_draft_order,
    update_diagnostic_resource,
)
from app.services.laboratory_pdf import render_laboratory_report_pdf
from app.services.laboratory_results import (
    acknowledge_lab_alert,
    amend_laboratory_report,
    read_lab_attachment_bytes,
    release_laboratory_report,
    request_report_amendment,
    review_report_amendment,
    review_result,
    save_result_draft,
    submit_result_for_review,
    upload_lab_attachment,
)
from app.services.laboratory_voice import handle_patient_lab_voice_query, handle_staff_lab_voice_query
from app.services.tracking import hash_tracking_secret, resolve_active_tracking_session

router = APIRouter(prefix="/laboratory", tags=["laboratory"])


class LabDepartmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class DiagnosticServiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=48)
    display_name: str = Field(min_length=1, max_length=160)
    category: str = "general_pathology"
    lab_department_id: UUID | None = None
    billing_service_id: UUID | None = None
    aliases: list[str] = Field(default_factory=list)
    description: str = ""
    is_panel: bool = False
    requires_specimen: bool = True
    requires_appointment: bool = False
    turnaround_minutes: int = 120
    result_format: str = "structured"
    patient_instructions: str | None = None
    reference_schema: list[dict[str, object]] = Field(default_factory=list)
    component_service_ids: list[UUID] = Field(default_factory=list)


class DiagnosticServicePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = None
    description: str | None = None
    turnaround_minutes: int | None = None
    billing_service_id: UUID | None = None
    patient_instructions: str | None = None
    reference_schema: list[dict[str, object]] | None = None
    is_active: bool | None = None


class LabOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    service_ids: list[UUID] = Field(min_length=1)
    appointment_id: UUID | None = None
    encounter_id: UUID | None = None
    ordering_doctor_id: UUID | None = None
    lab_department_id: UUID | None = None
    priority: str = "routine"
    clinical_context: str = ""
    repeat_reason: str | None = None
    submit: bool = True


class CancelReasonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=300)


class DiagnosticResourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    resource_type: str = "room"
    capacity: int = 1
    working_start_hour: int = 0
    working_end_hour: int = 24
    lab_department_id: UUID | None = None
    maintenance_windows: list[dict[str, str]] = Field(default_factory=list)


class DiagnosticResourcePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    capacity: int | None = None
    working_start_hour: int | None = None
    working_end_hour: int | None = None
    lab_department_id: UUID | None = None
    maintenance_windows: list[dict[str, str]] | None = None
    is_active: bool | None = None


class DiagnosticAppointmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduled_start: datetime
    scheduled_end: datetime
    resource_id: UUID | None = None
    notes: str | None = None


class ReportAmendDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=400)
    updated_item_results: list[dict[str, object]] = Field(min_length=1)
    expected_report_version: int | None = None


class ReportAmendReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool
    comment: str | None = None


class SpecimenRegisterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_item_id: UUID
    barcode_value: str | None = None
    assigned_staff_id: UUID | None = None
    replacement_for_specimen_id: UUID | None = None


class SpecimenRejectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=300)
    request_recollection: bool = True


class ResultDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    components: list[dict[str, object]] = Field(default_factory=list)
    summary_text: str | None = None
    is_flagged_abnormal: bool = False
    expected_version: int | None = None
    change_reason: str | None = None


class ResultSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int | None = None


class ResultReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool
    comment: str | None = None
    expected_version: int | None = None


class ReportAmendInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=400)
    updated_item_results: list[dict[str, object]] | None = None


class AlertAckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution_comment: str | None = None


class LabVoiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=500)
    language: str = "en-IN"
    patient_id: UUID | None = None


def _serialize_order(db: Session, order: LaboratoryOrder) -> dict[str, object]:
    pat = db.get(Patient, order.patient_id)
    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).order_by(LaboratoryOrderItem.created_at.asc())).all()
    spcs = db.scalars(select(SpecimenRecord).where(SpecimenRecord.order_id == order.order_id).order_by(SpecimenRecord.created_at.asc())).all()
    rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.order_id == order.order_id))
    dappts = db.scalars(select(DiagnosticAppointment).where(DiagnosticAppointment.order_id == order.order_id)).all()

    item_payloads: list[dict[str, object]] = []
    for it in items:
        res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.order_item_id == it.order_item_id))
        comps = (
            db.scalars(select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id).order_by(LaboratoryResultComponent.sort_order.asc())).all()
            if res is not None
            else []
        )
        item_payloads.append(
            {
                "order_item_id": str(it.order_item_id),
                "service_id": str(it.service_id),
                "service_code": it.service_code_snapshot,
                "service_name": it.service_name_snapshot,
                "is_panel": it.is_panel_snapshot,
                "requires_specimen": it.requires_specimen_snapshot,
                "status": it.status,
                "billing_charge_id": str(it.billing_charge_id) if it.billing_charge_id else None,
                "reference_schema": it.reference_schema_snapshot,
                "result": {
                    "result_id": str(res.result_id),
                    "status": res.status,
                    "current_version": res.current_version,
                    "record_version": res.record_version,
                    "summary_text": res.summary_text,
                    "is_flagged_abnormal": res.is_flagged_abnormal,
                    "reviewer_comment": res.reviewer_comment,
                    "components": [
                        {
                            "component_code": c.component_code,
                            "component_name": c.component_name,
                            "value_type": c.value_type,
                            "numeric_value": str(c.numeric_value) if c.numeric_value is not None else None,
                            "text_value": c.text_value,
                            "unit": c.unit,
                            "reference_range_text": c.reference_range_text,
                            "reference_source": c.reference_source,
                            "flag": c.flag,
                        }
                        for c in comps
                    ],
                }
                if res is not None
                else None,
            }
        )

    return {
        "order_id": str(order.order_id),
        "order_reference": order.order_reference,
        "patient_id": str(order.patient_id),
        "patient_name": pat.full_name if pat else None,
        "patient_mrn": pat.medical_record_number if pat else None,
        "appointment_id": str(order.appointment_id) if order.appointment_id else None,
        "encounter_id": str(order.encounter_id) if order.encounter_id else None,
        "ordering_doctor_id": str(order.ordering_doctor_id) if order.ordering_doctor_id else None,
        "priority": order.priority,
        "clinical_context": order.clinical_context,
        "status": order.status,
        "record_version": order.record_version,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "items": item_payloads,
        "specimens": [
            {
                "specimen_id": str(s.specimen_id),
                "order_item_id": str(s.order_item_id),
                "specimen_reference": s.specimen_reference,
                "barcode_value": s.barcode_value,
                "status": s.status,
                "rejection_reason": s.rejection_reason,
                "replacement_for_specimen_id": str(s.replacement_for_specimen_id) if s.replacement_for_specimen_id else None,
                "registered_at": s.registered_at.isoformat() if s.registered_at else None,
            }
            for s in spcs
        ],
        "diagnostic_appointments": [
            {
                "diagnostic_appointment_id": str(d.diagnostic_appointment_id),
                "resource_id": str(d.resource_id) if d.resource_id else None,
                "scheduled_start": d.scheduled_start.isoformat(),
                "scheduled_end": d.scheduled_end.isoformat(),
                "attendance_status": d.attendance_status,
            }
            for d in dappts
        ],
        "report": {
            "report_id": str(rpt.report_id),
            "report_reference": rpt.report_reference,
            "current_version": rpt.current_version,
            "record_version": rpt.record_version,
            "status": rpt.status,
            "released_at": rpt.released_at.isoformat() if rpt.released_at else None,
            "versions": [
                {
                    "report_version_id": str(v.report_version_id),
                    "version_number": v.version_number,
                    "status": v.status,
                    "amendment_reason": v.amendment_reason,
                    "requested_by_user_id": str(v.requested_by_user_id) if v.requested_by_user_id else None,
                    "diff": v.diff_json,
                    "released_at": v.released_at.isoformat() if v.released_at else None,
                }
                for v in db.scalars(
                    select(LaboratoryReportVersion)
                    .where(LaboratoryReportVersion.report_id == rpt.report_id)
                    .order_by(LaboratoryReportVersion.version_number.desc())
                ).all()
            ],
        }
        if rpt is not None
        else None,
    }


@router.get("/dashboard")
def get_lab_dashboard(
    staff: StaffContext = Depends(require_permission("laboratory:worklist:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hid = staff.hospital.hospital_id
    orders_total = int(db.scalar(select(func.count(LaboratoryOrder.order_id)).where(LaboratoryOrder.hospital_id == hid)) or 0)
    awaiting_reg = int(db.scalar(select(func.count(LaboratoryOrder.order_id)).where(LaboratoryOrder.hospital_id == hid, LaboratoryOrder.status.in_(["ordered", "awaiting_registration", "scheduled"]))) or 0)
    in_progress = int(db.scalar(select(func.count(LaboratoryOrder.order_id)).where(LaboratoryOrder.hospital_id == hid, LaboratoryOrder.status.in_(["registered", "in_progress", "partially_completed"]))) or 0)
    pending_review = int(db.scalar(select(func.count(LaboratoryResult.result_id)).where(LaboratoryResult.hospital_id == hid, LaboratoryResult.status == "submitted")) or 0)
    released = int(db.scalar(select(func.count(LaboratoryReport.report_id)).where(LaboratoryReport.hospital_id == hid, LaboratoryReport.status.in_(["released", "amended"]))) or 0)
    recollections = int(db.scalar(select(func.count(SpecimenRecord.specimen_id)).where(SpecimenRecord.hospital_id == hid, SpecimenRecord.status == "recollection_requested")) or 0)
    unack_alerts = int(db.scalar(select(func.count(LaboratoryAlert.alert_id)).where(LaboratoryAlert.hospital_id == hid, LaboratoryAlert.status.in_(["created", "escalated"]))) or 0)
    return {
        "orders_total": orders_total,
        "awaiting_registration": awaiting_reg,
        "in_progress": in_progress,
        "pending_review": pending_review,
        "released_reports": released,
        "recollection_requests": recollections,
        "unacknowledged_alerts": unack_alerts,
    }


@router.get("/departments")
def get_lab_departments(
    staff: StaffContext = Depends(require_permission("laboratory:catalog:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = list_lab_departments(db, hospital_id=staff.hospital.hospital_id)
    return [{"lab_department_id": str(d.lab_department_id), "code": d.code, "name": d.name, "description": d.description} for d in rows]


@router.post("/departments")
def post_lab_department(
    payload: LabDepartmentInput,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    d = create_lab_department(db, hospital_id=staff.hospital.hospital_id, code=payload.code, name=payload.name, description=payload.description, actor_user_id=staff.user.user_id)
    return {"lab_department_id": str(d.lab_department_id), "code": d.code, "name": d.name}


@router.get("/catalog")
def get_lab_catalog(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    staff: StaffContext = Depends(require_permission("laboratory:catalog:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = list_diagnostic_services(db, hospital_id=staff.hospital.hospital_id, q=q, category=category)
    return [
        {
            "service_id": str(s.service_id),
            "code": s.code,
            "display_name": s.display_name,
            "category": s.category,
            "is_panel": s.is_panel,
            "requires_specimen": s.requires_specimen,
            "requires_appointment": s.requires_appointment,
            "turnaround_minutes": s.turnaround_minutes,
            "result_format": s.result_format,
            "billing_service_id": str(s.billing_service_id) if s.billing_service_id else None,
            "reference_schema": s.reference_schema_json,
            "catalog_version": s.catalog_version,
        }
        for s in rows
    ]


@router.post("/catalog")
def post_lab_catalog_service(
    payload: DiagnosticServiceInput,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    s = create_diagnostic_service(
        db,
        hospital_id=staff.hospital.hospital_id,
        code=payload.code,
        display_name=payload.display_name,
        category=payload.category,
        lab_department_id=payload.lab_department_id,
        billing_service_id=payload.billing_service_id,
        aliases=payload.aliases,
        description=payload.description,
        is_panel=payload.is_panel,
        requires_specimen=payload.requires_specimen,
        requires_appointment=payload.requires_appointment,
        turnaround_minutes=payload.turnaround_minutes,
        result_format=payload.result_format,
        patient_instructions=payload.patient_instructions,
        reference_schema=payload.reference_schema,
        component_service_ids=payload.component_service_ids,
        actor_user_id=staff.user.user_id,
    )
    return {"service_id": str(s.service_id), "code": s.code, "display_name": s.display_name, "catalog_version": s.catalog_version}


@router.patch("/catalog/{service_id}")
def patch_lab_catalog_service(
    service_id: UUID,
    payload: DiagnosticServicePatch,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    s = update_diagnostic_service(
        db,
        hospital_id=staff.hospital.hospital_id,
        service_id=service_id,
        display_name=payload.display_name,
        description=payload.description,
        turnaround_minutes=payload.turnaround_minutes,
        billing_service_id=payload.billing_service_id,
        patient_instructions=payload.patient_instructions,
        reference_schema=payload.reference_schema,
        is_active=payload.is_active,
        actor_user_id=staff.user.user_id,
    )
    return {"service_id": str(s.service_id), "catalog_version": s.catalog_version}


@router.post("/orders")
def post_lab_order(
    payload: LabOrderInput,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("laboratory:order:create")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    order = create_diagnostic_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        patient_id=payload.patient_id,
        service_ids=payload.service_ids,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        appointment_id=payload.appointment_id,
        encounter_id=payload.encounter_id,
        ordering_doctor_id=payload.ordering_doctor_id,
        lab_department_id=payload.lab_department_id,
        priority=payload.priority,
        clinical_context=payload.clinical_context,
        repeat_reason=payload.repeat_reason,
        submit=payload.submit,
    )
    return _serialize_order(db, order)


@router.post("/orders/{order_id}/submit")
def post_submit_draft_order(
    order_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:order:create")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    order = submit_draft_order(db, hospital_id=staff.hospital.hospital_id, order_id=order_id, actor_user_id=staff.user.user_id)
    return _serialize_order(db, order)


@router.get("/orders")
def get_lab_orders(
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    patient_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    stmt = select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == staff.hospital.hospital_id)
    if status:
        stmt = stmt.where(LaboratoryOrder.status == status)
    if priority:
        stmt = stmt.where(LaboratoryOrder.priority == priority)
    if patient_id:
        stmt = stmt.where(LaboratoryOrder.patient_id == patient_id)
    if q and q.strip():
        stmt = stmt.where(LaboratoryOrder.order_reference.ilike(f"%{q.strip()}%"))
    orders = db.scalars(stmt.order_by(LaboratoryOrder.created_at.desc()).offset(offset).limit(limit)).all()
    return [_serialize_order(db, o) for o in orders]


@router.get("/orders/{order_id}")
def get_lab_order_detail(
    order_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == staff.hospital.hospital_id, LaboratoryOrder.order_id == order_id))
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})
    return _serialize_order(db, order)


@router.post("/orders/{order_id}/cancel")
def post_cancel_lab_order(
    order_id: UUID,
    payload: CancelReasonInput,
    staff: StaffContext = Depends(require_permission("laboratory:order:cancel")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    order = cancel_diagnostic_order(db, hospital_id=staff.hospital.hospital_id, order_id=order_id, actor_user_id=staff.user.user_id, reason=payload.reason)
    return _serialize_order(db, order)


@router.post("/order-items/{order_item_id}/cancel")
def post_cancel_lab_item(
    order_item_id: UUID,
    payload: CancelReasonInput,
    staff: StaffContext = Depends(require_permission("laboratory:order:cancel")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    it = cancel_diagnostic_order_item(db, hospital_id=staff.hospital.hospital_id, order_item_id=order_item_id, actor_user_id=staff.user.user_id, reason=payload.reason)
    return {"order_item_id": str(it.order_item_id), "status": it.status}


@router.get("/resources")
def get_diagnostic_resources(
    include_inactive: bool = Query(default=False),
    staff: StaffContext = Depends(require_permission("laboratory:catalog:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = list_diagnostic_resources(db, hospital_id=staff.hospital.hospital_id, active_only=not include_inactive)
    return [
        {
            "resource_id": str(r.resource_id),
            "code": r.code,
            "name": r.name,
            "resource_type": r.resource_type,
            "capacity": r.capacity,
            "working_start_hour": r.working_start_hour,
            "working_end_hour": r.working_end_hour,
            "lab_department_id": str(r.lab_department_id) if r.lab_department_id else None,
            "maintenance_windows": r.maintenance_windows_json or [],
            "is_active": r.is_active,
        }
        for r in rows
    ]


@router.patch("/resources/{resource_id}")
def patch_diagnostic_resource(
    resource_id: UUID,
    payload: DiagnosticResourcePatch,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    r = update_diagnostic_resource(
        db,
        hospital_id=staff.hospital.hospital_id,
        resource_id=resource_id,
        name=payload.name,
        capacity=payload.capacity,
        working_start_hour=payload.working_start_hour,
        working_end_hour=payload.working_end_hour,
        lab_department_id=payload.lab_department_id,
        maintenance_windows=payload.maintenance_windows,
        is_active=payload.is_active,
    )
    return {
        "resource_id": str(r.resource_id),
        "code": r.code,
        "name": r.name,
        "capacity": r.capacity,
        "working_start_hour": r.working_start_hour,
        "working_end_hour": r.working_end_hour,
        "is_active": r.is_active,
    }


@router.get("/appointments")
def get_diagnostic_appointments(
    resource_id: UUID | None = Query(default=None),
    start_after: datetime | None = Query(default=None),
    end_before: datetime | None = Query(default=None),
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = list_diagnostic_appointments(
        db,
        hospital_id=staff.hospital.hospital_id,
        resource_id=resource_id,
        start_after=start_after,
        end_before=end_before,
    )
    out: list[dict[str, object]] = []
    for a in rows:
        ord_row = db.get(LaboratoryOrder, a.order_id)
        pat_row = db.get(Patient, a.patient_id)
        out.append(
            {
                "diagnostic_appointment_id": str(a.diagnostic_appointment_id),
                "order_id": str(a.order_id),
                "order_reference": ord_row.order_reference if ord_row else None,
                "patient_id": str(a.patient_id),
                "patient_name": pat_row.full_name if pat_row else None,
                "resource_id": str(a.resource_id) if a.resource_id else None,
                "scheduled_start": a.scheduled_start.isoformat(),
                "scheduled_end": a.scheduled_end.isoformat(),
                "attendance_status": a.attendance_status,
                "notes": a.notes,
            }
        )
    return out


@router.post("/resources")
def post_diagnostic_resource(
    payload: DiagnosticResourceInput,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    r = create_diagnostic_resource(
        db,
        hospital_id=staff.hospital.hospital_id,
        code=payload.code,
        name=payload.name,
        resource_type=payload.resource_type,
        capacity=payload.capacity,
        working_start_hour=payload.working_start_hour,
        working_end_hour=payload.working_end_hour,
        lab_department_id=payload.lab_department_id,
        maintenance_windows=payload.maintenance_windows,
    )
    return {"resource_id": str(r.resource_id), "code": r.code, "name": r.name, "capacity": r.capacity}


@router.post("/orders/{order_id}/appointments")
def post_schedule_diagnostic_appointment(
    order_id: UUID,
    payload: DiagnosticAppointmentInput,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("laboratory:appointment:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    appt = schedule_diagnostic_appointment(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        scheduled_start=payload.scheduled_start,
        scheduled_end=payload.scheduled_end,
        actor_user_id=staff.user.user_id,
        resource_id=payload.resource_id,
        idempotency_key=idempotency_key,
        notes=payload.notes,
    )
    return {"diagnostic_appointment_id": str(appt.diagnostic_appointment_id), "attendance_status": appt.attendance_status, "resource_id": str(appt.resource_id) if appt.resource_id else None}


@router.post("/appointments/{diagnostic_appointment_id}/reschedule")
def post_reschedule_diagnostic_appointment(
    diagnostic_appointment_id: UUID,
    payload: DiagnosticAppointmentInput,
    staff: StaffContext = Depends(require_permission("laboratory:appointment:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    appt = reschedule_diagnostic_appointment(
        db,
        hospital_id=staff.hospital.hospital_id,
        diagnostic_appointment_id=diagnostic_appointment_id,
        scheduled_start=payload.scheduled_start,
        scheduled_end=payload.scheduled_end,
        actor_user_id=staff.user.user_id,
        resource_id=payload.resource_id,
    )
    return {"diagnostic_appointment_id": str(appt.diagnostic_appointment_id), "scheduled_start": appt.scheduled_start.isoformat(), "scheduled_end": appt.scheduled_end.isoformat()}


@router.post("/appointments/{diagnostic_appointment_id}/cancel")
def post_cancel_diagnostic_appointment(
    diagnostic_appointment_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:appointment:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    appt = cancel_diagnostic_appointment(db, hospital_id=staff.hospital.hospital_id, diagnostic_appointment_id=diagnostic_appointment_id)
    return {"diagnostic_appointment_id": str(appt.diagnostic_appointment_id), "attendance_status": appt.attendance_status}


@router.post("/specimens")
def post_register_specimen(
    payload: SpecimenRegisterInput,
    staff: StaffContext = Depends(require_permission("laboratory:specimen:register")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    spc = register_specimen(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_item_id=payload.order_item_id,
        actor_user_id=staff.user.user_id,
        barcode_value=payload.barcode_value,
        assigned_staff_id=payload.assigned_staff_id,
        replacement_for_specimen_id=payload.replacement_for_specimen_id,
    )
    return {"specimen_id": str(spc.specimen_id), "specimen_reference": spc.specimen_reference, "barcode_value": spc.barcode_value, "status": spc.status}


@router.post("/specimens/{specimen_id}/receive")
def post_receive_specimen(
    specimen_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:specimen:receive")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    spc = receive_specimen(db, hospital_id=staff.hospital.hospital_id, specimen_id=specimen_id, actor_user_id=staff.user.user_id)
    return {"specimen_id": str(spc.specimen_id), "status": spc.status}


@router.post("/specimens/{specimen_id}/reject")
def post_reject_specimen(
    specimen_id: UUID,
    payload: SpecimenRejectInput,
    staff: StaffContext = Depends(require_permission("laboratory:specimen:reject")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    spc = reject_specimen(
        db,
        hospital_id=staff.hospital.hospital_id,
        specimen_id=specimen_id,
        actor_user_id=staff.user.user_id,
        reason=payload.reason,
        request_recollection=payload.request_recollection,
    )
    return {"specimen_id": str(spc.specimen_id), "status": spc.status, "rejection_reason": spc.rejection_reason}


@router.post("/order-items/{order_item_id}/results")
def post_save_result_draft(
    order_item_id: UUID,
    payload: ResultDraftInput,
    staff: StaffContext = Depends(require_permission("laboratory:result:enter")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    res = save_result_draft(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_item_id=order_item_id,
        actor_user_id=staff.user.user_id,
        components=payload.components,
        summary_text=payload.summary_text,
        is_flagged_abnormal=payload.is_flagged_abnormal,
        expected_version=payload.expected_version,
        change_reason=payload.change_reason,
    )
    return {"result_id": str(res.result_id), "status": res.status, "current_version": res.current_version, "record_version": res.record_version}


@router.post("/results/{result_id}/submit")
def post_submit_result(
    result_id: UUID,
    payload: ResultSubmitInput,
    staff: StaffContext = Depends(require_permission("laboratory:result:enter")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    res = submit_result_for_review(db, hospital_id=staff.hospital.hospital_id, result_id=result_id, actor_user_id=staff.user.user_id, expected_version=payload.expected_version)
    return {"result_id": str(res.result_id), "status": res.status, "record_version": res.record_version}


@router.post("/results/{result_id}/review")
def post_review_result(
    result_id: UUID,
    payload: ResultReviewInput,
    staff: StaffContext = Depends(require_permission("laboratory:result:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    res = review_result(
        db,
        hospital_id=staff.hospital.hospital_id,
        result_id=result_id,
        reviewer_user_id=staff.user.user_id,
        approve=payload.approve,
        comment=payload.comment,
        expected_version=payload.expected_version,
    )
    return {"result_id": str(res.result_id), "status": res.status, "record_version": res.record_version}


@router.post("/orders/{order_id}/release")
def post_release_report(
    order_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:report:release")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    rpt = release_laboratory_report(db, hospital_id=staff.hospital.hospital_id, order_id=order_id, actor_user_id=staff.user.user_id)
    return {"report_id": str(rpt.report_id), "report_reference": rpt.report_reference, "current_version": rpt.current_version, "status": rpt.status}


@router.post("/reports/{report_id}/amendments")
def post_request_report_amendment(
    report_id: UUID,
    payload: ReportAmendDraftInput,
    staff: StaffContext = Depends(require_permission("laboratory:report:amend")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    ver = request_report_amendment(
        db,
        hospital_id=staff.hospital.hospital_id,
        report_id=report_id,
        actor_user_id=staff.user.user_id,
        reason=payload.reason,
        updated_item_results=payload.updated_item_results,
        expected_report_version=payload.expected_report_version,
    )
    return {"report_version_id": str(ver.report_version_id), "version_number": ver.version_number, "status": ver.status, "diff": ver.diff_json}


@router.post("/reports/{report_id}/amendments/{version_number}/review")
def post_review_report_amendment(
    report_id: UUID,
    version_number: int,
    payload: ReportAmendReviewInput,
    staff: StaffContext = Depends(require_permission("laboratory:result:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    ver = review_report_amendment(
        db,
        hospital_id=staff.hospital.hospital_id,
        report_id=report_id,
        version_number=version_number,
        reviewer_user_id=staff.user.user_id,
        approve=payload.approve,
        comment=payload.comment,
    )
    return {"report_version_id": str(ver.report_version_id), "version_number": ver.version_number, "status": ver.status}


@router.get("/reports/{report_id}/versions")
def get_report_versions(
    report_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.hospital_id == staff.hospital.hospital_id, LaboratoryReport.report_id == report_id))
    if rpt is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_NOT_FOUND", "message": "Report not found."})
    vers = db.scalars(
        select(LaboratoryReportVersion)
        .where(LaboratoryReportVersion.hospital_id == staff.hospital.hospital_id, LaboratoryReportVersion.report_id == report_id)
        .order_by(LaboratoryReportVersion.version_number.desc())
    ).all()
    return [
        {
            "report_version_id": str(v.report_version_id),
            "version_number": v.version_number,
            "status": v.status,
            "amendment_reason": v.amendment_reason,
            "requested_by_user_id": str(v.requested_by_user_id) if v.requested_by_user_id else None,
            "diff": v.diff_json,
            "released_at": v.released_at.isoformat() if v.released_at else None,
        }
        for v in vers
    ]


@router.post("/reports/{report_id}/amend")
def post_amend_report(
    report_id: UUID,
    payload: ReportAmendInput,
    staff: StaffContext = Depends(require_permission("laboratory:report:amend")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    ver = amend_laboratory_report(
        db,
        hospital_id=staff.hospital.hospital_id,
        report_id=report_id,
        actor_user_id=staff.user.user_id,
        reason=payload.reason,
        updated_item_results=payload.updated_item_results,
    )
    return {
        "report_id": str(report_id),
        "report_version_id": str(ver.report_version_id),
        "version_number": ver.version_number,
        "status": ver.status,
        "diff": ver.diff_json,
    }


@router.get("/reports/{report_id}/pdf")
def get_staff_report_pdf(
    report_id: UUID,
    version: int | None = Query(default=None),
    staff: StaffContext = Depends(require_permission("laboratory:report:download")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_laboratory_report_pdf(db, hospital_id=staff.hospital.hospital_id, report_id=report_id, version_number=version)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.get("/reports/{report_id}/versions")
def get_report_versions(
    report_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    vers = db.scalars(
        select(LaboratoryReportVersion)
        .where(LaboratoryReportVersion.hospital_id == staff.hospital.hospital_id, LaboratoryReportVersion.report_id == report_id)
        .order_by(LaboratoryReportVersion.version_number.desc())
    ).all()
    return [
        {
            "report_version_id": str(v.report_version_id),
            "version_number": v.version_number,
            "status": v.status,
            "amendment_reason": v.amendment_reason,
            "released_at": v.released_at.isoformat() if v.released_at else None,
            "snapshot": v.snapshot_json,
        }
        for v in vers
    ]


@router.get("/alerts")
def get_lab_alerts(
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.scalars(
        select(LaboratoryAlert)
        .where(LaboratoryAlert.hospital_id == staff.hospital.hospital_id)
        .order_by(LaboratoryAlert.created_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "alert_id": str(a.alert_id),
            "order_id": str(a.order_id),
            "report_id": str(a.report_id) if a.report_id else None,
            "patient_id": str(a.patient_id),
            "severity": a.severity,
            "alert_code": a.alert_code,
            "message": a.message,
            "status": a.status,
            "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
            "resolution_comment": a.resolution_comment,
        }
        for a in rows
    ]


@router.post("/alerts/{alert_id}/acknowledge")
def post_ack_lab_alert(
    alert_id: UUID,
    payload: AlertAckInput,
    staff: StaffContext = Depends(require_permission("laboratory:alert:acknowledge")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    a = acknowledge_lab_alert(
        db,
        hospital_id=staff.hospital.hospital_id,
        alert_id=alert_id,
        actor_user_id=staff.user.user_id,
        resolution_comment=payload.resolution_comment,
    )
    return {"alert_id": str(a.alert_id), "status": a.status}


class AttachmentUploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_item_id: UUID | None = None
    filename: str = Field(min_length=1, max_length=200)
    content_type: str = Field(default="application/pdf")
    content_base64: str = Field(min_length=1)


@router.post("/orders/{order_id}/attachments")
def post_upload_lab_attachment(
    order_id: UUID,
    payload: AttachmentUploadInput,
    staff: StaffContext = Depends(require_permission("laboratory:result:enter")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        raw = base64.b64decode(payload.content_base64, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_BASE64", "message": "Invalid attachment payload."}) from exc
    att = upload_lab_attachment(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        order_item_id=payload.order_item_id,
        filename=payload.filename,
        content_type=payload.content_type,
        raw_bytes=raw,
        actor_user_id=staff.user.user_id,
    )
    return {"attachment_id": str(att.attachment_id), "filename": att.filename, "byte_size": att.byte_size}


@router.get("/attachments/{attachment_id}")
def get_download_lab_attachment(
    attachment_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:report:download")),
    db: Session = Depends(get_db),
) -> Response:
    att, raw = read_lab_attachment_bytes(db, hospital_id=staff.hospital.hospital_id, attachment_id=attachment_id)
    return Response(content=raw, media_type=att.content_type, headers={"Cache-Control": "no-store"})


@router.get("/patients/{patient_id}/history")
def get_patient_lab_history(
    patient_id: UUID,
    staff: StaffContext = Depends(require_permission("laboratory:order:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hid = staff.hospital.hospital_id
    orders = db.scalars(
        select(LaboratoryOrder)
        .where(LaboratoryOrder.hospital_id == hid, LaboratoryOrder.patient_id == patient_id)
        .order_by(LaboratoryOrder.created_at.desc())
    ).all()
    alerts = db.scalars(
        select(LaboratoryAlert)
        .where(LaboratoryAlert.hospital_id == hid, LaboratoryAlert.patient_id == patient_id)
        .order_by(LaboratoryAlert.created_at.desc())
    ).all()
    return {
        "orders": [_serialize_order(db, o) for o in orders],
        "alerts": [
            {"alert_id": str(a.alert_id), "severity": a.severity, "message": a.message, "status": a.status}
            for a in alerts
        ],
    }


@router.post("/voice-query")
def post_staff_lab_voice(
    payload: LabVoiceInput,
    staff: StaffContext = Depends(require_permission("laboratory:catalog:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return handle_staff_lab_voice_query(
        db,
        hospital_id=staff.hospital.hospital_id,
        transcript=payload.transcript,
        language=payload.language,
        patient_id=payload.patient_id,
    )


def _resolve_patient_tracking(
    db: Session,
    *,
    tracking_session: str,
    hospital_id: UUID | None,
    settings: Settings,
) -> tuple[TrackingSession, Appointment]:
    cleaned = tracking_session.strip()
    resolved_hid = hospital_id
    if resolved_hid is None and cleaned:
        t_row = db.scalar(select(TrackingSession).where(TrackingSession.session_token_hash == hash_tracking_secret(cleaned)))
        resolved_hid = t_row.hospital_id if t_row is not None else settings.hospital_id
    elif resolved_hid is None:
        resolved_hid = settings.hospital_id
    sess, _cred = resolve_active_tracking_session(db, hospital_id=resolved_hid, session_token=tracking_session)
    appt = db.scalar(select(Appointment).where(Appointment.hospital_id == sess.hospital_id, Appointment.appointment_id == sess.appointment_id))
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment not found."})
    return sess, appt


@router.get("/patient/summary")
def get_patient_tracking_diagnostics(
    response: Response,
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    hid = sess.hospital_id
    orders = db.scalars(
        select(LaboratoryOrder)
        .where(LaboratoryOrder.hospital_id == hid, LaboratoryOrder.patient_id == appt.patient_id, LaboratoryOrder.appointment_id == appt.appointment_id)
        .order_by(LaboratoryOrder.created_at.desc())
    ).all()
    order_ids = [o.order_id for o in orders]
    reports = (
        db.scalars(
            select(LaboratoryReport)
            .where(LaboratoryReport.hospital_id == hid, LaboratoryReport.order_id.in_(order_ids), LaboratoryReport.status.in_(["released", "amended"]))
            .order_by(LaboratoryReport.released_at.desc())
        ).all()
        if order_ids
        else []
    )
    out_orders: list[dict[str, object]] = []
    for o in orders:
        items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == o.order_id)).all()
        dappts = db.scalars(select(DiagnosticAppointment).where(DiagnosticAppointment.order_id == o.order_id)).all()
        rpt = next((r for r in reports if r.order_id == o.order_id), None)
        out_orders.append(
            {
                "order_id": str(o.order_id),
                "order_reference": o.order_reference,
                "status": o.status,
                "priority": o.priority,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "services": [{"service_name": i.service_name_snapshot, "status": i.status} for i in items],
                "diagnostic_appointments": [{"scheduled_start": d.scheduled_start.isoformat(), "attendance_status": d.attendance_status} for d in dappts],
                "report": {
                    "report_id": str(rpt.report_id),
                    "report_reference": rpt.report_reference,
                    "current_version": rpt.current_version,
                    "status": rpt.status,
                    "released_at": rpt.released_at.isoformat() if rpt.released_at else None,
                }
                if rpt is not None
                else None,
            }
        )
    return {"appointment_id": str(appt.appointment_id), "orders": out_orders}


@router.get("/patient/reports/{report_id}/pdf")
def get_patient_report_pdf(
    report_id: UUID,
    tracking_session: str = Query(...),
    version: int | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    sess, appt = _resolve_patient_tracking(db, tracking_session=tracking_session, hospital_id=None, settings=settings)
    rpt = db.scalar(
        select(LaboratoryReport).where(
            LaboratoryReport.hospital_id == sess.hospital_id,
            LaboratoryReport.report_id == report_id,
            LaboratoryReport.patient_id == appt.patient_id,
            LaboratoryReport.appointment_id == appt.appointment_id,
            LaboratoryReport.status.in_(["released", "amended"]),
        )
    )
    if rpt is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_NOT_FOUND", "message": "Released diagnostic report not found for this appointment."})
    pdf = render_laboratory_report_pdf(db, hospital_id=sess.hospital_id, report_id=rpt.report_id, version_number=version)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/patient/voice-query")
def post_patient_lab_voice(
    payload: LabVoiceInput,
    response: Response,
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    return handle_patient_lab_voice_query(
        db,
        hospital_id=sess.hospital_id,
        patient_id=appt.patient_id,
        appointment_id=appt.appointment_id,
        transcript=payload.transcript,
        language=payload.language,
    )
