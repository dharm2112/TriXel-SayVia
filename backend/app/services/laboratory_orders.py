"""Phase 8.4-8.6 & 8.12 laboratory ordering, lifecycle state machine, specimen traceability, and billing link."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.billing import BillableCharge, ServiceCatalog
from app.models.clinical import Encounter
from app.models.hospital import Hospital
from app.models.laboratory import (
    DiagnosticAppointment,
    DiagnosticResource,
    DiagnosticService,
    LaboratoryOrder,
    LaboratoryOrderItem,
    SpecimenRecord,
    SpecimenStatusHistory,
)
from app.models.patient import Appointment, Patient
from app.services.audit import record_audit_event
from app.services.billing_pricing import record_service_charge, round_money
from app.services.laboratory_catalog import get_panel_component_ids, next_lab_ref
from app.services.ws_queue import queue_ws_manager


def emit_lab_ws_event(
    hospital_id: UUID,
    event_type: str,
    payload: dict[str, object],
    *,
    appointment_id: UUID | None = None,
    doctor_id: UUID | None = None,
) -> None:
    msg: dict[str, object] = {"event": event_type, "hospital_id": str(hospital_id), **payload}
    if appointment_id is not None:
        msg["appointment_id"] = str(appointment_id)
    if doctor_id is not None:
        msg["doctor_id"] = str(doctor_id)
    queue_ws_manager.broadcast_sync(str(hospital_id), msg)


def _req_hash(data: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _create_lab_charge_for_item(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    appointment_id: UUID | None,
    encounter_id: UUID | None,
    order: LaboratoryOrder,
    item: LaboratoryOrderItem,
    svc: DiagnosticService,
) -> BillableCharge:
    from app.services.billing_pricing import resolve_service_price

    unit_price = Decimal("0.00")
    price_missing = True
    if svc.billing_service_id is not None:
        bsvc = db.get(ServiceCatalog, svc.billing_service_id)
        if bsvc is not None and bsvc.hospital_id == hospital_id:
            sp = resolve_service_price(db, hospital_id=hospital_id, service_id=bsvc.service_id)
            if sp is not None and Decimal(sp.unit_price) > 0:
                unit_price = round_money(Decimal(sp.unit_price))
                price_missing = False

    chg = record_service_charge(
        db,
        hospital_id=hospital_id,
        patient_id=patient_id,
        appointment_id=appointment_id,
        encounter_id=encounter_id,
        source_type="laboratory",
        source_key=f"lab-item:{item.order_item_id}",
        description=f"Diagnostic: {svc.display_name} ({svc.code})",
        unit_price=unit_price,
        quantity=Decimal("1"),
        unit="test",
        service_id=svc.billing_service_id,
        price_snapshot={"service_code": svc.code, "catalog_version": svc.catalog_version, "price_missing": price_missing},
        commit=False,
    )
    if price_missing:
        chg.status = "price_exception"
    item.billing_charge_id = chg.charge_id
    return chg


def recompute_order_status(db: Session, order: LaboratoryOrder) -> str:
    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id)).all()
    if not items:
        return order.status
    statuses = [i.status for i in items]
    active = [s for s in statuses if s != "cancelled"]
    if not active:
        order.status = "cancelled"
    elif all(s == "released" for s in active):
        order.status = "released"
    elif all(s == "verified" for s in active):
        order.status = "verified"
    elif all(s in {"verified", "released"} for s in active):
        order.status = "verified"
    elif any(s in {"released", "verified"} for s in active) and any(s not in {"released", "verified"} for s in active):
        order.status = "partially_completed"
    elif all(s == "pending_review" for s in active):
        order.status = "pending_review"
    elif any(s == "recollection_requested" for s in active):
        order.status = "recollection_requested"
    elif any(s == "rejected" for s in active) and all(s == "rejected" for s in active):
        order.status = "rejected"
    elif any(s == "in_progress" for s in active):
        order.status = "in_progress"
    elif any(s == "registered" for s in active):
        order.status = "registered"
    elif any(s == "scheduled" for s in active):
        order.status = "scheduled"
    elif any(s == "draft" for s in active):
        order.status = "draft"
    else:
        order.status = "ordered"
    order.record_version += 1
    return order.status


def create_diagnostic_order(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    service_ids: list[UUID],
    actor_user_id: UUID,
    idempotency_key: str,
    appointment_id: UUID | None = None,
    encounter_id: UUID | None = None,
    ordering_doctor_id: UUID | None = None,
    lab_department_id: UUID | None = None,
    priority: str = "routine",
    clinical_context: str = "",
    repeat_reason: str | None = None,
    submit: bool = True,
) -> LaboratoryOrder:
    if not service_ids:
        raise HTTPException(status_code=422, detail={"code": "EMPTY_LAB_ORDER", "message": "At least one diagnostic service is required."})

    pat = db.get(Patient, patient_id)
    if pat is None or pat.hospital_id != hospital_id:
        raise HTTPException(status_code=404, detail={"code": "PATIENT_NOT_FOUND", "message": "Patient not found in hospital."})

    if appointment_id is not None:
        appt = db.get(Appointment, appointment_id)
        if appt is None or appt.hospital_id != hospital_id or appt.patient_id != patient_id:
            raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment not found for patient."})

    if encounter_id is not None:
        enc = db.get(Encounter, encounter_id)
        if enc is None or enc.hospital_id != hospital_id or enc.patient_id != patient_id:
            raise HTTPException(status_code=404, detail={"code": "ENCOUNTER_NOT_FOUND", "message": "Encounter not found for patient."})
        if appointment_id is None:
            appointment_id = enc.appointment_id

    clean_idem = idempotency_key.strip()
    r_hash = _req_hash(
        {
            "patient_id": str(patient_id),
            "appointment_id": str(appointment_id) if appointment_id else None,
            "service_ids": sorted(str(s) for s in service_ids),
            "priority": priority,
            "submit": submit,
        }
    )
    existing = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.idempotency_key == clean_idem))
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different laboratory order payload."})
        return existing

    # Resolve services & prevent charging both a panel and its included individual components
    svcs: list[DiagnosticService] = []
    seen_ids: set[UUID] = set()
    panel_included_ids: set[UUID] = set()
    for sid in service_ids:
        if sid in seen_ids:
            continue
        svc = db.get(DiagnosticService, sid)
        if svc is None or svc.hospital_id != hospital_id or not svc.is_active:
            raise HTTPException(status_code=404, detail={"code": "LAB_SERVICE_NOT_FOUND", "message": f"Active diagnostic service {sid} not found."})
        seen_ids.add(sid)
        svcs.append(svc)
        if svc.is_panel:
            panel_included_ids.update(get_panel_component_ids(db, hospital_id=hospital_id, panel_service_id=svc.service_id))

    # Filter out individual services already covered by an ordered panel in the same request
    effective_svcs = [s for s in svcs if s.service_id not in panel_included_ids or s.is_panel]

    from sqlalchemy.exc import IntegrityError

    order_ref = next_lab_ref(db, hospital_id, "LAB", "SV-LAB")
    init_status = "ordered" if submit else "draft"
    order = LaboratoryOrder(
        hospital_id=hospital_id,
        order_reference=order_ref,
        patient_id=patient_id,
        appointment_id=appointment_id,
        encounter_id=encounter_id,
        ordering_doctor_id=ordering_doctor_id,
        lab_department_id=lab_department_id or effective_svcs[0].lab_department_id,
        priority=priority,
        clinical_context=clinical_context.strip()[:500],
        status=init_status,
        idempotency_key=clean_idem,
        request_hash=r_hash,
        repeat_reason=repeat_reason.strip()[:300] if repeat_reason else None,
        created_by_user_id=actor_user_id,
    )
    try:
        with db.begin_nested():
            db.add(order)
            db.flush()
    except IntegrityError:
        db.rollback()
        existing_race = db.scalar(
            select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.idempotency_key == clean_idem)
        )
        if existing_race is not None:
            if existing_race.request_hash and existing_race.request_hash != r_hash:
                raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different laboratory order payload."})
            return existing_race
        raise

    for svc in effective_svcs:
        item_status = ("awaiting_registration" if svc.requires_specimen else "ordered") if submit else "draft"
        item = LaboratoryOrderItem(
            hospital_id=hospital_id,
            order_id=order.order_id,
            service_id=svc.service_id,
            service_code_snapshot=svc.code,
            service_name_snapshot=svc.display_name,
            is_panel_snapshot=svc.is_panel,
            requires_specimen_snapshot=svc.requires_specimen,
            catalog_version_snapshot=svc.catalog_version,
            reference_schema_snapshot=list(svc.reference_schema_json or []),
            status=item_status,
        )
        db.add(item)
        db.flush()
        if submit:
            _create_lab_charge_for_item(
                db,
                hospital_id=hospital_id,
                patient_id=patient_id,
                appointment_id=appointment_id,
                encounter_id=encounter_id,
                order=order,
                item=item,
                svc=svc,
            )

    record_audit_event(
        db,
        "laboratory.order.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_order",
        target_id=order.order_id,
        details={"order_reference": order.order_reference, "item_count": len(effective_svcs), "submitted": submit},
        commit=False,
    )
    db.commit()
    db.refresh(order)
    if submit:
        emit_lab_ws_event(
            hospital_id,
            "laboratory.order_created",
            {"order_id": str(order.order_id), "order_reference": order.order_reference, "status": order.status},
            appointment_id=appointment_id,
            doctor_id=ordering_doctor_id,
        )
    return order


def submit_draft_order(db: Session, *, hospital_id: UUID, order_id: UUID, actor_user_id: UUID) -> LaboratoryOrder:
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})
    if order.status != "draft":
        return order
    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).with_for_update()).all()
    for item in items:
        svc = db.get(DiagnosticService, item.service_id)
        item.status = "awaiting_registration" if item.requires_specimen_snapshot else "ordered"
        if item.billing_charge_id is None and svc is not None:
            _create_lab_charge_for_item(
                db,
                hospital_id=hospital_id,
                patient_id=order.patient_id,
                appointment_id=order.appointment_id,
                encounter_id=order.encounter_id,
                order=order,
                item=item,
                svc=svc,
            )
    recompute_order_status(db, order)
    db.commit()
    emit_lab_ws_event(
        hospital_id,
        "laboratory.order_created",
        {"order_id": str(order.order_id), "order_reference": order.order_reference, "status": order.status},
        appointment_id=order.appointment_id,
        doctor_id=order.ordering_doctor_id,
    )
    return order


def cancel_diagnostic_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> LaboratoryOrder:
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})
    if order.status == "cancelled":
        return order
    if order.status in {"released", "amended"}:
        raise HTTPException(status_code=409, detail={"code": "ORDER_ALREADY_RELEASED", "message": "Cannot cancel an already released report."})

    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).with_for_update()).all()
    for item in items:
        if item.status in {"verified", "released"}:
            raise HTTPException(status_code=409, detail={"code": "ITEM_ALREADY_VERIFIED", "message": "Cannot cancel order with verified/released items."})
        item.status = "cancelled"
        item.cancellation_reason = reason.strip()[:300]
        if item.billing_charge_id is not None:
            chg = db.get(BillableCharge, item.billing_charge_id)
            if chg is not None and chg.status in {"unbilled", "price_exception"}:
                chg.status = "cancelled"

    order.status = "cancelled"
    order.cancelled_by_user_id = actor_user_id
    order.cancellation_reason = reason.strip()[:300]
    order.record_version += 1
    record_audit_event(
        db,
        "laboratory.order.cancelled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_order",
        target_id=order.order_id,
        details={"reason": order.cancellation_reason},
        commit=False,
    )
    db.commit()
    emit_lab_ws_event(
        hospital_id,
        "laboratory.order_updated",
        {"order_id": str(order.order_id), "status": order.status},
        appointment_id=order.appointment_id,
        doctor_id=order.ordering_doctor_id,
    )
    return order


def cancel_diagnostic_order_item(
    db: Session,
    *,
    hospital_id: UUID,
    order_item_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> LaboratoryOrderItem:
    item = db.scalar(
        select(LaboratoryOrderItem)
        .where(LaboratoryOrderItem.hospital_id == hospital_id, LaboratoryOrderItem.order_item_id == order_item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ITEM_NOT_FOUND", "message": "Laboratory order item not found."})
    if item.status == "cancelled":
        return item
    if item.status in {"verified", "released"}:
        raise HTTPException(status_code=409, detail={"code": "ITEM_ALREADY_VERIFIED", "message": "Cannot cancel verified/released item."})
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == item.order_id).with_for_update())
    assert order is not None
    item.status = "cancelled"
    item.cancellation_reason = reason.strip()[:300]
    if item.billing_charge_id is not None:
        chg = db.get(BillableCharge, item.billing_charge_id)
        if chg is not None and chg.status in {"unbilled", "price_exception"}:
            chg.status = "cancelled"
    recompute_order_status(db, order)
    db.commit()
    emit_lab_ws_event(hospital_id, "laboratory.order_updated", {"order_id": str(order.order_id), "status": order.status}, appointment_id=order.appointment_id)
    return item


def create_diagnostic_resource(
    db: Session,
    *,
    hospital_id: UUID,
    code: str,
    name: str,
    resource_type: str = "room",
    capacity: int = 1,
    working_start_hour: int = 0,
    working_end_hour: int = 24,
    lab_department_id: UUID | None = None,
    maintenance_windows: list[dict[str, str]] | None = None,
) -> DiagnosticResource:
    clean_code = code.strip().upper()
    existing = db.scalar(select(DiagnosticResource).where(DiagnosticResource.hospital_id == hospital_id, DiagnosticResource.code == clean_code))
    if existing is not None:
        raise HTTPException(status_code=409, detail={"code": "RESOURCE_EXISTS", "message": f"Diagnostic resource '{clean_code}' already exists."})
    res = DiagnosticResource(
        hospital_id=hospital_id,
        lab_department_id=lab_department_id,
        code=clean_code,
        name=name.strip(),
        resource_type=resource_type.strip(),
        capacity=max(1, int(capacity)),
        working_start_hour=working_start_hour,
        working_end_hour=working_end_hour,
        maintenance_windows_json=list(maintenance_windows or []),
        is_active=True,
    )
    db.add(res)
    db.commit()
    db.refresh(res)
    return res


def list_diagnostic_resources(db: Session, *, hospital_id: UUID, active_only: bool = True) -> list[DiagnosticResource]:
    stmt = select(DiagnosticResource).where(DiagnosticResource.hospital_id == hospital_id)
    if active_only:
        stmt = stmt.where(DiagnosticResource.is_active.is_(True))
    return list(db.scalars(stmt.order_by(DiagnosticResource.name.asc())).all())


def update_diagnostic_resource(
    db: Session,
    *,
    hospital_id: UUID,
    resource_id: UUID,
    name: str | None = None,
    capacity: int | None = None,
    working_start_hour: int | None = None,
    working_end_hour: int | None = None,
    lab_department_id: UUID | None = None,
    maintenance_windows: list[dict[str, str]] | None = None,
    is_active: bool | None = None,
) -> DiagnosticResource:
    res = db.scalar(
        select(DiagnosticResource)
        .where(DiagnosticResource.hospital_id == hospital_id, DiagnosticResource.resource_id == resource_id)
        .with_for_update()
    )
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "RESOURCE_NOT_FOUND", "message": "Diagnostic resource not found."})
    if name is not None:
        res.name = name.strip()
    if capacity is not None:
        res.capacity = max(1, int(capacity))
    if working_start_hour is not None:
        res.working_start_hour = working_start_hour
    if working_end_hour is not None:
        res.working_end_hour = working_end_hour
    if lab_department_id is not None:
        res.lab_department_id = lab_department_id
    if maintenance_windows is not None:
        res.maintenance_windows_json = list(maintenance_windows)
    if is_active is not None:
        res.is_active = is_active
    db.commit()
    db.refresh(res)
    return res


def list_diagnostic_appointments(
    db: Session,
    *,
    hospital_id: UUID,
    resource_id: UUID | None = None,
    start_after: datetime | None = None,
    end_before: datetime | None = None,
) -> list[DiagnosticAppointment]:
    stmt = select(DiagnosticAppointment).where(DiagnosticAppointment.hospital_id == hospital_id)
    if resource_id is not None:
        stmt = stmt.where(DiagnosticAppointment.resource_id == resource_id)
    if start_after is not None:
        stmt = stmt.where(DiagnosticAppointment.scheduled_end >= start_after)
    if end_before is not None:
        stmt = stmt.where(DiagnosticAppointment.scheduled_start <= end_before)
    return list(db.scalars(stmt.order_by(DiagnosticAppointment.scheduled_start.asc())).all())


def _validate_resource_slot(
    db: Session,
    *,
    hospital_id: UUID,
    resource_id: UUID,
    scheduled_start: datetime,
    scheduled_end: datetime,
    exclude_appointment_id: UUID | None = None,
) -> DiagnosticResource:
    res = db.scalar(
        select(DiagnosticResource)
        .where(DiagnosticResource.hospital_id == hospital_id, DiagnosticResource.resource_id == resource_id)
        .with_for_update()
    )
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "RESOURCE_NOT_FOUND", "message": "Diagnostic resource not found."})
    if not res.is_active:
        raise HTTPException(status_code=409, detail={"code": "RESOURCE_INACTIVE", "message": "Diagnostic resource is inactive."})

    hosp = db.get(Hospital, hospital_id)
    tz = ZoneInfo(hosp.timezone if hosp and hosp.timezone else "UTC")
    s_utc = scheduled_start if scheduled_start.tzinfo else scheduled_start.replace(tzinfo=timezone.utc)
    e_utc = scheduled_end if scheduled_end.tzinfo else scheduled_end.replace(tzinfo=timezone.utc)
    s_loc = s_utc.astimezone(tz)
    e_loc = e_utc.astimezone(tz)

    if s_loc.date() != e_loc.date() and not (e_loc.hour == 0 and e_loc.minute == 0 and (e_loc - s_loc).total_seconds() <= 86400):
        # Allow cross-midnight only if working hours cover it; otherwise check start/end hours
        pass
    start_hr = s_loc.hour + s_loc.minute / 60.0
    end_hr = 24.0 if (e_loc.hour == 0 and e_loc.minute == 0 and e_loc.date() > s_loc.date()) else (e_loc.hour + e_loc.minute / 60.0)
    if start_hr < res.working_start_hour or end_hr > res.working_end_hour:
        raise HTTPException(
            status_code=409,
            detail={"code": "OUTSIDE_WORKING_HOURS", "message": f"Requested slot is outside resource working hours ({res.working_start_hour}:00-{res.working_end_hour}:00)."},
        )

    for mw in res.maintenance_windows_json or []:
        try:
            ms = datetime.fromisoformat(mw["start"])
            me = datetime.fromisoformat(mw["end"])
            if s_utc < me and e_utc > ms:
                raise HTTPException(status_code=409, detail={"code": "RESOURCE_MAINTENANCE", "message": "Resource is under scheduled maintenance."})
        except (KeyError, ValueError):
            continue

    stmt = select(DiagnosticAppointment).where(
        DiagnosticAppointment.hospital_id == hospital_id,
        DiagnosticAppointment.resource_id == resource_id,
        DiagnosticAppointment.attendance_status.notin_(["cancelled", "no_show"]),
        DiagnosticAppointment.scheduled_start < e_utc,
        DiagnosticAppointment.scheduled_end > s_utc,
    )
    if exclude_appointment_id is not None:
        stmt = stmt.where(DiagnosticAppointment.diagnostic_appointment_id != exclude_appointment_id)
    overlapping = db.scalars(stmt).all()
    if len(overlapping) >= res.capacity:
        raise HTTPException(status_code=409, detail={"code": "RESOURCE_CAPACITY_FULL", "message": "Diagnostic resource capacity is full for the requested slot."})
    return res


def schedule_diagnostic_appointment(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    scheduled_start: datetime,
    scheduled_end: datetime,
    actor_user_id: UUID,
    resource_id: UUID | None = None,
    idempotency_key: str | None = None,
    notes: str | None = None,
) -> DiagnosticAppointment:
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryOrder.order_id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ORDER_NOT_FOUND", "message": "Laboratory order not found."})
    if order.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ORDER_CANCELLED", "message": "Cannot schedule cancelled order."})
    if scheduled_start >= scheduled_end:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SCHEDULE", "message": "scheduled_start must be before scheduled_end."})

    clean_idem = idempotency_key.strip() if idempotency_key else None
    if clean_idem:
        existing = db.scalar(
            select(DiagnosticAppointment).where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.idempotency_key == clean_idem)
        )
        if existing is not None:
            s_norm = scheduled_start if scheduled_start.tzinfo else scheduled_start.replace(tzinfo=timezone.utc)
            e_norm = scheduled_end if scheduled_end.tzinfo else scheduled_end.replace(tzinfo=timezone.utc)
            ex_s = existing.scheduled_start if existing.scheduled_start.tzinfo else existing.scheduled_start.replace(tzinfo=timezone.utc)
            ex_e = existing.scheduled_end if existing.scheduled_end.tzinfo else existing.scheduled_end.replace(tzinfo=timezone.utc)
            if (
                existing.order_id != order_id
                or existing.resource_id != resource_id
                or ex_s != s_norm
                or ex_e != e_norm
            ):
                raise HTTPException(
                    status_code=409,
                    detail={"code": "IDEMPOTENCY_CONFLICT", "message": "Idempotency key already used with different scheduling parameters."},
                )
            return existing

    if resource_id is None:
        has_resources = db.scalar(
            select(DiagnosticResource.resource_id).where(DiagnosticResource.hospital_id == hospital_id, DiagnosticResource.is_active.is_(True)).limit(1)
        )
        if has_resources is not None:
            requires_appt = db.scalar(
                select(DiagnosticService.service_id)
                .join(LaboratoryOrderItem, LaboratoryOrderItem.service_id == DiagnosticService.service_id)
                .where(
                    LaboratoryOrderItem.order_id == order.order_id,
                    LaboratoryOrderItem.status != "cancelled",
                    DiagnosticService.requires_appointment.is_(True),
                )
                .limit(1)
            )
            if requires_appt is not None:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "RESOURCE_REQUIRED", "message": "A diagnostic resource_id is required when scheduling this diagnostic service."},
                )

    if resource_id is not None:
        _validate_resource_slot(
            db,
            hospital_id=hospital_id,
            resource_id=resource_id,
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
        )

    appt = DiagnosticAppointment(
        hospital_id=hospital_id,
        order_id=order.order_id,
        patient_id=order.patient_id,
        lab_department_id=order.lab_department_id,
        resource_id=resource_id,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        attendance_status="scheduled",
        notes=notes.strip()[:300] if notes else None,
        idempotency_key=clean_idem,
        created_by_user_id=actor_user_id,
    )
    try:
        with db.begin_nested():
            db.add(appt)
            db.flush()
    except IntegrityError:
        if clean_idem:
            db.rollback()
            existing = db.scalar(
                select(DiagnosticAppointment).where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.idempotency_key == clean_idem)
            )
            if existing is not None:
                return existing
        raise

    items = db.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id).with_for_update()).all()
    for it in items:
        if it.status in {"ordered", "awaiting_registration"}:
            it.status = "scheduled"
    recompute_order_status(db, order)
    db.commit()
    db.refresh(appt)
    emit_lab_ws_event(hospital_id, "laboratory.order_updated", {"order_id": str(order.order_id), "status": order.status}, appointment_id=order.appointment_id)
    return appt


def reschedule_diagnostic_appointment(
    db: Session,
    *,
    hospital_id: UUID,
    diagnostic_appointment_id: UUID,
    scheduled_start: datetime,
    scheduled_end: datetime,
    actor_user_id: UUID,
    resource_id: UUID | None = None,
) -> DiagnosticAppointment:
    if scheduled_start >= scheduled_end:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SCHEDULE", "message": "scheduled_start must be before scheduled_end."})
    appt = db.scalar(
        select(DiagnosticAppointment)
        .where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.diagnostic_appointment_id == diagnostic_appointment_id)
        .with_for_update()
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "DIAGNOSTIC_APPT_NOT_FOUND", "message": "Diagnostic appointment not found."})
    if appt.attendance_status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "DIAGNOSTIC_APPT_CLOSED", "message": f"Appointment in '{appt.attendance_status}' cannot be rescheduled."})

    target_res = resource_id or appt.resource_id
    if target_res is not None:
        _validate_resource_slot(
            db,
            hospital_id=hospital_id,
            resource_id=target_res,
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
            exclude_appointment_id=appt.diagnostic_appointment_id,
        )
    appt.resource_id = target_res
    appt.scheduled_start = scheduled_start
    appt.scheduled_end = scheduled_end
    db.commit()
    db.refresh(appt)
    return appt


def cancel_diagnostic_appointment(
    db: Session,
    *,
    hospital_id: UUID,
    diagnostic_appointment_id: UUID,
) -> DiagnosticAppointment:
    appt = db.scalar(
        select(DiagnosticAppointment)
        .where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.diagnostic_appointment_id == diagnostic_appointment_id)
        .with_for_update()
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "DIAGNOSTIC_APPT_NOT_FOUND", "message": "Diagnostic appointment not found."})
    appt.attendance_status = "cancelled"
    db.commit()
    db.refresh(appt)
    return appt


def register_specimen(
    db: Session,
    *,
    hospital_id: UUID,
    order_item_id: UUID,
    actor_user_id: UUID,
    barcode_value: str | None = None,
    assigned_staff_id: UUID | None = None,
    replacement_for_specimen_id: UUID | None = None,
) -> SpecimenRecord:
    item = db.scalar(
        select(LaboratoryOrderItem)
        .where(LaboratoryOrderItem.hospital_id == hospital_id, LaboratoryOrderItem.order_item_id == order_item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_ITEM_NOT_FOUND", "message": "Order item not found."})
    if item.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "ITEM_CANCELLED", "message": "Cannot register specimen for cancelled item."})

    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == item.order_id).with_for_update())
    assert order is not None

    # Prevent duplicate active specimen registration for same item unless recollection requested
    active_spc = db.scalar(
        select(SpecimenRecord).where(
            SpecimenRecord.hospital_id == hospital_id,
            SpecimenRecord.order_item_id == item.order_item_id,
            SpecimenRecord.status.in_(["registered", "received", "in_progress", "completed"]),
        )
    )
    if active_spc is not None:
        raise HTTPException(status_code=409, detail={"code": "SPECIMEN_ALREADY_ACTIVE", "message": "An active specimen is already registered for this item."})

    spc_ref = next_lab_ref(db, hospital_id, "SPC", "SV-SPC")
    bcode = (barcode_value or spc_ref).strip()
    dup_bcode = db.scalar(select(SpecimenRecord).where(SpecimenRecord.hospital_id == hospital_id, SpecimenRecord.barcode_value == bcode))
    if dup_bcode is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_SPECIMEN_BARCODE", "message": f"Barcode '{bcode}' is already assigned."})

    spc = SpecimenRecord(
        hospital_id=hospital_id,
        order_id=order.order_id,
        order_item_id=item.order_item_id,
        patient_id=order.patient_id,
        specimen_reference=spc_ref,
        barcode_value=bcode,
        lab_department_id=order.lab_department_id,
        status="registered",
        replacement_for_specimen_id=replacement_for_specimen_id,
        registered_by_user_id=actor_user_id,
        assigned_staff_id=assigned_staff_id or actor_user_id,
    )
    db.add(spc)
    db.flush()
    db.add(
        SpecimenStatusHistory(
            hospital_id=hospital_id,
            specimen_id=spc.specimen_id,
            from_status=None,
            to_status="registered",
            notes="Replacement specimen registered (no extra billing)" if replacement_for_specimen_id else "Initial specimen registration",
            actor_user_id=actor_user_id,
        )
    )
    item.status = "registered"
    item.assigned_to_user_id = assigned_staff_id or actor_user_id
    recompute_order_status(db, order)
    db.commit()
    db.refresh(spc)
    emit_lab_ws_event(
        hospital_id,
        "laboratory.specimen_registered",
        {"order_id": str(order.order_id), "specimen_id": str(spc.specimen_id), "specimen_reference": spc.specimen_reference},
        appointment_id=order.appointment_id,
    )
    return spc


def receive_specimen(db: Session, *, hospital_id: UUID, specimen_id: UUID, actor_user_id: UUID) -> SpecimenRecord:
    spc = db.scalar(select(SpecimenRecord).where(SpecimenRecord.hospital_id == hospital_id, SpecimenRecord.specimen_id == specimen_id).with_for_update())
    if spc is None:
        raise HTTPException(status_code=404, detail={"code": "SPECIMEN_NOT_FOUND", "message": "Specimen not found."})
    if spc.status in {"rejected", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "SPECIMEN_CLOSED", "message": f"Specimen in '{spc.status}' cannot be received."})
    if spc.status == "received":
        return spc
    prev = spc.status
    spc.status = "received"
    spc.received_at = datetime.now(timezone.utc)
    db.add(SpecimenStatusHistory(hospital_id=hospital_id, specimen_id=spc.specimen_id, from_status=prev, to_status="received", actor_user_id=actor_user_id))
    item = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_item_id == spc.order_item_id).with_for_update())
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == spc.order_id).with_for_update())
    if item and item.status in {"registered", "awaiting_registration"}:
        item.status = "in_progress"
    if order:
        recompute_order_status(db, order)
    db.commit()
    db.refresh(spc)
    return spc


def reject_specimen(
    db: Session,
    *,
    hospital_id: UUID,
    specimen_id: UUID,
    actor_user_id: UUID,
    reason: str,
    request_recollection: bool = True,
) -> SpecimenRecord:
    spc = db.scalar(select(SpecimenRecord).where(SpecimenRecord.hospital_id == hospital_id, SpecimenRecord.specimen_id == specimen_id).with_for_update())
    if spc is None:
        raise HTTPException(status_code=404, detail={"code": "SPECIMEN_NOT_FOUND", "message": "Specimen not found."})
    if spc.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "SPECIMEN_CANCELLED", "message": "Cancelled specimen cannot be rejected."})
    prev = spc.status
    spc.status = "recollection_requested" if request_recollection else "rejected"
    spc.rejection_reason = reason.strip()[:300]
    db.add(
        SpecimenStatusHistory(
            hospital_id=hospital_id,
            specimen_id=spc.specimen_id,
            from_status=prev,
            to_status=spc.status,
            notes=spc.rejection_reason,
            actor_user_id=actor_user_id,
        )
    )
    item = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_item_id == spc.order_item_id).with_for_update())
    order = db.scalar(select(LaboratoryOrder).where(LaboratoryOrder.order_id == spc.order_id).with_for_update())
    if item is not None:
        item.status = "recollection_requested" if request_recollection else "rejected"
    if order is not None:
        recompute_order_status(db, order)
    db.commit()
    db.refresh(spc)
    emit_lab_ws_event(
        hospital_id,
        "laboratory.specimen_rejected",
        {"order_id": str(spc.order_id), "specimen_id": str(spc.specimen_id), "status": spc.status},
        appointment_id=order.appointment_id if order else None,
    )
    return spc
