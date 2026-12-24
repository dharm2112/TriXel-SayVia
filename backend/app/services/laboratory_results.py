"""Phase 8.8-8.11 & 8.17 structured lab results, review/release, amendments, alerts, and private attachments."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
from io import BytesIO
import math
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Department, Doctor
from app.models.identity import StaffUser
from app.models.laboratory import (
    LaboratoryAlert,
    LaboratoryAttachment,
    LaboratoryDepartment,
    LaboratoryOrder,
    LaboratoryOrderItem,
    LaboratoryReport,
    LaboratoryReportVersion,
    LaboratoryResult,
    LaboratoryResultComponent,
    LaboratoryResultVersion,
)
from app.models.patient import Patient
from app.models.tracking import AppointmentNotificationPreference, NotificationOutbox
from app.services.audit import record_audit_event
from app.services.laboratory_catalog import next_lab_ref
from app.services.laboratory_orders import emit_lab_ws_event, recompute_order_status

_ALLOWED_MIME = {"application/pdf", "image/png", "image/jpeg"}
_MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def _attachment_root() -> Path:
    base = Path(os.getenv("LAB_STORAGE_DIR") or (Path(tempfile.gettempdir()) / "sayvia_lab_storage"))
    base.mkdir(parents=True, exist_ok=True)
    return base


def _parse_numeric_component(val: object, code: str) -> Decimal:
    if isinstance(val, bool) or val is None:
        raise HTTPException(status_code=422, detail={"code": "INVALID_RESULT_VALUE", "message": f"Component '{code}' requires a numeric value."})
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        raise HTTPException(status_code=422, detail={"code": "INVALID_RESULT_VALUE", "message": f"Component '{code}' cannot be NaN or Infinity."})
    s = str(val).strip()
    if not s or s.lower() in {"nan", "inf", "-inf", "+inf", "infinity", "-infinity"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_RESULT_VALUE", "message": f"Component '{code}' cannot be NaN or Infinity."})
    try:
        d = Decimal(s)
    except InvalidOperation as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_RESULT_VALUE", "message": f"Component '{code}' has invalid decimal value '{s}'."}) from exc
    if not d.is_finite():
        raise HTTPException(status_code=422, detail={"code": "INVALID_RESULT_VALUE", "message": f"Component '{code}' must be finite."})
    return d.quantize(Decimal("0.0001"))


def save_result_draft(
    db: Session,
    *,
    hospital_id: UUID,
    order_item_id: UUID,
    actor_user_id: UUID,
    components: list[dict[str, object]] | None = None,
    summary_text: str | None = None,
    is_flagged_abnormal: bool = False,
    expected_version: int | None = None,
    change_reason: str | None = None,
) -> LaboratoryResult:
    item = db.scalar(
        select(LaboratoryOrderItem)
        .where(LaboratoryOrderItem.hospital_id == hospital_id, LaboratoryOrderItem.order_item_id == order_item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ITEM_NOT_FOUND", "message": "Order item not found."})
    if item.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ITEM_CANCELLED", "message": "Cannot enter results for a cancelled item."})

    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == item.order_id).with_for_update())
    assert order is not None

    res = db.scalar(
        select(LaboratoryResult)
        .where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.order_item_id == item.order_item_id)
        .with_for_update()
    )
    if res is not None:
        if expected_version is not None and res.record_version != expected_version:
            raise HTTPException(status_code=409, detail={"code": "STALE_RESULT_VERSION", "message": "Result was modified concurrently. Refresh and retry."})
        if res.status in {"verified", "released"}:
            raise HTTPException(status_code=409, detail={"code": "RESULT_LOCKED", "message": "Verified or released result cannot be edited directly; use amendment."})
    else:
        res = LaboratoryResult(
            hospital_id=hospital_id,
            order_id=order.order_id,
            order_item_id=item.order_item_id,
            patient_id=order.patient_id,
            status="draft",
            current_version=0,
            entered_by_user_id=actor_user_id,
        )
        db.add(res)
        db.flush()

    # Validate components against schema snapshot if configured
    schema_list = list(item.reference_schema_snapshot or [])
    schema_by_code = {str(s.get("code") or "").strip().upper(): s for s in schema_list if isinstance(s, dict)}
    provided_codes: set[str] = set()

    # Replace current components
    old_comps = db.scalars(select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id)).all()
    for oc in old_comps:
        db.delete(oc)
    db.flush()

    snapshot_comps: list[dict[str, object]] = []
    for idx, raw in enumerate(components or []):
        c_code = str(raw.get("component_code") or f"COMP_{idx+1}").strip().upper()
        c_name = str(raw.get("component_name") or c_code).strip()
        vtype = str(raw.get("value_type") or "numeric").strip().lower()
        if vtype not in {"numeric", "text", "qualitative"}:
            raise HTTPException(status_code=422, detail={"code": "INVALID_COMPONENT_TYPE", "message": f"Unsupported value_type '{vtype}'."})

        schema_def = schema_by_code.get(c_code)
        unit = str(raw.get("unit") or (schema_def.get("unit") if schema_def else "") or "").strip() or None
        if schema_def and schema_def.get("unit") and unit and unit != str(schema_def.get("unit")).strip():
            raise HTTPException(
                status_code=422,
                detail={"code": "UNIT_MISMATCH", "message": f"Component '{c_code}' requires approved unit '{schema_def.get('unit')}'."},
            )

        num_val: Decimal | None = None
        txt_val: str | None = None
        if vtype == "numeric":
            num_val = _parse_numeric_component(raw.get("numeric_value"), c_code)
        else:
            txt_val = str(raw.get("text_value") or "").strip()
            if not txt_val:
                raise HTTPException(status_code=422, detail={"code": "EMPTY_RESULT_VALUE", "message": f"Component '{c_code}' requires a text value."})

        ref_range = str(raw.get("reference_range_text") or (schema_def.get("reference_range_text") if schema_def else "") or "").strip() or None
        ref_src = str(raw.get("reference_source") or (schema_def.get("reference_source") if schema_def else "") or "").strip() or None
        flag = str(raw.get("flag") or "").strip() or None
        provided_codes.add(c_code)

        comp = LaboratoryResultComponent(
            hospital_id=hospital_id,
            result_id=res.result_id,
            component_code=c_code,
            component_name=c_name,
            value_type=vtype,
            numeric_value=num_val,
            text_value=txt_val,
            unit=unit,
            reference_range_text=ref_range,
            reference_source=ref_src,
            flag=flag,
            sort_order=idx,
        )
        db.add(comp)
        snapshot_comps.append(
            {
                "component_code": c_code,
                "component_name": c_name,
                "value_type": vtype,
                "numeric_value": str(num_val) if num_val is not None else None,
                "text_value": txt_val,
                "unit": unit,
                "reference_range_text": ref_range,
                "reference_source": ref_src,
                "flag": flag,
            }
        )

    res.summary_text = summary_text.strip() if summary_text else None
    res.is_flagged_abnormal = bool(is_flagged_abnormal)
    res.entered_by_user_id = actor_user_id
    res.status = "draft"
    res.current_version += 1
    res.record_version += 1

    db.add(
        LaboratoryResultVersion(
            hospital_id=hospital_id,
            result_id=res.result_id,
            version_number=res.current_version,
            status="draft",
            snapshot_json={"summary_text": res.summary_text, "is_flagged_abnormal": res.is_flagged_abnormal, "components": snapshot_comps},
            change_reason=change_reason,
            actor_user_id=actor_user_id,
        )
    )
    if item.status in {"ordered", "awaiting_registration", "registered", "recollection_requested"}:
        item.status = "in_progress"
    recompute_order_status(db, order)
    db.commit()
    db.refresh(res)
    return res


def submit_result_for_review(
    db: Session,
    *,
    hospital_id: UUID,
    result_id: UUID,
    actor_user_id: UUID,
    expected_version: int | None = None,
) -> LaboratoryResult:
    res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.result_id == result_id).with_for_update())
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_RESULT_NOT_FOUND", "message": "Result not found."})
    if expected_version is not None and res.record_version != expected_version:
        raise HTTPException(status_code=409, detail={"code": "STALE_RESULT_VERSION", "message": "Result version mismatch."})

    item = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_item_id == res.order_item_id).with_for_update())
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == res.order_id).with_for_update())
    assert item is not None and order is not None
    if item.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ITEM_CANCELLED", "message": "Cannot submit result for cancelled item."})

    comps = db.scalars(select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id)).all()
    if not comps and not (res.summary_text and res.summary_text.strip()):
        raise HTTPException(status_code=422, detail={"code": "EMPTY_RESULT", "message": "At least one result component or summary narrative is required."})

    # Enforce mandatory schema components if configured
    required_codes = {
        str(s.get("code") or "").strip().upper()
        for s in (item.reference_schema_snapshot or [])
        if isinstance(s, dict) and s.get("required")
    }
    present_codes = {c.component_code.upper() for c in comps}
    missing = required_codes - present_codes
    if missing:
        raise HTTPException(status_code=422, detail={"code": "MISSING_REQUIRED_COMPONENTS", "message": f"Missing required components: {sorted(missing)}"})

    res.status = "submitted"
    res.submitted_by_user_id = actor_user_id
    res.submitted_at = datetime.now(timezone.utc)
    res.record_version += 1
    item.status = "pending_review"
    recompute_order_status(db, order)
    db.commit()
    db.refresh(res)
    emit_lab_ws_event(
        hospital_id,
        "laboratory.result_submitted",
        {"order_id": str(order.order_id), "result_id": str(res.result_id), "order_item_id": str(item.order_item_id)},
        appointment_id=order.appointment_id,
    )
    return res


def review_result(
    db: Session,
    *,
    hospital_id: UUID,
    result_id: UUID,
    reviewer_user_id: UUID,
    approve: bool,
    comment: str | None = None,
    expected_version: int | None = None,
    enforce_separation_of_duties: bool = True,
) -> LaboratoryResult:
    res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.result_id == result_id).with_for_update())
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_RESULT_NOT_FOUND", "message": "Result not found."})
    if expected_version is not None and res.record_version != expected_version:
        raise HTTPException(status_code=409, detail={"code": "STALE_RESULT_VERSION", "message": "Stale result version; refresh before reviewing."})
    if res.status != "submitted":
        raise HTTPException(status_code=409, detail={"code": "RESULT_NOT_SUBMITTED", "message": f"Result in '{res.status}' cannot be reviewed."})

    if enforce_separation_of_duties and res.entered_by_user_id == reviewer_user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "SEPARATION_OF_DUTIES", "message": "Result author cannot approve or review their own submitted result."},
        )

    item = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_item_id == res.order_item_id).with_for_update())
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == res.order_id).with_for_update())
    assert item is not None and order is not None
    if item.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ITEM_CANCELLED", "message": "Cannot review cancelled item."})

    now = datetime.now(timezone.utc)
    res.reviewed_by_user_id = reviewer_user_id
    res.reviewer_comment = comment.strip()[:500] if comment else None
    if approve:
        res.status = "verified"
        res.approved_by_user_id = reviewer_user_id
        res.verified_at = now
        item.status = "verified"
    else:
        if not res.reviewer_comment:
            raise HTTPException(status_code=422, detail={"code": "CORRECTION_COMMENT_REQUIRED", "message": "Reviewer comment is required when requesting correction."})
        res.status = "correction_requested"
        item.status = "in_progress"
    res.record_version += 1
    recompute_order_status(db, order)
    db.commit()
    db.refresh(res)
    if approve:
        emit_lab_ws_event(
            hospital_id,
            "laboratory.report_verified",
            {"order_id": str(order.order_id), "result_id": str(res.result_id)},
            appointment_id=order.appointment_id,
        )
    else:
        emit_lab_ws_event(
            hospital_id,
            "laboratory.review_requested",
            {"order_id": str(order.order_id), "result_id": str(res.result_id), "correction_requested": True},
            appointment_id=order.appointment_id,
        )
    return res


def _build_report_snapshot(db: Session, *, hospital_id: UUID, order: LaboratoryOrder, items: list[LaboratoryOrderItem], reviewer_id: UUID | None) -> dict[str, object]:
    pat = db.get(Patient, order.patient_id)
    doc = db.get(Doctor, order.ordering_doctor_id) if order.ordering_doctor_id else None
    dept = db.get(LaboratoryDepartment, order.lab_department_id) if order.lab_department_id else None
    rev_user = db.get(StaffUser, reviewer_id) if reviewer_id else None

    item_snaps: list[dict[str, object]] = []
    for it in items:
        if it.status == "cancelled":
            continue
        res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.order_item_id == it.order_item_id))
        comps = (
            db.scalars(select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id).order_by(LaboratoryResultComponent.sort_order.asc())).all()
            if res is not None
            else []
        )
        item_snaps.append(
            {
                "order_item_id": str(it.order_item_id),
                "service_code": it.service_code_snapshot,
                "service_name": it.service_name_snapshot,
                "catalog_version": it.catalog_version_snapshot,
                "summary_text": res.summary_text if res else None,
                "is_flagged_abnormal": res.is_flagged_abnormal if res else False,
                "verified_at": res.verified_at.isoformat() if res and res.verified_at else None,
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
        )

    return {
        "order_reference": order.order_reference,
        "patient_id": str(order.patient_id),
        "patient_name": pat.full_name if pat else "Patient",
        "patient_mrn": pat.medical_record_number if pat else None,
        "patient_dob": pat.date_of_birth.isoformat() if pat and pat.date_of_birth else None,
        "patient_gender": pat.gender if pat else None,
        "ordering_doctor_name": doc.display_name if doc else None,
        "lab_department_name": dept.name if dept else "Diagnostics",
        "reviewer_name": rev_user.display_name if rev_user else None,
        "clinical_context": order.clinical_context,
        "items": item_snaps,
    }


def _enqueue_lab_notification(
    db: Session,
    *,
    hospital_id: UUID,
    order: LaboratoryOrder,
    report: LaboratoryReport,
    version_number: int,
    event_kind: str,
) -> None:
    if order.appointment_id is None:
        return
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == order.appointment_id,
            AppointmentNotificationPreference.email_verified.is_(True),
            AppointmentNotificationPreference.consent_enabled.is_(True),
        )
    )
    if pref is None or not pref.email_encrypted:
        return
    event_key = f"lab_report:{report.report_id}:v{version_number}:{event_kind}"
    if db.scalar(select(NotificationOutbox).where(NotificationOutbox.event_key == event_key)) is not None:
        return
    db.add(
        NotificationOutbox(
            hospital_id=hospital_id,
            appointment_id=order.appointment_id,
            event_type=f"laboratory.{event_kind}",
            event_key=event_key,
            status="pending",
            payload_json={
                "report_reference": report.report_reference,
                "order_reference": order.order_reference,
                "version": version_number,
                "note": "Your diagnostic report is available on your SayVia tracker.",
            },
        )
    )


def release_laboratory_report(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
) -> LaboratoryReport:
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})
    if order.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ORDER_CANCELLED", "message": "Cannot release a cancelled order."})

    existing_rpt = db.scalar(
        select(LaboratoryReport).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.order_id == order.order_id).with_for_update()
    )
    if existing_rpt is not None and existing_rpt.status in {"released", "amended"}:
        return existing_rpt

    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).with_for_update()).all()
    active_items = [i for i in items if i.status != "cancelled"]
    if not active_items:
        raise HTTPException(status_code=409, detail={"code": "NO_ACTIVE_ITEMS", "message": "Order has no active items to release."})

    for it in active_items:
        if it.status != "verified":
            raise HTTPException(
                status_code=409,
                detail={"code": "ITEMS_NOT_VERIFIED", "message": f"Item '{it.service_name_snapshot}' is '{it.status}' and must be verified before release."},
            )

    now = datetime.now(timezone.utc)
    rpt_ref = next_lab_ref(db, hospital_id, "RPT", "SV-RPT")
    rpt = existing_rpt or LaboratoryReport(
        hospital_id=hospital_id,
        order_id=order.order_id,
        patient_id=order.patient_id,
        appointment_id=order.appointment_id,
        report_reference=rpt_ref,
        current_version=1,
        status="released",
        released_by_user_id=actor_user_id,
        released_at=now,
    )
    if existing_rpt is None:
        db.add(rpt)
        db.flush()
    else:
        rpt.status = "released"
        rpt.released_by_user_id = actor_user_id
        rpt.released_at = now
        rpt.record_version += 1

    snap = _build_report_snapshot(db, hospital_id=hospital_id, order=order, items=active_items, reviewer_id=actor_user_id)
    ver = LaboratoryReportVersion(
        hospital_id=hospital_id,
        report_id=rpt.report_id,
        version_number=rpt.current_version,
        status="released",
        snapshot_json=snap,
        verified_by_user_id=actor_user_id,
        released_by_user_id=actor_user_id,
        released_at=now,
    )
    db.add(ver)
    db.flush()

    any_abnormal = False
    for it in active_items:
        it.status = "released"
        res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.order_item_id == it.order_item_id).with_for_update())
        if res is not None:
            res.status = "released"
            res.released_at = now
            if res.is_flagged_abnormal:
                any_abnormal = True

    order.status = "released"
    order.record_version += 1

    if any_abnormal:
        doc_user_id = None
        if order.ordering_doctor_id:
            from app.models.clinical import DoctorStaffAssignment

            dsa = db.scalar(
                select(DoctorStaffAssignment).where(
                    DoctorStaffAssignment.hospital_id == hospital_id,
                    DoctorStaffAssignment.doctor_id == order.ordering_doctor_id,
                    DoctorStaffAssignment.is_active.is_(True),
                )
            )
            if dsa is not None:
                doc_user_id = dsa.user_id
        db.add(
            LaboratoryAlert(
                hospital_id=hospital_id,
                order_id=order.order_id,
                report_id=rpt.report_id,
                report_version_id=ver.report_version_id,
                patient_id=order.patient_id,
                severity="high",
                alert_code="ABNORMAL_LAB_RESULT",
                message=f"Flagged diagnostic report {rpt.report_reference} released for clinical review.",
                assigned_user_id=doc_user_id,
                status="created",
            )
        )

    _enqueue_lab_notification(db, hospital_id=hospital_id, order=order, report=rpt, version_number=rpt.current_version, event_kind="report_released")
    record_audit_event(
        db,
        "laboratory.report.released",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_report",
        target_id=rpt.report_id,
        details={"report_reference": rpt.report_reference, "version": rpt.current_version},
        commit=False,
    )
    db.commit()
    db.refresh(rpt)
    emit_lab_ws_event(
        hospital_id,
        "laboratory.report_released",
        {"order_id": str(order.order_id), "report_id": str(rpt.report_id), "report_reference": rpt.report_reference, "version": rpt.current_version},
        appointment_id=order.appointment_id,
        doctor_id=order.ordering_doctor_id,
    )
    if any_abnormal:
        emit_lab_ws_event(
            hospital_id,
            "laboratory.alert_created",
            {"order_id": str(order.order_id), "report_id": str(rpt.report_id)},
            appointment_id=order.appointment_id,
            doctor_id=order.ordering_doctor_id,
        )
    return rpt


def _validate_and_normalize_amendment_updates(
    db: Session,
    *,
    hospital_id: UUID,
    order: LaboratoryOrder,
    items: list[LaboratoryOrderItem],
    updated_item_results: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Validate all amendment updates before mutating any row, returning normalized updates + before/after diffs."""
    items_by_id = {it.order_item_id: it for it in items}
    normalized: list[dict[str, object]] = []
    diffs: list[dict[str, object]] = []

    for upd in updated_item_results:
        try:
            iid = UUID(str(upd.get("order_item_id") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "INVALID_ORDER_ITEM_ID", "message": "Invalid order_item_id in amendment."}) from exc

        it = items_by_id.get(iid)
        if it is None or it.hospital_id != hospital_id or it.order_id != order.order_id:
            raise HTTPException(
                status_code=404,
                detail={"code": "LAB_ITEM_OUT_OF_SCOPE", "message": f"Order item '{iid}' does not belong to this report/order."},
            )
        if it.status == "cancelled":
            raise HTTPException(status_code=409, detail={"code": "ITEM_CANCELLED", "message": "Cannot amend a cancelled order item."})

        res = db.scalar(
            select(LaboratoryResult)
            .where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.order_item_id == it.order_item_id)
            .with_for_update()
        )
        if res is None:
            raise HTTPException(status_code=404, detail={"code": "LAB_RESULT_NOT_FOUND", "message": f"No result exists for order item '{iid}'."})

        schema_list = list(it.reference_schema_snapshot or [])
        schema_by_code = {str(s.get("code") or "").strip().upper(): s for s in schema_list if isinstance(s, dict)}
        required_codes = {k for k, v in schema_by_code.items() if v.get("required")}

        old_comps = db.scalars(
            select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id).order_by(LaboratoryResultComponent.sort_order.asc())
        ).all()
        old_snap = {
            "summary_text": res.summary_text,
            "components": [
                {"code": c.component_code, "numeric_value": str(c.numeric_value) if c.numeric_value is not None else None, "text_value": c.text_value, "unit": c.unit}
                for c in old_comps
            ],
        }

        new_summary = str(upd["summary_text"]).strip() if "summary_text" in upd and upd["summary_text"] is not None else res.summary_text
        raw_comps = upd.get("components")
        norm_comps: list[dict[str, object]] = []
        seen_codes: set[str] = set()
        if raw_comps is not None:
            if not isinstance(raw_comps, list):
                raise HTTPException(status_code=422, detail={"code": "INVALID_COMPONENTS", "message": "components must be a list."})
            for idx, raw in enumerate(raw_comps):
                c_code = str(raw.get("component_code") or f"COMP_{idx+1}").strip().upper()
                if c_code in seen_codes:
                    raise HTTPException(status_code=422, detail={"code": "DUPLICATE_COMPONENT", "message": f"Duplicate component '{c_code}'."})
                seen_codes.add(c_code)
                if schema_by_code and c_code not in schema_by_code:
                    raise HTTPException(status_code=422, detail={"code": "UNSUPPORTED_COMPONENT", "message": f"Unsupported component '{c_code}' for {it.service_code_snapshot}."})
                schema_def = schema_by_code.get(c_code)
                c_name = str(raw.get("component_name") or (schema_def.get("name") if schema_def else c_code) or c_code).strip()
                vtype = str(raw.get("value_type") or "numeric").strip().lower()
                if vtype not in {"numeric", "text", "qualitative"}:
                    raise HTTPException(status_code=422, detail={"code": "INVALID_COMPONENT_TYPE", "message": f"Unsupported value_type '{vtype}'."})
                unit = str(raw.get("unit") or (schema_def.get("unit") if schema_def else "") or "").strip() or None
                if schema_def and schema_def.get("unit") and unit and unit != str(schema_def.get("unit")).strip():
                    raise HTTPException(status_code=422, detail={"code": "UNIT_MISMATCH", "message": f"Component '{c_code}' requires unit '{schema_def.get('unit')}'."})
                num_val = _parse_numeric_component(raw.get("numeric_value"), c_code) if vtype == "numeric" else None
                txt_val = str(raw.get("text_value") or "").strip() if vtype != "numeric" else None
                if vtype != "numeric" and not txt_val:
                    raise HTTPException(status_code=422, detail={"code": "EMPTY_RESULT_VALUE", "message": f"Component '{c_code}' requires text_value."})
                norm_comps.append(
                    {
                        "component_code": c_code,
                        "component_name": c_name,
                        "value_type": vtype,
                        "numeric_value": num_val,
                        "text_value": txt_val,
                        "unit": unit,
                        "reference_range_text": str(raw.get("reference_range_text") or (schema_def.get("reference_range_text") if schema_def else "") or "").strip() or None,
                        "reference_source": str(raw.get("reference_source") or (schema_def.get("reference_source") if schema_def else "") or "").strip() or None,
                        "flag": str(raw.get("flag") or "").strip() or None,
                    }
                )
            missing = required_codes - seen_codes
            if missing:
                raise HTTPException(status_code=422, detail={"code": "MISSING_REQUIRED_COMPONENTS", "message": f"Missing required components: {sorted(missing)}"})

        new_snap = {
            "summary_text": new_summary,
            "components": [
                {"code": c["component_code"], "numeric_value": str(c["numeric_value"]) if c["numeric_value"] is not None else None, "text_value": c["text_value"], "unit": c["unit"]}
                for c in norm_comps
            ]
            if raw_comps is not None
            else old_snap["components"],
        }
        if new_snap == old_snap:
            raise HTTPException(status_code=422, detail={"code": "NO_MEANINGFUL_CHANGE", "message": "Amendment contains no actual changes to result values or summary."})

        normalized.append({"result": res, "item": it, "summary_text": new_summary, "components": norm_comps if raw_comps is not None else None})
        diffs.append({"order_item_id": str(it.order_item_id), "service_name": it.service_name_snapshot, "before": old_snap, "after": new_snap})

    return normalized, diffs


def request_report_amendment(
    db: Session,
    *,
    hospital_id: UUID,
    report_id: UUID,
    actor_user_id: UUID,
    reason: str,
    updated_item_results: list[dict[str, object]],
    expected_report_version: int | None = None,
) -> LaboratoryReportVersion:
    if not reason or len(reason.strip()) < 5:
        raise HTTPException(status_code=422, detail={"code": "AMENDMENT_REASON_REQUIRED", "message": "Amendment reason (min 5 chars) is required."})
    if not updated_item_results:
        raise HTTPException(status_code=422, detail={"code": "EMPTY_AMENDMENT", "message": "Amendment must include updated item results."})

    rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.report_id == report_id).with_for_update())
    if rpt is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_NOT_FOUND", "message": "Report not found."})
    if expected_report_version is not None and rpt.record_version != expected_report_version:
        raise HTTPException(status_code=409, detail={"code": "STALE_REPORT_VERSION", "message": "Report version changed concurrently."})

    pending_draft = db.scalar(
        select(LaboratoryReportVersion).where(
            LaboratoryReportVersion.hospital_id == hospital_id,
            LaboratoryReportVersion.report_id == rpt.report_id,
            LaboratoryReportVersion.status.in_(["draft", "correction_requested"]),
        )
    )
    if pending_draft is not None:
        raise HTTPException(status_code=409, detail={"code": "AMENDMENT_ALREADY_PENDING", "message": "An amendment draft is already pending review."})

    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == rpt.order_id).with_for_update())
    assert order is not None
    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).with_for_update()).all()

    normalized, diffs = _validate_and_normalize_amendment_updates(
        db, hospital_id=hospital_id, order=order, items=items, updated_item_results=updated_item_results
    )

    draft_ver_num = rpt.current_version + 1
    draft_snap = _build_report_snapshot(db, hospital_id=hospital_id, order=order, items=[i for i in items if i.status != "cancelled"], reviewer_id=None)
    # Apply proposed changes inside draft snapshot only (original released snapshot & DB results untouched until approval!)
    upd_by_item = {str(u["item"].order_item_id): u for u in normalized}
    for it_snap in draft_snap.get("items", []):
        if isinstance(it_snap, dict) and str(it_snap.get("order_item_id")) in upd_by_item:
            u = upd_by_item[str(it_snap["order_item_id"])]
            it_snap["summary_text"] = u["summary_text"]
            if u["components"] is not None:
                it_snap["components"] = [
                    {
                        "component_code": c["component_code"],
                        "component_name": c["component_name"],
                        "value_type": c["value_type"],
                        "numeric_value": str(c["numeric_value"]) if c["numeric_value"] is not None else None,
                        "text_value": c["text_value"],
                        "unit": c["unit"],
                        "reference_range_text": c["reference_range_text"],
                        "reference_source": c["reference_source"],
                        "flag": c["flag"],
                    }
                    for c in u["components"]
                ]

    ver = LaboratoryReportVersion(
        hospital_id=hospital_id,
        report_id=rpt.report_id,
        version_number=draft_ver_num,
        status="draft",
        snapshot_json=draft_snap,
        diff_json={"items": diffs, "proposed_updates": [
            {
                "order_item_id": str(u["item"].order_item_id),
                "summary_text": u["summary_text"],
                "components": [
                    {**c, "numeric_value": str(c["numeric_value"]) if c["numeric_value"] is not None else None}
                    for c in u["components"]
                ] if u["components"] is not None else None,
            }
            for u in normalized
        ]},
        amendment_reason=reason.strip()[:400],
        requested_by_user_id=actor_user_id,
    )
    db.add(ver)
    order.status = "amendment_pending"
    order.record_version += 1
    db.commit()
    db.refresh(ver)
    return ver


def review_report_amendment(
    db: Session,
    *,
    hospital_id: UUID,
    report_id: UUID,
    version_number: int,
    reviewer_user_id: UUID,
    approve: bool,
    comment: str | None = None,
) -> LaboratoryReportVersion:
    rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.report_id == report_id).with_for_update())
    if rpt is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_NOT_FOUND", "message": "Report not found."})
    ver = db.scalar(
        select(LaboratoryReportVersion)
        .where(
            LaboratoryReportVersion.hospital_id == hospital_id,
            LaboratoryReportVersion.report_id == rpt.report_id,
            LaboratoryReportVersion.version_number == version_number,
        )
        .with_for_update()
    )
    if ver is None or ver.status not in {"draft", "correction_requested"}:
        raise HTTPException(status_code=409, detail={"code": "AMENDMENT_NOT_REVIEWABLE", "message": "Amendment version is not pending review."})
    if ver.requested_by_user_id == reviewer_user_id:
        raise HTTPException(status_code=403, detail={"code": "SEPARATION_OF_DUTIES", "message": "Amendment requester cannot approve their own amendment."})

    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == rpt.order_id).with_for_update())
    assert order is not None

    if not approve:
        if not comment or not comment.strip():
            raise HTTPException(status_code=422, detail={"code": "CORRECTION_COMMENT_REQUIRED", "message": "Comment is required when rejecting amendment."})
        ver.status = "correction_requested"
        ver.amendment_reason = f"{ver.amendment_reason or ''} [Reviewer: {comment.strip()[:150]}]"[:400]
        order.status = "released" if rpt.current_version == 1 else "amended"
        db.commit()
        db.refresh(ver)
        return ver

    # Commit proposed updates to LaboratoryResult/LaboratoryResultComponent
    for upd in (ver.diff_json or {}).get("proposed_updates", []):
        iid = UUID(str(upd["order_item_id"]))
        res = db.scalar(select(LaboratoryResult).where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.order_item_id == iid).with_for_update())
        if res is not None:
            res.summary_text = upd.get("summary_text")
            if upd.get("components") is not None:
                old_comps = db.scalars(select(LaboratoryResultComponent).where(LaboratoryResultComponent.result_id == res.result_id)).all()
                for oc in old_comps:
                    db.delete(oc)
                db.flush()
                for idx, raw in enumerate(upd["components"]):
                    vtype = str(raw["value_type"])
                    num_val = Decimal(str(raw["numeric_value"])) if raw.get("numeric_value") is not None else None
                    db.add(
                        LaboratoryResultComponent(
                            hospital_id=hospital_id,
                            result_id=res.result_id,
                            component_code=str(raw["component_code"]),
                            component_name=str(raw["component_name"]),
                            value_type=vtype,
                            numeric_value=num_val,
                            text_value=raw.get("text_value"),
                            unit=raw.get("unit"),
                            reference_range_text=raw.get("reference_range_text"),
                            reference_source=raw.get("reference_source"),
                            flag=raw.get("flag"),
                            sort_order=idx,
                        )
                    )
            res.status = "amended"
            res.current_version += 1
            res.record_version += 1

    prev_vers = db.scalars(
        select(LaboratoryReportVersion)
        .where(LaboratoryReportVersion.report_id == rpt.report_id, LaboratoryReportVersion.status == "released")
        .with_for_update()
    ).all()
    for pv in prev_vers:
        pv.status = "superseded"

    now = datetime.now(timezone.utc)
    ver.status = "released"
    ver.verified_by_user_id = reviewer_user_id
    ver.released_by_user_id = reviewer_user_id
    ver.released_at = now
    rpt.current_version = ver.version_number
    rpt.status = "amended"
    rpt.released_by_user_id = reviewer_user_id
    rpt.released_at = now
    rpt.record_version += 1
    order.status = "amended"
    order.record_version += 1
    _enqueue_lab_notification(db, hospital_id=hospital_id, order=order, report=rpt, version_number=rpt.current_version, event_kind="report_amended")
    record_audit_event(
        db,
        "laboratory.report.amended",
        "success",
        hospital_id=hospital_id,
        actor_user_id=reviewer_user_id,
        target_type="lab_report",
        target_id=rpt.report_id,
        details={"version": rpt.current_version, "reason": (ver.amendment_reason or "")[:200]},
        commit=False,
    )
    db.commit()
    db.refresh(ver)
    emit_lab_ws_event(
        hospital_id,
        "laboratory.report_amended",
        {"order_id": str(order.order_id), "report_id": str(rpt.report_id), "version": rpt.current_version},
        appointment_id=order.appointment_id,
        doctor_id=order.ordering_doctor_id,
    )
    return ver


def amend_laboratory_report(
    db: Session,
    *,
    hospital_id: UUID,
    report_id: UUID,
    actor_user_id: UUID,
    reason: str,
    updated_item_results: list[dict[str, object]] | None = None,
    expected_report_version: int | None = None,
) -> LaboratoryReportVersion:
    """Legacy entry point safely delegated to the two-step amendment draft workflow."""
    return request_report_amendment(
        db,
        hospital_id=hospital_id,
        report_id=report_id,
        actor_user_id=actor_user_id,
        reason=reason,
        updated_item_results=updated_item_results or [],
        expected_report_version=expected_report_version,
    )


def acknowledge_lab_alert(
    db: Session,
    *,
    hospital_id: UUID,
    alert_id: UUID,
    actor_user_id: UUID,
    resolution_comment: str | None = None,
) -> LaboratoryAlert:
    alert = db.scalar(select(LaboratoryAlert).where(LaboratoryAlert.hospital_id == hospital_id, LaboratoryAlert.alert_id == alert_id).with_for_update())
    if alert is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ALERT_NOT_FOUND", "message": "Laboratory alert not found."})
    if alert.status in {"acknowledged", "resolved"} and not resolution_comment:
        return alert
    now = datetime.now(timezone.utc)
    if alert.acknowledged_at is None:
        alert.acknowledged_by_user_id = actor_user_id
        alert.acknowledged_at = now
    if resolution_comment and resolution_comment.strip():
        alert.status = "resolved"
        alert.resolution_comment = resolution_comment.strip()[:400]
        alert.resolved_at = now
    else:
        alert.status = "acknowledged"
    db.commit()
    db.refresh(alert)
    emit_lab_ws_event(hospital_id, "laboratory.alert_acknowledged", {"alert_id": str(alert.alert_id), "status": alert.status})
    return alert


def _detect_and_verify_attachment_format(raw_bytes: bytes, declared_mime: str) -> str:
    if declared_mime not in _ALLOWED_MIME:
        raise HTTPException(status_code=422, detail={"code": "UNSUPPORTED_FILE_TYPE", "message": "Only PDF, PNG, and JPEG attachments are allowed."})
    if raw_bytes.startswith(b"%PDF-"):
        if b"%%EOF" not in raw_bytes[-2048:]:
            raise HTTPException(status_code=422, detail={"code": "MALFORMED_PDF", "message": "PDF file appears truncated or malformed."})
        detected = "application/pdf"
    elif raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        try:
            with Image.open(BytesIO(raw_bytes)) as img:
                img.verify()
        except Exception as exc:
            raise HTTPException(status_code=422, detail={"code": "MALFORMED_IMAGE", "message": "PNG image verification failed."}) from exc
        detected = "image/png"
    elif raw_bytes.startswith(b"\xff\xd8\xff"):
        try:
            with Image.open(BytesIO(raw_bytes)) as img:
                img.verify()
        except Exception as exc:
            raise HTTPException(status_code=422, detail={"code": "MALFORMED_IMAGE", "message": "JPEG image verification failed."}) from exc
        detected = "image/jpeg"
    else:
        raise HTTPException(status_code=422, detail={"code": "UNSUPPORTED_FILE_SIGNATURE", "message": "File signature does not match PDF, PNG, or JPEG."})

    if detected != declared_mime:
        raise HTTPException(status_code=422, detail={"code": "CONTENT_TYPE_MISMATCH", "message": f"Declared '{declared_mime}' does not match detected '{detected}'."})
    return detected


def upload_lab_attachment(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    order_item_id: UUID | None,
    filename: str,
    content_type: str,
    raw_bytes: bytes,
    actor_user_id: UUID,
) -> LaboratoryAttachment:
    if not raw_bytes or len(raw_bytes) > _MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=422, detail={"code": "INVALID_FILE_SIZE", "message": "Attachment must be between 1 byte and 10 MB."})
    verified_mime = _detect_and_verify_attachment_format(raw_bytes, content_type)

    order = db.get(LaboratoryOrder, order_id)
    if order is None or order.hospital_id != hospital_id:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})

    if order_item_id is not None:
        item = db.get(LaboratoryOrderItem, order_item_id)
        if item is None or item.hospital_id != hospital_id or item.order_id != order.order_id:
            raise HTTPException(status_code=404, detail={"code": "LAB_ITEM_OUT_OF_SCOPE", "message": "Order item does not belong to this laboratory order."})

    safe_name = Path(filename).name.replace("..", "_")[:200] or "attachment"
    digest = hashlib.sha256(raw_bytes).hexdigest()
    key = f"{hospital_id}/{order.order_id}/{uuid4().hex}"
    dest = _attachment_root() / key
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw_bytes)

    att = LaboratoryAttachment(
        hospital_id=hospital_id,
        order_id=order.order_id,
        order_item_id=order_item_id,
        patient_id=order.patient_id,
        filename=safe_name,
        content_type=verified_mime,
        byte_size=len(raw_bytes),
        sha256_digest=digest,
        storage_key=key,
        uploaded_by_user_id=actor_user_id,
    )
    try:
        db.add(att)
        db.flush()
        record_audit_event(
            db,
            "laboratory.attachment.uploaded",
            "success",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="lab_attachment",
            target_id=att.attachment_id,
            details={"order_id": str(order.order_id), "content_type": verified_mime, "byte_size": len(raw_bytes)},
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        if dest.is_file():
            dest.unlink(missing_ok=True)
        raise
    db.refresh(att)
    return att


def read_lab_attachment_bytes(db: Session, *, hospital_id: UUID, attachment_id: UUID) -> tuple[LaboratoryAttachment, bytes]:
    att = db.scalar(select(LaboratoryAttachment).where(LaboratoryAttachment.hospital_id == hospital_id, LaboratoryAttachment.attachment_id == attachment_id))
    if att is None:
        raise HTTPException(status_code=404, detail={"code": "ATTACHMENT_NOT_FOUND", "message": "Attachment not found."})
    path = _attachment_root() / att.storage_key
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "ATTACHMENT_FILE_MISSING", "message": "Attachment binary missing from storage."})
    return att, path.read_bytes()
