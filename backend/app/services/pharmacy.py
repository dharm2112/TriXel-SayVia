"""Phase 5 pharmacy domain services: handoff, state machine, search/QR, verification, preparation, atomic dispensing, and clarifications."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import secrets
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    Department,
    Doctor,
    MedicationCatalog,
    Patient,
    PharmacyClarification,
    PharmacyDispense,
    PharmacyDispenseCorrection,
    PharmacyDispenseItem,
    PharmacyOrder,
    PharmacyOrderItem,
    PharmacyStatusEvent,
    Prescription,
    PrescriptionVersion,
)
from app.services.audit import record_audit_event

_QR_RE = re.compile(r"^SAYVIA-RX:(SV-RX-[A-Z0-9]+):V(\d+):([A-Z_]+)$")
_POSITIVE_QTY_RE = re.compile(r"^\d+(?:\.\d{1,4})?$")
_MAX_DISPENSE_QTY = Decimal("99999999")
APPROVED_VERIFICATION_METHODS = frozenset(
    {"mrn_and_dob", "photo_id", "authorized_caregiver", "guardian_minor", "staff_assisted"}
)
VERIFICATION_VALIDITY_HOURS = 12


def _emit_pharmacy_ws_event(
    *,
    hospital_id: UUID,
    event_type: str,
    order: PharmacyOrder,
) -> None:
    """Post-commit non-PII WebSocket notification via PG LISTEN/NOTIFY + loop dispatch."""
    from app.services.ws_queue import queue_ws_manager

    payload = {
        "event": event_type,
        "hospital_id": str(hospital_id),
        "pharmacy_order_id": str(order.pharmacy_order_id),
        "pharmacy_reference": order.pharmacy_reference,
        "doctor_id": str(order.doctor_id),
        "fulfillment_status": order.fulfillment_status,
        "record_version": order.record_version,
    }
    queue_ws_manager.broadcast_sync(
        hospital_id,
        payload,
        doctor_id=order.doctor_id,
        appointment_id=order.appointment_id,
    )

LEGAL_PHARMACY_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"awaiting_patient_verification", "under_review", "preparing", "clarification_required", "cancelled", "superseded", "expired", "closed_external"},
    "awaiting_patient_verification": {"under_review", "preparing", "clarification_required", "cancelled", "superseded", "expired", "closed_external"},
    "under_review": {"preparing", "clarification_required", "ready_for_collection", "partially_dispensed", "dispensed", "cancelled", "superseded", "closed_external"},
    "preparing": {"clarification_required", "ready_for_collection", "partially_dispensed", "dispensed", "cancelled", "superseded"},
    "clarification_required": {"under_review", "preparing", "ready_for_collection", "cancelled", "superseded"},
    "ready_for_collection": {"partially_dispensed", "dispensed", "clarification_required", "cancelled", "superseded", "expired"},
    "partially_dispensed": {"preparing", "ready_for_collection", "partially_dispensed", "dispensed", "clarification_required", "cancelled", "superseded"},
    "dispensed": set(),
    "cancelled": set(),
    "superseded": set(),
    "expired": set(),
    "closed_external": set(),
}


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _gen_ref(db: Session, model: type, field: str, hospital_id: UUID, prefix: str) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(12):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        ref = f"{prefix}-{code}"
        exists = db.scalar(
            select(model).where(
                getattr(model, "hospital_id") == hospital_id,
                getattr(model, field) == ref,
            )
        )
        if exists is None:
            return ref
    raise HTTPException(status_code=500, detail={"code": "REF_ALLOCATION_ERROR", "message": "Unable to allocate unique pharmacy reference."})


def _to_decimal_or_none(val: object) -> Decimal | None:
    if val is None or not str(val).strip():
        return None
    try:
        d = Decimal(str(val).strip())
        return d if d > Decimal("0") else None
    except InvalidOperation:
        return None


def _transition_order_status(
    db: Session,
    *,
    order: PharmacyOrder,
    to_status: str,
    actor_user_id: UUID | None,
    note: str | None = None,
) -> None:
    if order.fulfillment_status == to_status:
        return
    allowed = LEGAL_PHARMACY_TRANSITIONS.get(order.fulfillment_status, set())
    if to_status not in allowed:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_PHARMACY_TRANSITION",
                "message": f"Cannot transition pharmacy order from '{order.fulfillment_status}' to '{to_status}'.",
            },
        )
    old_status = order.fulfillment_status
    order.fulfillment_status = to_status
    order.record_version += 1
    db.add(
        PharmacyStatusEvent(
            hospital_id=order.hospital_id,
            pharmacy_order_id=order.pharmacy_order_id,
            from_status=old_status,
            to_status=to_status,
            actor_user_id=actor_user_id,
            note=note,
        )
    )


def ensure_pharmacy_order_for_approved_version(
    db: Session,
    *,
    prescription: Prescription,
    version: PrescriptionVersion,
    actor_user_id: UUID | None,
    pharmacy_choice: str = "hospital_pharmacy",
) -> PharmacyOrder:
    """Idempotently create or return the single PharmacyOrder for an approved PrescriptionVersion."""
    existing = db.scalar(
        select(PharmacyOrder).where(
            PharmacyOrder.hospital_id == prescription.hospital_id,
            PharmacyOrder.prescription_version_id == version.version_id,
        )
    )
    if existing is not None:
        return existing

    snapshot = version.snapshot_json or {}
    raw_items = snapshot.get("items") or []
    needs_clarification = False
    order = PharmacyOrder(
        hospital_id=prescription.hospital_id,
        prescription_id=prescription.prescription_id,
        prescription_version_id=version.version_id,
        patient_id=prescription.patient_id,
        encounter_id=prescription.encounter_id,
        appointment_id=prescription.appointment_id,
        doctor_id=prescription.doctor_id,
        pharmacy_reference=_gen_ref(db, PharmacyOrder, "pharmacy_reference", prescription.hospital_id, "SV-PH"),
        fulfillment_status="closed_external" if pharmacy_choice == "external_pharmacy" else "pending",
        pharmacy_choice=pharmacy_choice,
        record_version=1,
    )
    db.add(order)
    db.flush()

    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        stable_id_str = raw.get("prescription_version_item_id") or raw.get("item_id")
        stable_item_id = UUID(str(stable_id_str)) if stable_id_str else UUID(int=0)
        qty_dec = _to_decimal_or_none(raw.get("quantity"))
        qty_unit = str(raw.get("quantity_unit") or "").strip() or None
        item_missing_qty = qty_dec is None or not qty_unit
        if item_missing_qty:
            needs_clarification = True
        raw_cat_id = raw.get("medication_catalog_id")
        db.add(
            PharmacyOrderItem(
                hospital_id=prescription.hospital_id,
                pharmacy_order_id=order.pharmacy_order_id,
                prescription_version_item_id=stable_item_id,
                medication_catalog_id=UUID(str(raw_cat_id)) if raw_cat_id else None,
                medication_name=str(raw.get("medication_name") or ""),
                generic_name=str(raw.get("generic_name") or "") or None,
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
                patient_instructions=str(raw.get("patient_instructions") or "") or None,
                prescribed_quantity=qty_dec,
                quantity_unit=qty_unit,
                supplied_quantity=Decimal("0"),
                preparing_quantity=Decimal("0"),
                fulfillment_status="clarification_required" if item_missing_qty else "pending",
            )
        )

    if needs_clarification and order.fulfillment_status != "closed_external":
        order.fulfillment_status = "clarification_required"

    db.add(
        PharmacyStatusEvent(
            hospital_id=prescription.hospital_id,
            pharmacy_order_id=order.pharmacy_order_id,
            from_status=None,
            to_status=order.fulfillment_status,
            actor_user_id=actor_user_id,
            note="Order created from approved prescription version",
        )
    )
    db.flush()
    return order


def _item_reconciliation_key(item: PharmacyOrderItem) -> tuple[str, str, str, str, str, str]:
    return (
        str(item.medication_catalog_id or ""),
        (item.medication_name or "").strip().lower(),
        (item.strength or "").strip().lower(),
        (item.strength_unit or "").strip().lower(),
        (item.formulation or "").strip().lower(),
        (item.quantity_unit or "").strip().lower(),
    )


def reconcile_pharmacy_order_on_amendment(
    db: Session,
    *,
    prescription: Prescription,
    new_version: PrescriptionVersion,
    actor_user_id: UUID | None,
) -> PharmacyOrder:
    """Supersede prior active pharmacy orders, preserve historical dispenses, and carry over line balances safely."""
    prior_orders = db.scalars(
        select(PharmacyOrder)
        .where(
            PharmacyOrder.hospital_id == prescription.hospital_id,
            PharmacyOrder.prescription_id == prescription.prescription_id,
            PharmacyOrder.prescription_version_id != new_version.version_id,
        )
        .with_for_update()
    ).all()

    supplied_by_key: dict[tuple[str, str, str, str, str, str], Decimal] = {}
    supplied_labels: dict[tuple[str, str, str, str, str, str], str] = {}
    prior_supplied_total = Decimal("0")
    for old_order in prior_orders:
        old_items = db.scalars(
            select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == old_order.pharmacy_order_id)
        ).all()
        for oi in old_items:
            sup = Decimal(oi.supplied_quantity or 0)
            prior_supplied_total += sup
            if sup > Decimal("0"):
                k = _item_reconciliation_key(oi)
                supplied_by_key[k] = supplied_by_key.get(k, Decimal("0")) + sup
                supplied_labels[k] = f"{oi.medication_name} ({sup} {oi.quantity_unit or ''})"
            if oi.fulfillment_status not in {"dispensed", "cancelled"}:
                oi.fulfillment_status = "superseded"
        if old_order.fulfillment_status not in {"dispensed", "cancelled", "superseded"}:
            from app.services.inventory import release_reservations_for_order

            release_reservations_for_order(
                db,
                hospital_id=prescription.hospital_id,
                order_id=old_order.pharmacy_order_id,
                actor_user_id=actor_user_id,
                release_reason="prescription_amended",
                commit=False,
            )
            _transition_order_status(
                db,
                order=old_order,
                to_status="superseded",
                actor_user_id=actor_user_id,
                note=f"Superseded by prescription version v{new_version.version_number}",
            )

    new_order = ensure_pharmacy_order_for_approved_version(
        db,
        prescription=prescription,
        version=new_version,
        actor_user_id=actor_user_id,
    )
    new_items = db.scalars(
        select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == new_order.pharmacy_order_id)
    ).all()

    hold_reasons: list[str] = []
    matched_keys: set[tuple[str, str, str, str, str, str]] = set()
    for ni in new_items:
        k = _item_reconciliation_key(ni)
        prior_sup = supplied_by_key.get(k, Decimal("0"))
        if prior_sup > Decimal("0"):
            matched_keys.add(k)
            ni.supplied_quantity = prior_sup
            if ni.prescribed_quantity is not None and prior_sup > Decimal(ni.prescribed_quantity):
                hold_reasons.append(
                    f"{ni.medication_name}: previously supplied {prior_sup} exceeds amended quantity {ni.prescribed_quantity}"
                )
            elif ni.prescribed_quantity is not None and prior_sup == Decimal(ni.prescribed_quantity):
                ni.fulfillment_status = "dispensed"
            else:
                ni.fulfillment_status = "partially_dispensed"

    for k, sup in supplied_by_key.items():
        if k not in matched_keys and sup > Decimal("0"):
            hold_reasons.append(f"Previously supplied line changed or removed: {supplied_labels[k]}")

    if prior_supplied_total > Decimal("0"):
        if new_order.fulfillment_status != "clarification_required":
            _transition_order_status(
                db,
                order=new_order,
                to_status="clarification_required",
                actor_user_id=actor_user_id,
                note="Amended after partial dispensing — pharmacist reconciliation required before further supply",
            )
        summary = "; ".join(hold_reasons) if hold_reasons else "Amended after partial dispensing; verify line balances before continuing."
        db.add(
            PharmacyClarification(
                hospital_id=prescription.hospital_id,
                pharmacy_order_id=new_order.pharmacy_order_id,
                requested_by_user_id=actor_user_id or prescription.doctor_id,
                assigned_doctor_id=prescription.doctor_id,
                reason_category="amendment_reconciliation",
                explanation=summary[:1000],
                status="open",
            )
        )
    return new_order


def cancel_pharmacy_orders_for_prescription(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    actor_user_id: UUID | None,
    reason: str,
) -> None:
    orders = db.scalars(
        select(PharmacyOrder)
        .where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.prescription_id == prescription_id,
        )
        .with_for_update()
    ).all()
    for order in orders:
        if order.fulfillment_status in {"dispensed", "cancelled", "superseded"}:
            continue
        from app.services.inventory import release_reservations_for_order

        release_reservations_for_order(
            db,
            hospital_id=hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=actor_user_id,
            release_reason="prescription_cancelled",
            commit=False,
        )
        _transition_order_status(
            db,
            order=order,
            to_status="cancelled",
            actor_user_id=actor_user_id,
            note=f"Prescription cancelled: {reason}",
        )
        items = db.scalars(
            select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
        ).all()
        for it in items:
            if it.fulfillment_status != "dispensed":
                it.fulfillment_status = "cancelled"


def _serialize_order_item(item: PharmacyOrderItem) -> dict[str, object]:
    prescribed = Decimal(item.prescribed_quantity) if item.prescribed_quantity is not None else None
    supplied = Decimal(item.supplied_quantity or 0)
    remaining = (prescribed - supplied) if prescribed is not None else None
    if remaining is not None and remaining < Decimal("0"):
        remaining = Decimal("0")
    return {
        "pharmacy_order_item_id": str(item.pharmacy_order_item_id),
        "prescription_version_item_id": str(item.prescription_version_item_id),
        "medication_catalog_id": str(item.medication_catalog_id) if item.medication_catalog_id else None,
        "medication_name": item.medication_name,
        "generic_name": item.generic_name,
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
        "patient_instructions": item.patient_instructions,
        "prescribed_quantity": str(prescribed) if prescribed is not None else None,
        "quantity_unit": item.quantity_unit,
        "supplied_quantity": str(supplied),
        "remaining_quantity": str(remaining) if remaining is not None else None,
        "preparing_quantity": str(Decimal(item.preparing_quantity or 0)),
        "preparation_verified": item.preparation_verified,
        "partial_dispense_allowed": item.partial_dispense_allowed,
        "fulfillment_status": item.fulfillment_status,
        "record_version": item.record_version,
    }


def _enrich_order_item_with_inventory(db: Session, *, hospital_id: UUID, item: PharmacyOrderItem) -> dict[str, object]:
    base = _serialize_order_item(item)
    from app.models import InventoryBatch, InventoryReservationItem
    from app.services.inventory import (
        get_or_create_inventory_config,
        get_product_stock_summary,
        resolve_product_for_order_item,
    )

    cfg = get_or_create_inventory_config(db, hospital_id)
    prod = resolve_product_for_order_item(db, hospital_id=hospital_id, order_item=item)
    if prod is None:
        base["inventory"] = {"inventory_enabled": cfg.inventory_enabled, "mapped": False}
        return base

    summary = get_product_stock_summary(db, hospital_id=hospital_id, product_id=prod.product_id)
    first_eligible = next((b for b in summary["batches"] if b["eligible"] and Decimal(str(b["available_quantity"])) > Decimal("0")), None)
    active_res = db.scalars(
        select(InventoryReservationItem).where(
            InventoryReservationItem.hospital_id == hospital_id,
            InventoryReservationItem.pharmacy_order_item_id == item.pharmacy_order_item_id,
            InventoryReservationItem.status == "active",
        )
    ).all()
    res_batch_ids = [r.batch_id for r in active_res]
    b_map = (
        {
            b.batch_id: b
            for b in db.scalars(select(InventoryBatch).where(InventoryBatch.batch_id.in_(res_batch_ids))).all()
        }
        if res_batch_ids
        else {}
    )
    order_reserved = sum((Decimal(r.reserved_quantity) - Decimal(r.consumed_quantity) for r in active_res), Decimal("0"))
    base["inventory"] = {
        "inventory_enabled": cfg.inventory_enabled,
        "mapped": True,
        "product_id": summary["product_id"],
        "sku": summary["sku"],
        "barcode": summary["barcode"],
        "physical_quantity": summary["physical_quantity"],
        "reserved_quantity": summary["reserved_quantity"],
        "available_quantity": summary["available_quantity"],
        "order_reserved_quantity": str(order_reserved),
        "suggested_batch_number": first_eligible["batch_number"] if first_eligible else None,
        "suggested_expiry_date": first_eligible["expiry_date"] if first_eligible else None,
        "suggested_location": first_eligible["location_name"] if first_eligible else None,
        "suggested_rack": first_eligible["rack_code"] if first_eligible else None,
        "reserved_batches": [
            {
                "reservation_item_id": str(r.reservation_item_id),
                "batch_id": str(r.batch_id),
                "batch_number": b_map[r.batch_id].batch_number if r.batch_id in b_map else None,
                "expiry_date": b_map[r.batch_id].expiry_date.isoformat() if r.batch_id in b_map and b_map[r.batch_id].expiry_date else None,
                "reserved_quantity": str(r.reserved_quantity),
                "consumed_quantity": str(r.consumed_quantity),
                "remaining_quantity": str(Decimal(r.reserved_quantity) - Decimal(r.consumed_quantity)),
                "unit": r.unit,
            }
            for r in active_res
        ],
    }
    return base


def get_authorized_pharmacy_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    order = db.scalar(
        select(PharmacyOrder).where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.pharmacy_order_id == order_id,
        )
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})

    rx = db.scalar(select(Prescription).where(Prescription.prescription_id == order.prescription_id))
    ver = db.scalar(select(PrescriptionVersion).where(PrescriptionVersion.version_id == order.prescription_version_id))
    patient = db.scalar(select(Patient).where(Patient.patient_id == order.patient_id))
    doctor = db.scalar(select(Doctor).where(Doctor.doctor_id == order.doctor_id))
    dept = db.scalar(select(Department).where(Department.department_id == doctor.department_id)) if doctor else None

    items = db.scalars(
        select(PharmacyOrderItem).where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
    ).all()
    clarifications = db.scalars(
        select(PharmacyClarification)
        .where(PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id)
        .order_by(PharmacyClarification.created_at.desc())
    ).all()
    dispenses = db.scalars(
        select(PharmacyDispense)
        .where(PharmacyDispense.pharmacy_order_id == order.pharmacy_order_id)
        .order_by(PharmacyDispense.handover_timestamp.desc())
    ).all()
    events = db.scalars(
        select(PharmacyStatusEvent)
        .where(PharmacyStatusEvent.pharmacy_order_id == order.pharmacy_order_id)
        .order_by(PharmacyStatusEvent.created_at.asc())
    ).all()

    dispense_list: list[dict[str, object]] = []
    for disp in dispenses:
        d_items = db.scalars(
            select(PharmacyDispenseItem).where(PharmacyDispenseItem.dispense_id == disp.dispense_id)
        ).all()
        dispense_list.append(
            {
                "dispense_id": str(disp.dispense_id),
                "receipt_reference": disp.receipt_reference,
                "verification_method": disp.verification_method,
                "handover_timestamp": _as_utc(disp.handover_timestamp).isoformat(),
                "status": disp.status,
                "items": [
                    {
                        "dispense_item_id": str(di.dispense_item_id),
                        "pharmacy_order_item_id": str(di.pharmacy_order_item_id),
                        "supplied_quantity": str(Decimal(di.supplied_quantity)),
                        "quantity_unit": di.quantity_unit,
                        "medication_identity_reference": di.medication_identity_reference,
                        "batch_reference": di.batch_reference,
                    }
                    for di in d_items
                ],
            }
        )

    record_audit_event(
        db,
        "pharmacy.order_viewed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        commit=True,
    )

    return {
        "pharmacy_order_id": str(order.pharmacy_order_id),
        "pharmacy_reference": order.pharmacy_reference,
        "prescription_id": str(order.prescription_id),
        "prescription_reference": rx.prescription_reference if rx else "",
        "prescription_status": rx.status if rx else "",
        "approved_version": ver.version_number if ver else 1,
        "approved_at": _as_utc(ver.approved_at).isoformat() if ver else None,
        "fulfillment_status": order.fulfillment_status,
        "pharmacy_choice": order.pharmacy_choice,
        "record_version": order.record_version,
        "patient": {
            "patient_id": str(patient.patient_id) if patient else "",
            "full_name": patient.full_name if patient else "",
            "medical_record_number": patient.medical_record_number if patient else None,
            "identity_verification_status": patient.identity_verification_status if patient else "unverified_voice",
            "date_of_birth": patient.date_of_birth.isoformat() if patient and patient.date_of_birth else None,
            "reported_age_years": patient.reported_age_years if patient else None,
        },
        "patient_verified": order.patient_verified,
        "verification_method": order.verification_method,
        "verified_at": _as_utc(order.verified_at).isoformat() if order.verified_at else None,
        "doctor": {
            "doctor_id": str(doctor.doctor_id) if doctor else "",
            "display_name": doctor.display_name if doctor else "",
            "department_name": dept.name if dept else "",
        },
        "items": [_enrich_order_item_with_inventory(db, hospital_id=hospital_id, item=it) for it in items],
        "clarifications": [
            {
                "clarification_id": str(c.clarification_id),
                "pharmacy_order_item_id": str(c.pharmacy_order_item_id) if c.pharmacy_order_item_id else None,
                "reason_category": c.reason_category,
                "explanation": c.explanation,
                "status": c.status,
                "resolution_note": c.resolution_note,
                "created_at": _as_utc(c.created_at).isoformat(),
                "resolved_at": _as_utc(c.resolved_at).isoformat() if c.resolved_at else None,
            }
            for c in clarifications
        ],
        "dispenses": dispense_list,
        "events": [
            {
                "event_id": str(e.event_id),
                "from_status": e.from_status,
                "to_status": e.to_status,
                "note": e.note,
                "created_at": _as_utc(e.created_at).isoformat(),
            }
            for e in events
        ],
        "created_at": _as_utc(order.created_at).isoformat(),
        "updated_at": _as_utc(order.updated_at).isoformat(),
    }


def get_pharmacy_dashboard(
    db: Session,
    *,
    hospital_id: UUID,
    status_filter: str | None = None,
    search_query: str = "",
    limit: int = 30,
    offset: int = 0,
) -> dict[str, object]:
    all_orders = db.scalars(
        select(PharmacyOrder).where(PharmacyOrder.hospital_id == hospital_id)
    ).all()
    counts = {
        "pending": 0,
        "under_review": 0,
        "preparing": 0,
        "ready_for_collection": 0,
        "partially_dispensed": 0,
        "dispensed": 0,
        "clarification_required": 0,
    }
    for o in all_orders:
        if o.fulfillment_status in counts:
            counts[o.fulfillment_status] += 1

    stmt = (
        select(PharmacyOrder, Prescription.prescription_reference, Patient.full_name, Patient.medical_record_number, Doctor.display_name)
        .join(Prescription, Prescription.prescription_id == PharmacyOrder.prescription_id)
        .join(Patient, Patient.patient_id == PharmacyOrder.patient_id)
        .join(Doctor, (Doctor.hospital_id == PharmacyOrder.hospital_id) & (Doctor.doctor_id == PharmacyOrder.doctor_id))
        .where(PharmacyOrder.hospital_id == hospital_id)
    )
    if status_filter:
        stmt = stmt.where(PharmacyOrder.fulfillment_status == status_filter)
    q = search_query.strip().lower()
    if q:
        like_q = f"%{q}%"
        stmt = stmt.where(
            or_(
                func.lower(PharmacyOrder.pharmacy_reference).like(like_q),
                func.lower(Prescription.prescription_reference).like(like_q),
                func.lower(func.coalesce(Patient.medical_record_number, "")).like(like_q),
                func.lower(Patient.full_name).like(like_q),
            )
        )
    rows = db.execute(
        stmt.order_by(PharmacyOrder.created_at.desc()).offset(offset).limit(limit)
    ).all()

    return {
        "metrics": counts,
        "orders": [
            {
                "pharmacy_order_id": str(o.pharmacy_order_id),
                "pharmacy_reference": o.pharmacy_reference,
                "prescription_reference": rx_ref,
                "patient_name": p_name,
                "patient_mrn": p_mrn,
                "doctor_name": d_name,
                "fulfillment_status": o.fulfillment_status,
                "patient_verified": o.patient_verified,
                "created_at": _as_utc(o.created_at).isoformat(),
            }
            for o, rx_ref, p_name, p_mrn, d_name in rows
        ],
    }


def scan_pharmacy_qr(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    qr_payload: str,
) -> dict[str, object]:
    cleaned = qr_payload.strip()
    m = _QR_RE.fullmatch(cleaned)
    if m:
        rx_ref, ver_str, _status_label = m.groups()
        ver_num = int(ver_str)
    elif cleaned.upper().startswith("SV-RX-"):
        rx_ref = cleaned.upper()
        ver_num = None
    else:
        raise HTTPException(status_code=422, detail={"code": "INVALID_QR_FORMAT", "message": "Unsupported prescription QR or reference format."})

    rx = db.scalar(
        select(Prescription).where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_reference == rx_ref,
        )
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found in this hospital."})
    if rx.status in {"draft", "awaiting_review"}:
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_NOT_APPROVED", "message": "Draft prescriptions cannot be retrieved for dispensing."})
    if rx.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_CANCELLED", "message": "This prescription has been cancelled."})
    if ver_num is not None and ver_num != rx.current_version:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PRESCRIPTION_SUPERSEDED",
                "message": f"Scanned version v{ver_num} is superseded by v{rx.current_version}.",
            },
        )

    ver = db.scalar(
        select(PrescriptionVersion).where(
            PrescriptionVersion.prescription_id == rx.prescription_id,
            PrescriptionVersion.version_number == rx.current_version,
            PrescriptionVersion.status_at_version == "approved",
        )
    )
    if ver is None:
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_NOT_APPROVED", "message": "No active approved prescription version found."})

    order = db.scalar(
        select(PharmacyOrder).where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.prescription_version_id == ver.version_id,
        )
    )
    if order is None:
        order = ensure_pharmacy_order_for_approved_version(db, prescription=rx, version=ver, actor_user_id=actor_user_id)
        db.commit()

    record_audit_event(
        db,
        "pharmacy.qr_scanned",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        commit=True,
    )
    return get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)


def verify_pharmacy_patient(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    verification_method: str,
    verification_note: str | None = None,
) -> dict[str, object]:
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})
    if order.fulfillment_status in {"cancelled", "superseded", "expired"}:
        raise HTTPException(status_code=409, detail={"code": "ORDER_NOT_ELIGIBLE", "message": f"Order is {order.fulfillment_status}."})
    method = verification_method.strip()
    if method not in APPROVED_VERIFICATION_METHODS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_VERIFICATION_METHOD",
                "message": f"Verification method must be one of: {', '.join(sorted(APPROVED_VERIFICATION_METHODS))}.",
            },
        )
    patient = db.scalar(
        select(Patient).where(Patient.hospital_id == hospital_id, Patient.patient_id == order.patient_id)
    )
    if patient is None or patient.status != "active" or patient.reconciled_into_patient_id is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "PATIENT_NOT_CANONICAL", "message": "Patient record must be active and canonical before verification."},
        )

    now = datetime.now(timezone.utc)
    order.patient_verified = True
    order.verification_method = method
    order.verified_by_user_id = actor_user_id
    order.verified_at = now
    order.verification_note = verification_note.strip() if verification_note else None
    if order.fulfillment_status in {"pending", "awaiting_patient_verification"}:
        _transition_order_status(db, order=order, to_status="under_review", actor_user_id=actor_user_id, note=f"Patient verified via {order.verification_method}")

    record_audit_event(
        db,
        "pharmacy.patient_verified",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        details={"method": order.verification_method},
        commit=False,
    )
    db.commit()
    return get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)


def prepare_pharmacy_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    items: list[dict[str, object]],
    mark_ready: bool = False,
) -> dict[str, object]:
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})
    if order.fulfillment_status in {"cancelled", "superseded", "dispensed", "closed_external"}:
        raise HTTPException(status_code=409, detail={"code": "ORDER_NOT_ELIGIBLE", "message": f"Order is {order.fulfillment_status}."})

    db_items = {
        it.pharmacy_order_item_id: it
        for it in db.scalars(
            select(PharmacyOrderItem)
            .where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
            .with_for_update()
        ).all()
    }
    for req in items:
        item_id = UUID(str(req["pharmacy_order_item_id"]))
        oi = db_items.get(item_id)
        if oi is None:
            raise HTTPException(status_code=404, detail={"code": "ORDER_ITEM_NOT_FOUND", "message": "Pharmacy order item not found."})
        prep_qty = _to_decimal_or_none(req.get("preparing_quantity")) or Decimal("0")
        if oi.prescribed_quantity is not None:
            remaining = Decimal(oi.prescribed_quantity) - Decimal(oi.supplied_quantity or 0)
            if prep_qty > remaining:
                raise HTTPException(status_code=422, detail={"code": "INSUFFICIENT_AUTHORIZED_BALANCE", "message": "Preparing quantity exceeds remaining balance."})
        oi.preparing_quantity = prep_qty
        oi.preparation_verified = bool(req.get("preparation_verified", False))
        if mark_ready and not oi.preparation_verified:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "PREPARATION_VERIFICATION_REQUIRED",
                    "message": f"Item '{oi.medication_name}' must be explicitly verified during preparation before marking ready.",
                },
            )
        if mark_ready and prep_qty <= Decimal("0"):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "ZERO_PREPARED_QUANTITY",
                    "message": f"Item '{oi.medication_name}' must have a positive prepared quantity before marking ready.",
                },
            )
        if oi.fulfillment_status in {"pending", "preparing"}:
            oi.fulfillment_status = "ready" if mark_ready else "preparing"

    if mark_ready:
        for oi in db_items.values():
            if oi.fulfillment_status not in {"dispensed", "cancelled", "superseded"} and (
                not oi.preparation_verified or Decimal(oi.preparing_quantity or 0) <= Decimal("0")
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "PREPARATION_VERIFICATION_REQUIRED",
                        "message": f"All active items including '{oi.medication_name}' must have positive verified preparation before marking ready.",
                    },
                )

    now = datetime.now(timezone.utc)
    order.assigned_pharmacist_id = actor_user_id
    if order.prepared_at is None:
        order.prepared_at = now
    if mark_ready:
        order.ready_at = now
        if order.fulfillment_status != "clarification_required":
            _transition_order_status(db, order=order, to_status="ready_for_collection", actor_user_id=actor_user_id, note="Order prepared and ready for collection")
            from app.services.notifications import queue_medicine_ready_notification

            queue_medicine_ready_notification(
                db,
                hospital_id=hospital_id,
                appointment_id=order.appointment_id,
                pharmacy_order_id=order.pharmacy_order_id,
                prescription_version_id=order.prescription_version_id,
            )
    elif order.fulfillment_status in {"pending", "awaiting_patient_verification", "under_review"}:
        _transition_order_status(db, order=order, to_status="preparing", actor_user_id=actor_user_id, note="Preparation started")

    db.commit()
    _emit_pharmacy_ws_event(
        hospital_id=hospital_id,
        event_type="pharmacy.ready" if mark_ready else "pharmacy.preparation_started",
        order=order,
    )
    return get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)


def dispense_medications_atomic(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    expected_record_version: int,
    confirm_handover: bool,
    verification_method: str,
    items: list[dict[str, object]],
    idempotency_key: str | None = None,
    can_override_barcode: bool = False,
) -> dict[str, object]:
    if not settings.pharmacy_dispensing_enabled:
        raise HTTPException(status_code=503, detail={"code": "DISPENSING_DISABLED", "message": "Pharmacy dispensing is currently disabled."})
    if settings.app_environment == "production" and not settings.pharmacy_production_dispensing_enabled:
        raise HTTPException(status_code=503, detail={"code": "DISPENSING_DISABLED", "message": "Production dispensing requires governance approval."})
    if not confirm_handover:
        raise HTTPException(status_code=422, detail={"code": "CONFIRMATION_REQUIRED", "message": "Explicit handover confirmation is required."})
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key header is required for medication handover."})
    if not items:
        raise HTTPException(status_code=422, detail={"code": "NO_ITEMS_SELECTED", "message": "Select at least one medication item to dispense."})

    seen_item_ids: set[str] = set()
    for req_item in items:
        sid = str(req_item["pharmacy_order_item_id"])
        if sid in seen_item_ids:
            raise HTTPException(status_code=422, detail={"code": "DUPLICATE_ORDER_ITEM", "message": "Duplicate medication item in dispensing request."})
        seen_item_ids.add(sid)

    canonical_payload = json.dumps(
        sorted(
            [
                {
                    "id": str(i["pharmacy_order_item_id"]),
                    "qty": str(i["supplied_quantity"]),
                    "unit": str(i.get("quantity_unit") or ""),
                }
                for i in items
            ],
            key=lambda x: x["id"],
        ),
        sort_keys=True,
    )
    req_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})

    if idempotency_key:
        existing_disp = db.scalar(
            select(PharmacyDispense).where(
                PharmacyDispense.hospital_id == hospital_id,
                PharmacyDispense.pharmacy_order_id == order.pharmacy_order_id,
                PharmacyDispense.idempotency_key == idempotency_key,
            )
        )
        if existing_disp is not None:
            if existing_disp.request_hash != req_hash:
                raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key was reused with different dispensing quantities."})
            payload = get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)
            payload["dispense_id"] = str(existing_disp.dispense_id)
            payload["receipt_reference"] = existing_disp.receipt_reference
            return payload

    rx = db.scalar(select(Prescription).where(Prescription.prescription_id == order.prescription_id).with_for_update())
    if rx is None or rx.status == "cancelled":
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_CANCELLED", "message": "Cancelled prescriptions cannot be dispensed."})
    if rx.status != "approved":
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_NOT_APPROVED", "message": "Prescription is not approved for dispensing."})
    ver = db.scalar(select(PrescriptionVersion).where(PrescriptionVersion.version_id == order.prescription_version_id))
    if ver is None or ver.status_at_version != "approved" or ver.version_number != rx.current_version:
        raise HTTPException(status_code=409, detail={"code": "PRESCRIPTION_SUPERSEDED", "message": "Prescription version has been superseded."})
    issuance_mode = (ver.snapshot_json or {}).get("issuance_mode")
    if settings.app_environment == "production" and issuance_mode != "production_authorized":
        raise HTTPException(status_code=403, detail={"code": "DEMO_PRESCRIPTION_NOT_DISPENSABLE", "message": "Only production-authorized prescriptions can be dispensed in production."})

    if order.fulfillment_status in {"cancelled", "superseded", "expired", "closed_external"}:
        raise HTTPException(status_code=409, detail={"code": "ORDER_NOT_ELIGIBLE", "message": f"Order is {order.fulfillment_status}."})
    if order.fulfillment_status == "clarification_required":
        raise HTTPException(status_code=409, detail={"code": "CLARIFICATION_REQUIRED", "message": "Order is on hold pending clarification or amendment reconciliation."})
    if order.fulfillment_status == "dispensed":
        raise HTTPException(status_code=409, detail={"code": "ALREADY_DISPENSED", "message": "Order has already been completely dispensed."})
    if not order.patient_verified or order.verified_at is None:
        raise HTTPException(status_code=409, detail={"code": "PATIENT_VERIFICATION_REQUIRED", "message": "Verify patient identity before medication handover."})
    if _as_utc(order.verified_at) < datetime.now(timezone.utc) - timedelta(hours=VERIFICATION_VALIDITY_HOURS):
        raise HTTPException(status_code=409, detail={"code": "PATIENT_VERIFICATION_EXPIRED", "message": "Patient identity verification has expired. Re-verify before handover."})
    if order.record_version != expected_record_version:
        raise HTTPException(status_code=409, detail={"code": "ORDER_VERSION_CONFLICT", "message": "Pharmacy order was updated by another session.", "current_version": order.record_version})

    open_clar = db.scalar(
        select(PharmacyClarification.clarification_id)
        .where(
            PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
            PharmacyClarification.status == "open",
        )
        .limit(1)
    )
    if open_clar is not None:
        raise HTTPException(status_code=409, detail={"code": "CLARIFICATION_REQUIRED", "message": "Resolve open doctor clarification before dispensing."})

    db_items = {
        it.pharmacy_order_item_id: it
        for it in db.scalars(
            select(PharmacyOrderItem)
            .where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
            .order_by(PharmacyOrderItem.pharmacy_order_item_id.asc())
            .with_for_update()
        ).all()
    }

    now = datetime.now(timezone.utc)
    dispense = PharmacyDispense(
        hospital_id=hospital_id,
        pharmacy_order_id=order.pharmacy_order_id,
        prescription_version_id=order.prescription_version_id,
        pharmacist_user_id=actor_user_id,
        receipt_reference=_gen_ref(db, PharmacyDispense, "receipt_reference", hospital_id, "SV-DISP"),
        verification_method=verification_method.strip() or (order.verification_method or "staff_verified"),
        handover_timestamp=now,
        idempotency_key=idempotency_key,
        request_hash=req_hash,
        status="completed",
    )
    db.add(dispense)
    db.flush()
    disp_items_created: list[PharmacyDispenseItem] = []

    for req in items:
        item_id = UUID(str(req["pharmacy_order_item_id"]))
        oi = db_items.get(item_id)
        if oi is None:
            raise HTTPException(status_code=404, detail={"code": "ORDER_ITEM_NOT_FOUND", "message": "Pharmacy order item not found."})
        if oi.prescribed_quantity is None or not oi.quantity_unit:
            raise HTTPException(status_code=422, detail={"code": "MEDICATION_QUANTITY_MISSING", "message": f"{oi.medication_name} lacks clinician-authorized quantity/unit."})

        raw_qty = str(req["supplied_quantity"]).strip()
        if not _POSITIVE_QTY_RE.fullmatch(raw_qty):
            raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": "Supplied quantity must be a positive decimal (max 4 decimal places)."})
        try:
            qty = Decimal(raw_qty)
        except (InvalidOperation, ValueError):
            raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": "Supplied quantity must be a valid positive decimal."})
        if qty <= Decimal("0") or qty > _MAX_DISPENSE_QTY:
            raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": "Supplied quantity is out of permitted range."})

        unit = str(req.get("quantity_unit") or "").strip()
        if unit.lower() != oi.quantity_unit.strip().lower():
            raise HTTPException(status_code=422, detail={"code": "UNIT_MISMATCH", "message": f"Unit '{unit}' does not match authorized unit '{oi.quantity_unit}'."})

        remaining = Decimal(oi.prescribed_quantity) - Decimal(oi.supplied_quantity or 0)
        if remaining <= Decimal("0"):
            raise HTTPException(status_code=409, detail={"code": "ALREADY_DISPENSED", "message": f"{oi.medication_name} has already been completely dispensed."})
        if qty > remaining:
            raise HTTPException(
                status_code=422,
                detail={"code": "INSUFFICIENT_AUTHORIZED_BALANCE", "message": f"Requested {qty} {unit} exceeds remaining {remaining} {oi.quantity_unit}."},
            )
        if qty < remaining and not oi.partial_dispense_allowed:
            raise HTTPException(status_code=422, detail={"code": "PARTIAL_DISPENSE_NOT_ALLOWED", "message": f"Partial dispensing is not permitted for {oi.medication_name}."})
        prepared_qty = Decimal(oi.preparing_quantity or 0)
        if not oi.preparation_verified or prepared_qty <= Decimal("0"):
            raise HTTPException(
                status_code=422,
                detail={"code": "PREPARATION_VERIFICATION_REQUIRED", "message": f"{oi.medication_name} must be prepared and verified before handover."},
            )
        if qty > prepared_qty:
            raise HTTPException(
                status_code=422,
                detail={"code": "INSUFFICIENT_PREPARED_QUANTITY", "message": f"Requested {qty} {unit} exceeds prepared quantity {prepared_qty}."},
            )

        oi.supplied_quantity = Decimal(oi.supplied_quantity or 0) + qty
        oi.preparing_quantity = max(Decimal("0"), prepared_qty - qty)
        oi.record_version += 1
        new_rem = Decimal(oi.prescribed_quantity) - oi.supplied_quantity
        if new_rem > Decimal("0") and oi.preparing_quantity == Decimal("0"):
            oi.preparation_verified = False
        oi.fulfillment_status = "dispensed" if new_rem == Decimal("0") else "partially_dispensed"

        disp_item = PharmacyDispenseItem(
            hospital_id=hospital_id,
            dispense_id=dispense.dispense_id,
            pharmacy_order_item_id=oi.pharmacy_order_item_id,
            supplied_quantity=qty,
            quantity_unit=oi.quantity_unit,
            medication_identity_reference=str(req.get("medication_identity_reference") or oi.medication_name),
            batch_reference=str(req.get("batch_reference") or "") or None,
        )
        db.add(disp_item)
        db.flush()
        disp_items_created.append(disp_item)

        # Phase 6.4: Atomic stock deduction when hospital inventory module is enabled
        from app.models import (
            DispenseBatchAllocation,
            InventoryBalance,
            InventoryBatch,
            InventoryMovement,
            InventoryReservation,
            InventoryReservationItem,
        )
        from app.services.inventory import (
            _hospital_today,
            evaluate_product_and_expiry_alerts,
            expire_stale_reservations,
            get_or_create_inventory_config,
            is_batch_eligible_for_dispense,
            lookup_product_or_batch_by_barcode,
            parse_gs1_or_plain_barcode,
            resolve_product_for_order_item,
            select_fefo_allocations,
        )

        inv_cfg = get_or_create_inventory_config(db, hospital_id)
        if inv_cfg.inventory_enabled:
            expire_stale_reservations(db, hospital_id=hospital_id, now=now, commit=False)
            prod = resolve_product_for_order_item(db, hospital_id=hospital_id, order_item=oi)
            if prod is None:
                if inv_cfg.enforce_strict_mapping:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "code": "UNMAPPED_INVENTORY_PRODUCT",
                            "message": f"'{oi.medication_name}' has no verified inventory product mapping.",
                        },
                    )
            else:
                hosp_today = _hospital_today(db, hospital_id, now)
                order_res_headers = db.scalars(
                    select(InventoryReservation)
                    .where(
                        InventoryReservation.hospital_id == hospital_id,
                        InventoryReservation.pharmacy_order_item_id == oi.pharmacy_order_item_id,
                        InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
                    )
                    .with_for_update()
                ).all()
                for rh in order_res_headers:
                    rh_exp = rh.expires_at.replace(tzinfo=timezone.utc) if rh.expires_at.tzinfo is None else rh.expires_at
                    if rh_exp <= now:
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "code": "RESERVATION_EXPIRED",
                                "message": f"Inventory reservation for '{oi.medication_name}' has expired. Renew or re-reserve stock before handover.",
                            },
                        )

                res_items = db.scalars(
                    select(InventoryReservationItem)
                    .join(InventoryBatch, InventoryBatch.batch_id == InventoryReservationItem.batch_id)
                    .where(
                        InventoryReservationItem.hospital_id == hospital_id,
                        InventoryReservationItem.pharmacy_order_item_id == oi.pharmacy_order_item_id,
                        InventoryReservationItem.status == "active",
                    )
                    .order_by(InventoryBatch.expiry_date.asc().nullslast(), InventoryReservationItem.reservation_item_id.asc())
                    .with_for_update(of=InventoryReservationItem)
                ).all()
                for ri_chk in res_items:
                    b_chk = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_id == ri_chk.batch_id))
                    if b_chk is not None:
                        elig_chk, reason_chk = is_batch_eligible_for_dispense(
                            b_chk, hospital_today=hosp_today, min_shelf_life_days=inv_cfg.min_shelf_life_days
                        )
                        if not elig_chk:
                            err_code = "BATCH_RECALLED" if reason_chk == "recalled" else "BATCH_INELIGIBLE"
                            raise HTTPException(
                                status_code=409,
                                detail={"code": err_code, "message": reason_chk or "Reserved batch is not eligible for dispensing."},
                            )

                scanned_bc = str(req.get("scanned_barcode") or "").strip()
                scanned_batch_arg = str(req.get("scanned_batch_number") or "").strip()
                raw_batch_scans = req.get("batch_scans") or []
                override_reason = str(req.get("barcode_override_reason") or "").strip()
                override_used = False

                verified_batches: dict[str, str] = {}
                if isinstance(raw_batch_scans, list):
                    for bs in raw_batch_scans:
                        if not isinstance(bs, dict):
                            continue
                        b_num = str(bs.get("batch_number") or "").strip()
                        b_code = str(bs.get("scanned_barcode") or "").strip()
                        if not b_code:
                            continue
                        try:
                            bs_res = lookup_product_or_batch_by_barcode(db, hospital_id=hospital_id, raw_barcode=b_code)
                        except HTTPException as exc:
                            if exc.status_code == 404:
                                raise HTTPException(
                                    status_code=422,
                                    detail={
                                        "code": "BARCODE_MISMATCH",
                                        "message": f"Scanned barcode '{b_code}' does not match '{prod.product_name}'.",
                                    },
                                ) from exc
                            raise
                        if str(bs_res["product"]["product_id"]) != str(prod.product_id):
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "code": "BARCODE_MISMATCH",
                                    "message": f"Scanned barcode '{b_code}' does not match '{prod.product_name}'. Automatic substitution is prohibited.",
                                },
                            )
                        parsed_bs = parse_gs1_or_plain_barcode(b_code)
                        resolved_lot = parsed_bs["batch_number"] or bs_res.get("matched_batch_number") or b_num
                        if prod.requires_batch_tracking and not resolved_lot:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "code": "BATCH_SCAN_REQUIRED",
                                    "message": "A product-only barcode cannot establish batch identity when batch tracking is required.",
                                },
                            )
                        if parsed_bs["batch_number"] and b_num and parsed_bs["batch_number"] != b_num:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "code": "BATCH_SCAN_MISMATCH",
                                    "message": f"Conflicting batch identifiers: GS1 lot '{parsed_bs['batch_number']}' vs '{b_num}'.",
                                },
                            )
                        if resolved_lot:
                            if str(resolved_lot) in verified_batches:
                                raise HTTPException(
                                    status_code=422,
                                    detail={"code": "DUPLICATE_BATCH_SCAN", "message": f"Duplicate scan for batch '{resolved_lot}'."},
                                )
                            verified_batches[str(resolved_lot)] = b_code

                if scanned_bc:
                    try:
                        scan_res = lookup_product_or_batch_by_barcode(db, hospital_id=hospital_id, raw_barcode=scanned_bc)
                    except HTTPException as exc:
                        if exc.status_code == 404:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "code": "BARCODE_MISMATCH",
                                    "message": f"Scanned barcode '{scanned_bc}' does not match '{prod.product_name}'. Automatic substitution is prohibited.",
                                },
                            ) from exc
                        raise
                    if str(scan_res["product"]["product_id"]) != str(prod.product_id):
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "code": "BARCODE_MISMATCH",
                                "message": f"Scanned barcode does not match '{prod.product_name}'. Automatic substitution is prohibited.",
                            },
                        )
                    parsed_single = parse_gs1_or_plain_barcode(scanned_bc)
                    if parsed_single["batch_number"] and scanned_batch_arg and parsed_single["batch_number"] != scanned_batch_arg:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "code": "BATCH_SCAN_MISMATCH",
                                "message": f"Conflicting batch identifiers: GS1 lot '{parsed_single['batch_number']}' vs '{scanned_batch_arg}'.",
                            },
                        )
                    single_scanned_lot = parsed_single["batch_number"] or scan_res.get("matched_batch_number") or (scanned_batch_arg or None)
                    if prod.requires_batch_tracking and not single_scanned_lot:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "code": "BATCH_SCAN_REQUIRED",
                                "message": "A product-only barcode cannot establish batch identity when batch tracking is required.",
                            },
                        )
                    if single_scanned_lot:
                        verified_batches[str(single_scanned_lot)] = scanned_bc
                elif inv_cfg.require_barcode_on_dispense and not verified_batches:
                    if override_reason:
                        if not can_override_barcode:
                            raise HTTPException(
                                status_code=403,
                                detail={"code": "BARCODE_OVERRIDE_DENIED", "message": "You do not have permission to override mandatory barcode verification."},
                            )
                        if len(override_reason) < 5:
                            raise HTTPException(
                                status_code=422,
                                detail={"code": "OVERRIDE_REASON_REQUIRED", "message": "Provide a clear barcode override reason (min 5 chars)."},
                            )
                        override_used = True
                        record_audit_event(
                            db,
                            "pharmacy.barcode_override",
                            "success",
                            hospital_id=hospital_id,
                            actor_user_id=actor_user_id,
                            target_type="pharmacy_order",
                            target_id=order.pharmacy_order_id,
                            details={"item_id": str(oi.pharmacy_order_item_id), "reason": override_reason},
                            commit=False,
                        )
                    else:
                        raise HTTPException(
                            status_code=422,
                            detail={"code": "BARCODE_SCAN_REQUIRED", "message": f"Scan product and batch barcode for '{prod.product_name}' before handover."},
                        )

                if not res_items:
                    expired_res = db.scalar(
                        select(InventoryReservation.reservation_id)
                        .where(
                            InventoryReservation.hospital_id == hospital_id,
                            InventoryReservation.pharmacy_order_item_id == oi.pharmacy_order_item_id,
                            InventoryReservation.status == "expired",
                        )
                        .limit(1)
                    )
                    if expired_res is not None:
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "code": "RESERVATION_EXPIRED",
                                "message": f"Inventory reservation for '{oi.medication_name}' has expired. Renew or re-reserve stock before handover.",
                            },
                        )

                def _assert_batch_verified(b_num: str) -> None:
                    if not inv_cfg.require_barcode_on_dispense or not prod.requires_batch_tracking or override_used:
                        return
                    if b_num in verified_batches:
                        return
                    if verified_batches:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "code": "BATCH_SCAN_MISMATCH",
                                "message": f"Allocated batch '{b_num}' was not verified (scanned: {', '.join(verified_batches.keys())}).",
                            },
                        )
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "BATCH_SCAN_REQUIRED", "message": f"Batch barcode verification required for '{b_num}'."},
                    )

                remaining_to_deduct = qty
                batch_refs_used: list[str] = []

                for ri in res_items:
                    if remaining_to_deduct <= Decimal("0"):
                        break
                    batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_id == ri.batch_id).with_for_update())
                    assert batch is not None
                    eligible, reason_code = is_batch_eligible_for_dispense(
                        batch, hospital_today=hosp_today, min_shelf_life_days=inv_cfg.min_shelf_life_days
                    )
                    if not eligible:
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "code": f"BATCH_{str(reason_code or 'INELIGIBLE').upper()}",
                                "message": f"Reserved batch {batch.batch_number} is {reason_code} and cannot be handed over.",
                            },
                        )
                    res_rem = Decimal(ri.reserved_quantity) - Decimal(ri.consumed_quantity)
                    if res_rem <= Decimal("0"):
                        continue
                    _assert_batch_verified(batch.batch_number)
                    take = min(res_rem, remaining_to_deduct)
                    bal = db.scalar(
                        select(InventoryBalance)
                        .where(
                            InventoryBalance.hospital_id == hospital_id,
                            InventoryBalance.product_id == ri.product_id,
                            InventoryBalance.batch_id == ri.batch_id,
                            InventoryBalance.location_id == ri.location_id,
                        )
                        .with_for_update()
                    )
                    if bal is None or Decimal(bal.physical_quantity) < take or Decimal(bal.reserved_quantity) < take:
                        raise HTTPException(status_code=409, detail={"code": "INSUFFICIENT_RESERVED_STOCK", "message": "Reserved stock balance mismatch."})

                    bal.physical_quantity = Decimal(bal.physical_quantity) - take
                    bal.reserved_quantity = Decimal(bal.reserved_quantity) - take
                    bal.record_version += 1
                    ri.consumed_quantity = Decimal(ri.consumed_quantity) + take
                    if ri.consumed_quantity >= Decimal(ri.reserved_quantity):
                        ri.status = "consumed"

                    db.add(
                        DispenseBatchAllocation(
                            hospital_id=hospital_id,
                            dispense_item_id=disp_item.dispense_item_id,
                            product_id=prod.product_id,
                            batch_id=batch.batch_id,
                            location_id=ri.location_id,
                            reservation_item_id=ri.reservation_item_id,
                            allocated_quantity=take,
                            unit=oi.quantity_unit,
                        )
                    )
                    db.add(
                        InventoryMovement(
                            hospital_id=hospital_id,
                            product_id=prod.product_id,
                            batch_id=batch.batch_id,
                            location_id=ri.location_id,
                            movement_type="dispensing",
                            signed_quantity=-take,
                            base_unit=prod.base_unit,
                            reference_type="pharmacy_dispense",
                            reference_id=dispense.dispense_id,
                            actor_user_id=actor_user_id,
                            reason=f"Dispensed for {order.pharmacy_reference}",
                            idempotency_key=f"{dispense.dispense_id}:{oi.pharmacy_order_item_id}:{batch.batch_id}",
                        )
                    )
                    batch_refs_used.append(batch.batch_number)
                    remaining_to_deduct -= take

                if remaining_to_deduct > Decimal("0"):
                    fefo_allocs = select_fefo_allocations(
                        db,
                        hospital_id=hospital_id,
                        product_id=prod.product_id,
                        required_quantity=remaining_to_deduct,
                        min_shelf_life_days=inv_cfg.min_shelf_life_days,
                        lock_for_update=True,
                    )
                    total_fefo = sum((Decimal(a["quantity"]) for a in fefo_allocs), Decimal("0"))
                    if total_fefo < remaining_to_deduct:
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "code": "INSUFFICIENT_ELIGIBLE_STOCK",
                                "message": f"Insufficient eligible stock for '{oi.medication_name}': needed {remaining_to_deduct}, available {total_fefo}.",
                            },
                        )
                    for a in fefo_allocs:
                        bal = a["balance"]
                        batch = a["batch"]
                        loc = a["location"]
                        _assert_batch_verified(batch.batch_number)
                        take = Decimal(a["quantity"])
                        bal.physical_quantity = Decimal(bal.physical_quantity) - take
                        bal.record_version += 1
                        db.add(
                            DispenseBatchAllocation(
                                hospital_id=hospital_id,
                                dispense_item_id=disp_item.dispense_item_id,
                                product_id=prod.product_id,
                                batch_id=batch.batch_id,
                                location_id=loc.location_id,
                                reservation_item_id=None,
                                allocated_quantity=take,
                                unit=oi.quantity_unit,
                            )
                        )
                        db.add(
                            InventoryMovement(
                                hospital_id=hospital_id,
                                product_id=prod.product_id,
                                batch_id=batch.batch_id,
                                location_id=loc.location_id,
                                movement_type="dispensing",
                                signed_quantity=-take,
                                base_unit=prod.base_unit,
                                reference_type="pharmacy_dispense",
                                reference_id=dispense.dispense_id,
                                actor_user_id=actor_user_id,
                                reason=f"Dispensed (FEFO) for {order.pharmacy_reference}",
                                idempotency_key=f"{dispense.dispense_id}:{oi.pharmacy_order_item_id}:{batch.batch_id}",
                            )
                        )
                        batch_refs_used.append(batch.batch_number)

                extra_scans = set(verified_batches.keys()) - set(batch_refs_used)
                if raw_batch_scans and extra_scans:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "code": "UNRELATED_BATCH_SCAN",
                            "message": f"Scanned batch(es) {', '.join(sorted(extra_scans))} were not part of this handover allocation.",
                        },
                    )
                if batch_refs_used and not disp_item.batch_reference:
                    disp_item.batch_reference = ", ".join(dict.fromkeys(batch_refs_used))
                evaluate_product_and_expiry_alerts(db, hospital_id=hospital_id, product_id=prod.product_id)

    all_done = all(
        it.prescribed_quantity is not None and Decimal(it.supplied_quantity or 0) >= Decimal(it.prescribed_quantity)
        for it in db_items.values()
    )
    target_status = "dispensed" if all_done else "partially_dispensed"
    if all_done:
        order.completed_at = now
    if order.fulfillment_status == target_status:
        order.record_version += 1
        db.add(
            PharmacyStatusEvent(
                hospital_id=order.hospital_id,
                pharmacy_order_id=order.pharmacy_order_id,
                from_status=order.fulfillment_status,
                to_status=target_status,
                actor_user_id=actor_user_id,
                note=f"Handover recorded ({dispense.receipt_reference})",
            )
        )
    else:
        _transition_order_status(
            db,
            order=order,
            to_status=target_status,
            actor_user_id=actor_user_id,
            note=f"Handover recorded ({dispense.receipt_reference})",
        )

    record_audit_event(
        db,
        "pharmacy.dispensed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        details={"receipt": dispense.receipt_reference, "status": target_status},
        commit=False,
    )
    from app.services.billing_pricing import emit_billing_ws_event, record_pharmacy_dispense_charges

    created_charges = record_pharmacy_dispense_charges(
        db,
        hospital_id=hospital_id,
        dispense=dispense,
        dispense_items=disp_items_created,
        actor_user_id=actor_user_id,
    )
    db.commit()
    for ch in created_charges:
        emit_billing_ws_event(
            hospital_id,
            "billing.charge_created",
            {"charge_id": str(ch.charge_id), "patient_id": str(ch.patient_id), "net_amount": str(ch.net_amount)},
            appointment_id=order.appointment_id,
        )
    _emit_pharmacy_ws_event(
        hospital_id=hospital_id,
        event_type="pharmacy.dispensed" if all_done else "pharmacy.partially_dispensed",
        order=order,
    )
    payload = get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)
    payload["dispense_id"] = str(dispense.dispense_id)
    payload["receipt_reference"] = dispense.receipt_reference
    return payload


def record_dispense_correction(
    db: Session,
    *,
    hospital_id: UUID,
    dispense_id: UUID,
    dispense_item_id: UUID,
    actor_user_id: UUID,
    correction_type: str,
    quantity_delta: str,
    reason: str,
) -> dict[str, object]:
    allowed_types = {"data_entry_error", "physical_return", "lost_medicine", "investigation"}
    if correction_type not in allowed_types:
        raise HTTPException(status_code=422, detail={"code": "INVALID_CORRECTION_TYPE", "message": f"Correction type must be one of: {', '.join(sorted(allowed_types))}."})
    if len(reason.strip()) < 5:
        raise HTTPException(status_code=422, detail={"code": "CORRECTION_REASON_REQUIRED", "message": "A detailed correction reason (min 5 chars) is required."})

    try:
        delta = Decimal(str(quantity_delta).strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": "Correction quantity delta must be a valid decimal."})

    disp = db.scalar(
        select(PharmacyDispense).where(PharmacyDispense.hospital_id == hospital_id, PharmacyDispense.dispense_id == dispense_id)
    )
    if disp is None:
        raise HTTPException(status_code=404, detail={"code": "DISPENSE_NOT_FOUND", "message": "Dispense record not found."})
    d_item = db.scalar(
        select(PharmacyDispenseItem).where(
            PharmacyDispenseItem.hospital_id == hospital_id,
            PharmacyDispenseItem.dispense_id == disp.dispense_id,
            PharmacyDispenseItem.dispense_item_id == dispense_item_id,
        )
    )
    if d_item is None:
        raise HTTPException(status_code=404, detail={"code": "DISPENSE_ITEM_NOT_FOUND", "message": "Dispense line item not found."})

    corr = PharmacyDispenseCorrection(
        hospital_id=hospital_id,
        dispense_id=disp.dispense_id,
        dispense_item_id=d_item.dispense_item_id,
        corrected_by_user_id=actor_user_id,
        correction_type=correction_type,
        quantity_delta=delta,
        reason=reason.strip(),
    )
    db.add(corr)
    record_audit_event(
        db,
        "pharmacy.dispense_corrected",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_dispense",
        target_id=disp.dispense_id,
        details={"correction_type": correction_type},
        commit=False,
    )
    db.commit()
    return {"correction_id": str(corr.correction_id), "dispense_id": str(disp.dispense_id), "correction_type": corr.correction_type}


def request_pharmacy_clarification(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    reason_category: str,
    explanation: str,
    pharmacy_order_item_id: UUID | None = None,
) -> dict[str, object]:
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})

    clar = PharmacyClarification(
        hospital_id=hospital_id,
        pharmacy_order_id=order.pharmacy_order_id,
        pharmacy_order_item_id=pharmacy_order_item_id,
        prescription_id=order.prescription_id,
        prescription_version_id=order.prescription_version_id,
        requested_by_user_id=actor_user_id,
        assigned_doctor_id=order.doctor_id,
        reason_category=reason_category.strip(),
        explanation=explanation.strip(),
        status="open",
    )
    db.add(clar)
    if order.fulfillment_status != "clarification_required":
        _transition_order_status(db, order=order, to_status="clarification_required", actor_user_id=actor_user_id, note=f"Clarification requested: {reason_category}")
    db.commit()
    return {"clarification_id": str(clar.clarification_id), "status": clar.status}


def reconcile_amendment_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    reconciliation_note: str,
) -> dict[str, object]:
    """Authorized pharmacist reconciliation of an amendment hold after partial dispensing."""
    note = reconciliation_note.strip()
    if len(note) < 5:
        raise HTTPException(status_code=422, detail={"code": "RECONCILIATION_NOTE_REQUIRED", "message": "Provide a reconciliation note (min 5 chars)."})
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})

    holds = db.scalars(
        select(PharmacyClarification)
        .where(
            PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
            PharmacyClarification.reason_category == "amendment_reconciliation",
            PharmacyClarification.status == "open",
        )
        .with_for_update()
    ).all()
    if not holds:
        raise HTTPException(status_code=409, detail={"code": "NO_RECONCILIATION_HOLD", "message": "No open amendment reconciliation hold exists on this order."})

    now = datetime.now(timezone.utc)
    for h in holds:
        h.status = "resolved"
        h.resolution_note = note
        h.resolved_by_user_id = actor_user_id
        h.resolved_at = now

    other_open = db.scalar(
        select(PharmacyClarification.clarification_id)
        .where(
            PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
            PharmacyClarification.status == "open",
        )
        .limit(1)
    )
    if other_open is None and order.fulfillment_status == "clarification_required":
        _transition_order_status(
            db,
            order=order,
            to_status="under_review",
            actor_user_id=actor_user_id,
            note=f"Pharmacist reconciled amendment hold: {note}",
        )
    record_audit_event(
        db,
        "pharmacy.amendment_reconciled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        details={"note": note},
        commit=False,
    )
    db.commit()
    _emit_pharmacy_ws_event(hospital_id=hospital_id, event_type="pharmacy.reconciled", order=order)
    return get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)


def list_doctor_clarifications(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
) -> list[dict[str, object]]:
    rows = db.scalars(
        select(PharmacyClarification)
        .where(
            PharmacyClarification.hospital_id == hospital_id,
            PharmacyClarification.assigned_doctor_id == doctor_id,
            PharmacyClarification.status == "open",
        )
        .order_by(PharmacyClarification.created_at.desc())
    ).all()
    return [
        {
            "clarification_id": str(c.clarification_id),
            "pharmacy_order_id": str(c.pharmacy_order_id),
            "prescription_id": str(c.prescription_id),
            "reason_category": c.reason_category,
            "explanation": c.explanation,
            "status": c.status,
            "created_at": _as_utc(c.created_at).isoformat(),
        }
        for c in rows
    ]


def resolve_doctor_clarification(
    db: Session,
    *,
    hospital_id: UUID,
    clarification_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    resolution_note: str,
) -> dict[str, object]:
    clar = db.scalar(
        select(PharmacyClarification)
        .where(PharmacyClarification.hospital_id == hospital_id, PharmacyClarification.clarification_id == clarification_id)
        .with_for_update()
    )
    if clar is None:
        raise HTTPException(status_code=404, detail={"code": "CLARIFICATION_NOT_FOUND", "message": "Clarification request not found."})
    if clar.assigned_doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PHARMACY_ACCESS_DENIED", "message": "You are not the prescribing doctor for this clarification."})
    if clar.reason_category == "amendment_reconciliation":
        raise HTTPException(
            status_code=409,
            detail={"code": "AMENDMENT_RECONCILIATION_REQUIRED", "message": "Amendment reconciliation holds must be completed via the pharmacy reconciliation workflow."},
        )

    clar.status = "resolved"
    clar.resolution_note = resolution_note.strip()
    clar.resolved_by_user_id = actor_user_id
    clar.resolved_at = datetime.now(timezone.utc)

    order = db.scalar(select(PharmacyOrder).where(PharmacyOrder.pharmacy_order_id == clar.pharmacy_order_id).with_for_update())
    if order is not None and order.fulfillment_status == "clarification_required":
        remaining_open = db.scalar(
            select(PharmacyClarification.clarification_id)
            .where(
                PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
                PharmacyClarification.clarification_id != clar.clarification_id,
                PharmacyClarification.status == "open",
            )
            .limit(1)
        )
        if remaining_open is None:
            _transition_order_status(db, order=order, to_status="under_review", actor_user_id=actor_user_id, note="Doctor resolved clarification")

    db.commit()
    return {"clarification_id": str(clar.clarification_id), "status": clar.status}


def reconcile_amendment_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    reconciliation_note: str,
) -> dict[str, object]:
    """Authorized pharmacist reconciliation of an amendment hold after partial dispensing."""
    note = reconciliation_note.strip()
    if len(note) < 5:
        raise HTTPException(status_code=422, detail={"code": "RECONCILIATION_NOTE_REQUIRED", "message": "Provide a reconciliation note (min 5 chars)."})
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order was not found."})

    holds = db.scalars(
        select(PharmacyClarification)
        .where(
            PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
            PharmacyClarification.reason_category == "amendment_reconciliation",
            PharmacyClarification.status == "open",
        )
        .with_for_update()
    ).all()
    if not holds:
        raise HTTPException(status_code=409, detail={"code": "NO_RECONCILIATION_HOLD", "message": "No open amendment reconciliation hold exists on this order."})

    now = datetime.now(timezone.utc)
    for h in holds:
        h.status = "resolved"
        h.resolution_note = note
        h.resolved_by_user_id = actor_user_id
        h.resolved_at = now

    other_open = db.scalar(
        select(PharmacyClarification.clarification_id)
        .where(
            PharmacyClarification.pharmacy_order_id == order.pharmacy_order_id,
            PharmacyClarification.status == "open",
        )
        .limit(1)
    )
    if other_open is None and order.fulfillment_status == "clarification_required":
        _transition_order_status(
            db,
            order=order,
            to_status="under_review",
            actor_user_id=actor_user_id,
            note=f"Pharmacist reconciled amendment hold: {note}",
        )
    record_audit_event(
        db,
        "pharmacy.amendment_reconciled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        details={"note": note},
        commit=False,
    )
    db.commit()
    _emit_pharmacy_ws_event(hospital_id=hospital_id, event_type="pharmacy.reconciled", order=order)
    return get_authorized_pharmacy_order(db, hospital_id=hospital_id, order_id=order.pharmacy_order_id, actor_user_id=actor_user_id)
