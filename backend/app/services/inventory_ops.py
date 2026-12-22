"""Phase 6 inventory operations: suppliers, procurement, goods receipt, recalls, counts, adjustments, transfers, returns, and forecasting."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import secrets
import statistics
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    DispenseBatchAllocation,
    GoodsReceipt,
    GoodsReceiptItem,
    InventoryAdjustment,
    InventoryAlert,
    InventoryBalance,
    InventoryBatch,
    InventoryLocation,
    InventoryMovement,
    InventoryProduct,
    InventoryRecall,
    InventoryReservation,
    InventoryReservationItem,
    InventoryStockCount,
    InventoryStockCountItem,
    InventoryTransfer,
    InventorySupplier,
    PharmacyDispense,
    PharmacyDispenseItem,
    PharmacyOrder,
    PurchaseOrder,
    PurchaseOrderItem,
)
from app.services.audit import record_audit_event
from app.services.inventory import (
    _emit_inventory_ws_event,
    _hospital_today,
    evaluate_product_and_expiry_alerts,
    parse_positive_decimal,
)


def _gen_inv_ref(db: Session, model: type, field: str, hospital_id: UUID, prefix: str) -> str:
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    for _ in range(12):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        ref = f"{prefix}-{code}"
        exists = db.scalar(select(model).where(getattr(model, "hospital_id") == hospital_id, getattr(model, field) == ref))
        if exists is None:
            return ref
    raise HTTPException(status_code=500, detail={"code": "REF_ALLOCATION_ERROR", "message": "Unable to allocate unique reference."})


def create_supplier(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    supplier_code: str,
    name: str,
    contact_person: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    registration_number: str | None = None,
    lead_time_days: int = 3,
    verification_status: str = "verified",
) -> dict[str, object]:
    code = supplier_code.strip().upper()
    if db.scalar(select(InventorySupplier).where(InventorySupplier.hospital_id == hospital_id, InventorySupplier.supplier_code == code)) is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_SUPPLIER_CODE", "message": f"Supplier code '{code}' already exists."})
    sup = InventorySupplier(
        hospital_id=hospital_id,
        supplier_code=code,
        name=name.strip(),
        contact_person=contact_person.strip() if contact_person else None,
        email=email.strip() if email else None,
        phone=phone.strip() if phone else None,
        address=address.strip() if address else None,
        registration_number=registration_number.strip() if registration_number else None,
        lead_time_days=max(0, int(lead_time_days)),
        verification_status=verification_status,
        is_active=True,
    )
    db.add(sup)
    record_audit_event(
        db,
        "inventory.supplier.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_supplier",
        target_id=sup.supplier_id,
        details={"code": code},
        commit=False,
    )
    db.commit()
    return _serialize_supplier(sup)


def _serialize_supplier(s: InventorySupplier) -> dict[str, object]:
    return {
        "supplier_id": str(s.supplier_id),
        "supplier_code": s.supplier_code,
        "name": s.name,
        "contact_person": s.contact_person,
        "email": s.email,
        "phone": s.phone,
        "lead_time_days": s.lead_time_days,
        "verification_status": s.verification_status,
        "is_active": s.is_active,
    }


def list_suppliers(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(select(InventorySupplier).where(InventorySupplier.hospital_id == hospital_id).order_by(InventorySupplier.name.asc())).all()
    return [_serialize_supplier(s) for s in rows]


def create_purchase_order(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    supplier_id: UUID,
    items: list[dict[str, object]],
    expected_delivery_date: date | None = None,
    notes: str | None = None,
    submit_immediately: bool = True,
) -> dict[str, object]:
    sup = db.scalar(select(InventorySupplier).where(InventorySupplier.hospital_id == hospital_id, InventorySupplier.supplier_id == supplier_id))
    if sup is None or not sup.is_active or sup.verification_status != "verified":
        raise HTTPException(status_code=422, detail={"code": "SUPPLIER_NOT_ELIGIBLE", "message": "Supplier must be active and verified."})
    if not items:
        raise HTTPException(status_code=422, detail={"code": "PO_ITEMS_REQUIRED", "message": "At least one product is required."})

    po = PurchaseOrder(
        hospital_id=hospital_id,
        supplier_id=supplier_id,
        po_reference=_gen_inv_ref(db, PurchaseOrder, "po_reference", hospital_id, "SV-PO"),
        status="awaiting_approval" if submit_immediately else "draft",
        expected_delivery_date=expected_delivery_date,
        notes=notes,
        created_by_user_id=actor_user_id,
    )
    db.add(po)
    db.flush()

    for it in items:
        prod_id = UUID(str(it["product_id"]))
        prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == prod_id))
        if prod is None:
            raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Inventory product not found."})
        qty = parse_positive_decimal(it["ordered_quantity"], field="ordered_quantity")
        conv = parse_positive_decimal(it.get("pack_conversion_factor", "1"), field="pack_conversion_factor")
        unit_cost = parse_positive_decimal(it["unit_cost"], field="unit_cost", allow_zero=True) if it.get("unit_cost") is not None else None
        db.add(
            PurchaseOrderItem(
                hospital_id=hospital_id,
                po_id=po.po_id,
                product_id=prod.product_id,
                ordered_quantity=qty,
                received_quantity=Decimal("0"),
                purchase_unit=str(it.get("purchase_unit") or prod.base_unit),
                pack_conversion_factor=conv,
                unit_cost=unit_cost,
            )
        )

    record_audit_event(
        db,
        "inventory.po.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="purchase_order",
        target_id=po.po_id,
        details={"po_reference": po.po_reference, "status": po.status},
        commit=False,
    )
    db.commit()
    return _serialize_po(db, po)


def approve_purchase_order(
    db: Session,
    *,
    hospital_id: UUID,
    po_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.hospital_id == hospital_id, PurchaseOrder.po_id == po_id).with_for_update())
    if po is None:
        raise HTTPException(status_code=404, detail={"code": "PO_NOT_FOUND", "message": "Purchase order not found."})
    if po.status not in {"draft", "submitted", "awaiting_approval"}:
        raise HTTPException(status_code=409, detail={"code": "PO_INVALID_STATE", "message": f"Cannot approve PO in status '{po.status}'."})
    po.status = "approved"
    po.approved_by_user_id = actor_user_id
    po.approved_at = datetime.now(timezone.utc)
    po.record_version += 1
    record_audit_event(
        db,
        "inventory.po.approved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="purchase_order",
        target_id=po.po_id,
        details={"po_reference": po.po_reference},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.purchase_order_updated", {"po_id": str(po.po_id), "status": po.status})
    return _serialize_po(db, po)


def _serialize_po(db: Session, po: PurchaseOrder) -> dict[str, object]:
    items = db.scalars(select(PurchaseOrderItem).where(PurchaseOrderItem.po_id == po.po_id)).all()
    sup = db.scalar(select(InventorySupplier).where(InventorySupplier.supplier_id == po.supplier_id))
    return {
        "po_id": str(po.po_id),
        "po_reference": po.po_reference,
        "supplier_id": str(po.supplier_id),
        "supplier_name": sup.name if sup else "Supplier",
        "status": po.status,
        "expected_delivery_date": po.expected_delivery_date.isoformat() if po.expected_delivery_date else None,
        "currency": po.currency,
        "record_version": po.record_version,
        "approved_at": po.approved_at.isoformat() if po.approved_at else None,
        "created_at": po.created_at.isoformat(),
        "items": [
            {
                "po_item_id": str(it.po_item_id),
                "product_id": str(it.product_id),
                "ordered_quantity": str(it.ordered_quantity),
                "received_quantity": str(it.received_quantity),
                "outstanding_quantity": str(max(Decimal("0"), Decimal(it.ordered_quantity) - Decimal(it.received_quantity))),
                "purchase_unit": it.purchase_unit,
                "pack_conversion_factor": str(it.pack_conversion_factor),
                "unit_cost": str(it.unit_cost) if it.unit_cost is not None else None,
            }
            for it in items
        ],
    }


def list_purchase_orders(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(select(PurchaseOrder).where(PurchaseOrder.hospital_id == hospital_id).order_by(PurchaseOrder.created_at.desc())).all()
    return [_serialize_po(db, p) for p in rows]


def receive_purchase_order_goods(
    db: Session,
    *,
    hospital_id: UUID,
    po_id: UUID,
    actor_user_id: UUID,
    idempotency_key: str,
    items: list[dict[str, object]],
    notes: str | None = None,
) -> dict[str, object]:
    """Atomically receive goods against an approved PO, creating batches, balances, and immutable movements."""
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key is required for goods receipt."})

    def _norm_dec(val: object) -> str:
        try:
            return str(Decimal(str(val)).normalize())
        except Exception:
            return str(val)

    canonical_gr = json.dumps(
        {
            "po_id": str(po_id),
            "items": sorted(
                [
                    {
                        "po_item_id": str(i["po_item_id"]),
                        "location_id": str(i["location_id"]),
                        "batch_number": str(i.get("batch_number") or "").strip(),
                        "batch_barcode": str(i.get("batch_barcode") or "").strip(),
                        "manufacturing_date": str(i.get("manufacturing_date") or ""),
                        "expiry_date": str(i.get("expiry_date") or ""),
                        "delivered_quantity": _norm_dec(i["delivered_quantity"]),
                        "accepted_quantity": _norm_dec(i["accepted_quantity"]),
                        "rejected_quantity": _norm_dec(i.get("rejected_quantity", "0")),
                        "quarantined_quantity": _norm_dec(i.get("quarantined_quantity", "0")),
                    }
                    for i in items
                ],
                key=lambda x: (x["po_item_id"], x["batch_number"], x["location_id"]),
            ),
        },
        sort_keys=True,
    )
    req_hash = hashlib.sha256(canonical_gr.encode("utf-8")).hexdigest()

    existing_gr = db.scalar(
        select(GoodsReceipt).where(GoodsReceipt.hospital_id == hospital_id, GoodsReceipt.idempotency_key == idempotency_key.strip())
    )
    if existing_gr is not None:
        if existing_gr.request_hash and existing_gr.request_hash != req_hash:
            raise HTTPException(
                status_code=409,
                detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key was reused with different goods receipt quantities or batches."},
            )
        return _serialize_goods_receipt(db, existing_gr)

    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.hospital_id == hospital_id, PurchaseOrder.po_id == po_id).with_for_update())
    if po is None:
        raise HTTPException(status_code=404, detail={"code": "PO_NOT_FOUND", "message": "Purchase order not found."})
    if po.status not in {"approved", "partially_received"}:
        raise HTTPException(status_code=409, detail={"code": "PO_NOT_RECEIVABLE", "message": f"Purchase order is '{po.status}'."})

    po_items = {
        it.po_item_id: it
        for it in db.scalars(select(PurchaseOrderItem).where(PurchaseOrderItem.po_id == po.po_id).with_for_update()).all()
    }
    today = _hospital_today(db, hospital_id)
    gr = GoodsReceipt(
        hospital_id=hospital_id,
        po_id=po.po_id,
        supplier_id=po.supplier_id,
        receipt_reference=_gen_inv_ref(db, GoodsReceipt, "receipt_reference", hospital_id, "SV-GR"),
        idempotency_key=idempotency_key.strip(),
        request_hash=req_hash,
        received_by_user_id=actor_user_id,
        notes=notes,
    )
    db.add(gr)
    db.flush()

    for req in items:
        po_item_id = UUID(str(req["po_item_id"]))
        poi = po_items.get(po_item_id)
        if poi is None:
            raise HTTPException(status_code=404, detail={"code": "PO_ITEM_NOT_FOUND", "message": "Purchase order item not found."})
        prod = db.scalar(select(InventoryProduct).where(InventoryProduct.product_id == poi.product_id))
        assert prod is not None
        loc_id = UUID(str(req["location_id"]))
        loc = db.scalar(select(InventoryLocation).where(InventoryLocation.hospital_id == hospital_id, InventoryLocation.location_id == loc_id))
        if loc is None or not loc.is_active:
            raise HTTPException(status_code=404, detail={"code": "LOCATION_NOT_FOUND", "message": "Receiving location not found or inactive."})

        delivered = parse_positive_decimal(req["delivered_quantity"], field="delivered_quantity")
        accepted = parse_positive_decimal(req["accepted_quantity"], field="accepted_quantity", allow_zero=True)
        rejected = parse_positive_decimal(req.get("rejected_quantity", "0"), field="rejected_quantity", allow_zero=True)
        quarantined = parse_positive_decimal(req.get("quarantined_quantity", "0"), field="quarantined_quantity", allow_zero=True)
        if accepted + rejected + quarantined != delivered:
            raise HTTPException(
                status_code=422,
                detail={"code": "RECEIPT_QUANTITY_MISMATCH", "message": "Accepted + rejected + quarantined must equal delivered quantity."},
            )

        outstanding = Decimal(poi.ordered_quantity) - Decimal(poi.received_quantity)
        if accepted > outstanding:
            raise HTTPException(
                status_code=422,
                detail={"code": "EXCESS_GOODS_RECEIPT", "message": f"Accepted quantity {accepted} exceeds outstanding PO quantity {outstanding}."},
            )

        batch_num = str(req.get("batch_number") or "").strip()
        if prod.requires_batch_tracking and not batch_num:
            raise HTTPException(status_code=422, detail={"code": "BATCH_NUMBER_REQUIRED", "message": "Batch number is required for this product."})

        exp_raw = req.get("expiry_date")
        exp_date = date.fromisoformat(str(exp_raw)) if exp_raw else None
        mfg_raw = req.get("manufacturing_date")
        mfg_date = date.fromisoformat(str(mfg_raw)) if mfg_raw else None
        if prod.requires_expiry_tracking and exp_date is None:
            raise HTTPException(status_code=422, detail={"code": "EXPIRY_DATE_REQUIRED", "message": "Expiry date is required for this product."})
        if exp_date is not None and exp_date <= today and accepted > Decimal("0"):
            raise HTTPException(status_code=422, detail={"code": "EXPIRED_BATCH_REJECTED", "message": "Cannot accept already-expired stock into dispensable inventory."})
        if mfg_date is not None and exp_date is not None and mfg_date >= exp_date:
            raise HTTPException(status_code=422, detail={"code": "CONTRADICTORY_DATES", "message": "Manufacturing date must precede expiry date."})

        batch = db.scalar(
            select(InventoryBatch).where(
                InventoryBatch.hospital_id == hospital_id,
                InventoryBatch.product_id == prod.product_id,
                InventoryBatch.batch_number == batch_num,
            )
        )
        if batch is None:
            batch = InventoryBatch(
                hospital_id=hospital_id,
                product_id=prod.product_id,
                supplier_id=po.supplier_id,
                batch_number=batch_num,
                barcode=str(req.get("batch_barcode") or "").strip() or None,
                manufacturer=prod.manufacturer,
                manufacturing_date=mfg_date,
                expiry_date=exp_date,
                status="available" if accepted > Decimal("0") else "quarantined",
                goods_receipt_id=gr.receipt_id,
            )
            db.add(batch)
            db.flush()
        else:
            if exp_date is not None and batch.expiry_date is not None and batch.expiry_date != exp_date:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "CONTRADICTORY_BATCH_METADATA",
                        "message": f"Existing batch '{batch_num}' has expiry {batch.expiry_date.isoformat()}, conflicting with {exp_date.isoformat()}.",
                    },
                )
            if mfg_date is not None and batch.manufacturing_date is not None and batch.manufacturing_date != mfg_date:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "CONTRADICTORY_BATCH_METADATA",
                        "message": f"Existing batch '{batch_num}' has manufacturing date {batch.manufacturing_date.isoformat()}, conflicting with {mfg_date.isoformat()}.",
                    },
                )

        base_accepted = accepted * Decimal(poi.pack_conversion_factor)
        base_quarantined = quarantined * Decimal(poi.pack_conversion_factor)

        bal = db.scalar(
            select(InventoryBalance)
            .where(
                InventoryBalance.hospital_id == hospital_id,
                InventoryBalance.product_id == prod.product_id,
                InventoryBalance.batch_id == batch.batch_id,
                InventoryBalance.location_id == loc.location_id,
            )
            .with_for_update()
        )
        if bal is None:
            bal = InventoryBalance(
                hospital_id=hospital_id,
                product_id=prod.product_id,
                batch_id=batch.batch_id,
                location_id=loc.location_id,
                physical_quantity=Decimal("0"),
                reserved_quantity=Decimal("0"),
                quarantined_quantity=Decimal("0"),
            )
            db.add(bal)
            db.flush()

        if base_accepted > Decimal("0"):
            bal.physical_quantity = Decimal(bal.physical_quantity) + base_accepted
            bal.record_version += 1
            db.add(
                InventoryMovement(
                    hospital_id=hospital_id,
                    product_id=prod.product_id,
                    batch_id=batch.batch_id,
                    location_id=loc.location_id,
                    movement_type="goods_receipt",
                    signed_quantity=base_accepted,
                    base_unit=prod.base_unit,
                    reference_type="goods_receipt",
                    reference_id=gr.receipt_id,
                    actor_user_id=actor_user_id,
                    reason=f"Accepted against PO {po.po_reference}",
                    idempotency_key=f"{gr.idempotency_key}:{poi.po_item_id}",
                )
            )
        if base_quarantined > Decimal("0"):
            bal.quarantined_quantity = Decimal(bal.quarantined_quantity) + base_quarantined
            bal.record_version += 1

        poi.received_quantity = Decimal(poi.received_quantity) + accepted
        db.add(
            GoodsReceiptItem(
                hospital_id=hospital_id,
                receipt_id=gr.receipt_id,
                po_item_id=poi.po_item_id,
                product_id=prod.product_id,
                batch_id=batch.batch_id,
                location_id=loc.location_id,
                batch_number=batch.batch_number,
                manufacturing_date=mfg_date,
                expiry_date=exp_date,
                delivered_quantity=delivered,
                accepted_quantity=accepted,
                rejected_quantity=rejected,
                quarantined_quantity=quarantined,
                unit=poi.purchase_unit,
            )
        )
        evaluate_product_and_expiry_alerts(db, hospital_id=hospital_id, product_id=prod.product_id)

    all_rec = all(Decimal(it.received_quantity) >= Decimal(it.ordered_quantity) for it in po_items.values())
    po.status = "fully_received" if all_rec else "partially_received"
    po.record_version += 1
    record_audit_event(
        db,
        "inventory.goods_receipt.recorded",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="goods_receipt",
        target_id=gr.receipt_id,
        details={"po_reference": po.po_reference, "receipt_reference": gr.receipt_reference},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.batch_received", {"receipt_reference": gr.receipt_reference, "po_id": str(po.po_id)})
    return _serialize_goods_receipt(db, gr)


def _serialize_goods_receipt(db: Session, gr: GoodsReceipt) -> dict[str, object]:
    items = db.scalars(select(GoodsReceiptItem).where(GoodsReceiptItem.receipt_id == gr.receipt_id)).all()
    return {
        "receipt_id": str(gr.receipt_id),
        "receipt_reference": gr.receipt_reference,
        "po_id": str(gr.po_id),
        "supplier_id": str(gr.supplier_id),
        "received_at": gr.received_at.isoformat(),
        "items": [
            {
                "receipt_item_id": str(it.receipt_item_id),
                "product_id": str(it.product_id),
                "batch_id": str(it.batch_id) if it.batch_id else None,
                "location_id": str(it.location_id),
                "batch_number": it.batch_number,
                "expiry_date": it.expiry_date.isoformat() if it.expiry_date else None,
                "delivered_quantity": str(it.delivered_quantity),
                "accepted_quantity": str(it.accepted_quantity),
                "rejected_quantity": str(it.rejected_quantity),
                "quarantined_quantity": str(it.quarantined_quantity),
                "unit": it.unit,
            }
            for it in items
        ],
    }


def issue_batch_recall(
    db: Session,
    *,
    hospital_id: UUID,
    batch_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> dict[str, object]:
    if len(reason.strip()) < 5:
        raise HTTPException(status_code=422, detail={"code": "RECALL_REASON_REQUIRED", "message": "Recall reason (min 5 chars) is required."})
    batch = db.scalar(
        select(InventoryBatch)
        .where(InventoryBatch.hospital_id == hospital_id, InventoryBatch.batch_id == batch_id)
        .with_for_update()
    )
    if batch is None:
        raise HTTPException(status_code=404, detail={"code": "BATCH_NOT_FOUND", "message": "Batch not found."})

    now = datetime.now(timezone.utc)
    batch.status = "recalled"
    batch.recall_reason = reason.strip()
    batch.recalled_at = now
    batch.recalled_by_user_id = actor_user_id
    batch.record_version += 1

    recall = InventoryRecall(
        hospital_id=hospital_id,
        batch_id=batch.batch_id,
        reason=reason.strip(),
        status="active",
        issued_by_user_id=actor_user_id,
        issued_at=now,
    )
    db.add(recall)
    db.add(
        InventoryAlert(
            hospital_id=hospital_id,
            product_id=batch.product_id,
            batch_id=batch.batch_id,
            alert_type="recall",
            status="open",
            message=f"Batch {batch.batch_number} recalled: {reason.strip()}",
        )
    )

    affected_res = db.scalars(
        select(InventoryReservationItem).where(
            InventoryReservationItem.hospital_id == hospital_id,
            InventoryReservationItem.batch_id == batch.batch_id,
            InventoryReservationItem.status == "active",
        )
    ).all()
    affected_disp = db.scalars(
        select(DispenseBatchAllocation).where(
            DispenseBatchAllocation.hospital_id == hospital_id,
            DispenseBatchAllocation.batch_id == batch.batch_id,
        )
    ).all()

    record_audit_event(
        db,
        "inventory.batch.recalled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_batch",
        target_id=batch.batch_id,
        details={"batch_number": batch.batch_number, "affected_reservations": len(affected_res), "historical_dispenses": len(affected_disp)},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.batch_recalled", {"batch_id": str(batch.batch_id), "batch_number": batch.batch_number})
    return {
        "recall_id": str(recall.recall_id),
        "batch_id": str(batch.batch_id),
        "batch_number": batch.batch_number,
        "status": recall.status,
        "affected_reservation_count": len(affected_res),
        "historical_dispense_count": len(affected_disp),
    }


def create_stock_count(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    scope_type: str = "full",
    location_id: UUID | None = None,
    product_id: UUID | None = None,
) -> dict[str, object]:
    stmt = select(InventoryBalance).where(InventoryBalance.hospital_id == hospital_id)
    if location_id is not None:
        stmt = stmt.where(InventoryBalance.location_id == location_id)
    if product_id is not None:
        stmt = stmt.where(InventoryBalance.product_id == product_id)
    balances = db.scalars(stmt).all()

    cnt = InventoryStockCount(
        hospital_id=hospital_id,
        count_reference=_gen_inv_ref(db, InventoryStockCount, "count_reference", hospital_id, "SV-CNT"),
        scope_type=scope_type,
        location_id=location_id,
        status="open",
        created_by_user_id=actor_user_id,
    )
    db.add(cnt)
    db.flush()
    for b in balances:
        db.add(
            InventoryStockCountItem(
                hospital_id=hospital_id,
                count_id=cnt.count_id,
                balance_id=b.balance_id,
                product_id=b.product_id,
                batch_id=b.batch_id,
                location_id=b.location_id,
                expected_quantity=Decimal(b.physical_quantity),
                baseline_balance_version=b.record_version,
            )
        )
    db.commit()
    return _serialize_stock_count(db, cnt)


def submit_and_close_stock_count(
    db: Session,
    *,
    hospital_id: UUID,
    count_id: UUID,
    actor_user_id: UUID,
    counted_items: list[dict[str, object]],
    auto_adjust_discrepancies: bool = False,
    reason: str = "Physical cycle count reconciliation",
) -> dict[str, object]:
    cnt = db.scalar(
        select(InventoryStockCount)
        .where(InventoryStockCount.hospital_id == hospital_id, InventoryStockCount.count_id == count_id)
        .with_for_update()
    )
    if cnt is None:
        raise HTTPException(status_code=404, detail={"code": "STOCK_COUNT_NOT_FOUND", "message": "Stock count not found."})
    if cnt.status == "closed":
        raise HTTPException(status_code=409, detail={"code": "STOCK_COUNT_CLOSED", "message": "Finalized stock counts are immutable."})

    items_by_id = {
        it.count_item_id: it
        for it in db.scalars(select(InventoryStockCountItem).where(InventoryStockCountItem.count_id == cnt.count_id)).all()
    }
    for req in counted_items:
        ci_id = UUID(str(req["count_item_id"]))
        ci = items_by_id.get(ci_id)
        if ci is None:
            raise HTTPException(status_code=404, detail={"code": "COUNT_ITEM_NOT_FOUND", "message": "Count item not found."})
        qty = parse_positive_decimal(req["counted_quantity"], field="counted_quantity", allow_zero=True)
        bal = db.scalar(select(InventoryBalance).where(InventoryBalance.balance_id == ci.balance_id).with_for_update())
        assert bal is not None
        # Account for concurrent dispensing/movements since baseline capture without overwriting them!
        intervening_delta = Decimal("0")
        if bal.record_version != ci.baseline_balance_version:
            intervening_delta = Decimal(bal.physical_quantity) - Decimal(ci.expected_quantity)
        adjusted_expected = Decimal(ci.expected_quantity) + intervening_delta
        ci.counted_quantity = qty
        ci.discrepancy_quantity = qty - adjusted_expected

        if auto_adjust_discrepancies and ci.discrepancy_quantity != Decimal("0"):
            prod = db.scalar(select(InventoryProduct).where(InventoryProduct.product_id == ci.product_id))
            assert prod is not None
            new_phys = Decimal(bal.physical_quantity) + ci.discrepancy_quantity
            if new_phys < Decimal(bal.reserved_quantity):
                raise HTTPException(
                    status_code=409,
                    detail={"code": "ADJUSTMENT_BELOW_RESERVED", "message": "Cannot adjust physical stock below active reserved quantity."},
                )
            mov = InventoryMovement(
                hospital_id=hospital_id,
                product_id=ci.product_id,
                batch_id=ci.batch_id,
                location_id=ci.location_id,
                movement_type="adjustment_increase" if ci.discrepancy_quantity > 0 else "adjustment_decrease",
                signed_quantity=ci.discrepancy_quantity,
                base_unit=prod.base_unit,
                reference_type="stock_count",
                reference_id=cnt.count_id,
                actor_user_id=actor_user_id,
                reason=reason,
            )
            db.add(mov)
            db.flush()
            bal.physical_quantity = new_phys
            bal.record_version += 1
            adj = InventoryAdjustment(
                hospital_id=hospital_id,
                product_id=ci.product_id,
                batch_id=ci.batch_id,
                location_id=ci.location_id,
                category="count_discrepancy",
                signed_quantity=ci.discrepancy_quantity,
                unit=prod.base_unit,
                reason=reason,
                status="approved",
                requested_by_user_id=actor_user_id,
                approved_by_user_id=actor_user_id,
                approved_at=datetime.now(timezone.utc),
                movement_id=mov.movement_id,
            )
            db.add(adj)
            db.flush()
            ci.adjustment_id = adj.adjustment_id

    cnt.status = "closed"
    cnt.closed_by_user_id = actor_user_id
    cnt.closed_at = datetime.now(timezone.utc)
    db.commit()
    return _serialize_stock_count(db, cnt)


def _serialize_stock_count(db: Session, cnt: InventoryStockCount) -> dict[str, object]:
    items = db.scalars(select(InventoryStockCountItem).where(InventoryStockCountItem.count_id == cnt.count_id)).all()
    return {
        "count_id": str(cnt.count_id),
        "count_reference": cnt.count_reference,
        "scope_type": cnt.scope_type,
        "status": cnt.status,
        "closed_at": cnt.closed_at.isoformat() if cnt.closed_at else None,
        "items": [
            {
                "count_item_id": str(i.count_item_id),
                "product_id": str(i.product_id),
                "batch_id": str(i.batch_id),
                "location_id": str(i.location_id),
                "expected_quantity": str(i.expected_quantity),
                "counted_quantity": str(i.counted_quantity) if i.counted_quantity is not None else None,
                "discrepancy_quantity": str(i.discrepancy_quantity) if i.discrepancy_quantity is not None else None,
            }
            for i in items
        ],
    }


def create_stock_adjustment(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    product_id: UUID,
    batch_id: UUID,
    location_id: UUID,
    category: str,
    signed_quantity: str,
    reason: str,
) -> dict[str, object]:
    if len(reason.strip()) < 5:
        raise HTTPException(status_code=422, detail={"code": "REASON_REQUIRED", "message": "Adjustment reason (min 5 chars) is required."})
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Product not found."})
    qty = Decimal(str(signed_quantity).strip())
    if qty == Decimal("0"):
        raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": "Adjustment quantity cannot be zero."})
    adj = InventoryAdjustment(
        hospital_id=hospital_id,
        product_id=product_id,
        batch_id=batch_id,
        location_id=location_id,
        category=category,
        signed_quantity=qty,
        unit=prod.base_unit,
        reason=reason.strip(),
        status="pending_approval",
        requested_by_user_id=actor_user_id,
    )
    db.add(adj)
    db.commit()
    return {
        "adjustment_id": str(adj.adjustment_id),
        "status": adj.status,
        "signed_quantity": str(adj.signed_quantity),
        "category": adj.category,
    }


def approve_stock_adjustment(
    db: Session,
    *,
    hospital_id: UUID,
    adjustment_id: UUID,
    actor_user_id: UUID,
) -> dict[str, object]:
    adj = db.scalar(
        select(InventoryAdjustment)
        .where(InventoryAdjustment.hospital_id == hospital_id, InventoryAdjustment.adjustment_id == adjustment_id)
        .with_for_update()
    )
    if adj is None:
        raise HTTPException(status_code=404, detail={"code": "ADJUSTMENT_NOT_FOUND", "message": "Adjustment not found."})
    if adj.status != "pending_approval":
        raise HTTPException(status_code=409, detail={"code": "ALREADY_PROCESSED", "message": f"Adjustment is already '{adj.status}'."})

    bal = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.product_id == adj.product_id,
            InventoryBalance.batch_id == adj.batch_id,
            InventoryBalance.location_id == adj.location_id,
        )
        .with_for_update()
    )
    if bal is None:
        bal = InventoryBalance(
            hospital_id=hospital_id,
            product_id=adj.product_id,
            batch_id=adj.batch_id,
            location_id=adj.location_id,
            physical_quantity=Decimal("0"),
            reserved_quantity=Decimal("0"),
        )
        db.add(bal)
        db.flush()

    new_phys = Decimal(bal.physical_quantity) + Decimal(adj.signed_quantity)
    if new_phys < Decimal("0") or new_phys < Decimal(bal.reserved_quantity):
        raise HTTPException(
            status_code=409,
            detail={"code": "ADJUSTMENT_BELOW_RESERVED", "message": "Adjustment would result in negative stock or break active reservations."},
        )

    mov = InventoryMovement(
        hospital_id=hospital_id,
        product_id=adj.product_id,
        batch_id=adj.batch_id,
        location_id=adj.location_id,
        movement_type="adjustment_increase" if adj.signed_quantity > 0 else "adjustment_decrease",
        signed_quantity=adj.signed_quantity,
        base_unit=adj.unit,
        reference_type="adjustment",
        reference_id=adj.adjustment_id,
        actor_user_id=actor_user_id,
        reason=adj.reason,
    )
    db.add(mov)
    db.flush()
    bal.physical_quantity = new_phys
    bal.record_version += 1
    adj.status = "approved"
    adj.approved_by_user_id = actor_user_id
    adj.approved_at = datetime.now(timezone.utc)
    adj.movement_id = mov.movement_id
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.adjustment_approved", {"adjustment_id": str(adj.adjustment_id)})
    return {"adjustment_id": str(adj.adjustment_id), "status": adj.status, "movement_id": str(mov.movement_id)}


def transfer_stock_between_locations(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    source_location_id: UUID,
    destination_location_id: UUID,
    product_id: UUID,
    batch_id: UUID,
    quantity: str,
    notes: str | None = None,
) -> dict[str, object]:
    if source_location_id == destination_location_id:
        raise HTTPException(status_code=422, detail={"code": "SAME_LOCATION", "message": "Source and destination locations must differ."})
    qty = parse_positive_decimal(quantity, field="quantity")
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Product not found."})

    src_bal = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.product_id == product_id,
            InventoryBalance.batch_id == batch_id,
            InventoryBalance.location_id == source_location_id,
        )
        .with_for_update()
    )
    if src_bal is None or (Decimal(src_bal.physical_quantity) - Decimal(src_bal.reserved_quantity)) < qty:
        raise HTTPException(status_code=409, detail={"code": "INSUFFICIENT_AVAILABLE_STOCK", "message": "Insufficient unreserved stock at source location."})

    dst_bal = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.product_id == product_id,
            InventoryBalance.batch_id == batch_id,
            InventoryBalance.location_id == destination_location_id,
        )
        .with_for_update()
    )
    if dst_bal is None:
        dst_bal = InventoryBalance(
            hospital_id=hospital_id,
            product_id=product_id,
            batch_id=batch_id,
            location_id=destination_location_id,
            physical_quantity=Decimal("0"),
            reserved_quantity=Decimal("0"),
        )
        db.add(dst_bal)
        db.flush()

    now = datetime.now(timezone.utc)
    tr = InventoryTransfer(
        hospital_id=hospital_id,
        transfer_reference=_gen_inv_ref(db, InventoryTransfer, "transfer_reference", hospital_id, "SV-TRF"),
        source_location_id=source_location_id,
        destination_location_id=destination_location_id,
        product_id=product_id,
        batch_id=batch_id,
        quantity=qty,
        unit=prod.base_unit,
        status="received",
        initiated_by_user_id=actor_user_id,
        received_by_user_id=actor_user_id,
        dispatched_at=now,
        received_at=now,
        notes=notes,
    )
    db.add(tr)
    db.flush()

    src_bal.physical_quantity = Decimal(src_bal.physical_quantity) - qty
    src_bal.record_version += 1
    dst_bal.physical_quantity = Decimal(dst_bal.physical_quantity) + qty
    dst_bal.record_version += 1

    m_out = InventoryMovement(
        hospital_id=hospital_id,
        product_id=product_id,
        batch_id=batch_id,
        location_id=source_location_id,
        movement_type="transfer_out",
        signed_quantity=-qty,
        base_unit=prod.base_unit,
        reference_type="transfer",
        reference_id=tr.transfer_id,
        actor_user_id=actor_user_id,
        reason=notes or f"Transfer {tr.transfer_reference}",
    )
    db.add(m_out)
    db.flush()
    db.add(
        InventoryMovement(
            hospital_id=hospital_id,
            product_id=product_id,
            batch_id=batch_id,
            location_id=destination_location_id,
            movement_type="transfer_in",
            signed_quantity=qty,
            base_unit=prod.base_unit,
            reference_type="transfer",
            reference_id=tr.transfer_id,
            actor_user_id=actor_user_id,
            reason=notes or f"Transfer {tr.transfer_reference}",
            related_movement_id=m_out.movement_id,
        )
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.transfer_received", {"transfer_reference": tr.transfer_reference})
    return {"transfer_id": str(tr.transfer_id), "transfer_reference": tr.transfer_reference, "status": tr.status, "quantity": str(qty)}


def compute_consumption_forecast(
    db: Session,
    *,
    hospital_id: UUID,
    product_id: UUID,
) -> dict[str, object]:
    """Deterministic consumption analysis from actual dispensing movements."""
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Product not found."})

    now = datetime.now(timezone.utc)
    cutoff_90 = now - timedelta(days=90)
    movs = db.scalars(
        select(InventoryMovement).where(
            InventoryMovement.hospital_id == hospital_id,
            InventoryMovement.product_id == product_id,
            InventoryMovement.movement_type == "dispensing",
            InventoryMovement.created_at >= cutoff_90,
        )
    ).all()

    daily_buckets: dict[date, Decimal] = {}
    last_7 = Decimal("0")
    last_30 = Decimal("0")
    last_90 = Decimal("0")
    for m in movs:
        qty = abs(Decimal(m.signed_quantity))
        d = m.created_at.date()
        daily_buckets[d] = daily_buckets.get(d, Decimal("0")) + qty
        last_90 += qty
        if m.created_at >= now - timedelta(days=30):
            last_30 += qty
        if m.created_at >= now - timedelta(days=7):
            last_7 += qty

    avg_daily_30 = (last_30 / Decimal("30")) if last_30 > 0 else Decimal("0")
    vals = [float(v) for v in daily_buckets.values()]
    median_daily = Decimal(str(round(statistics.median(vals), 4))) if vals else Decimal("0")
    confidence = "high" if len(daily_buckets) >= 14 else ("medium" if len(daily_buckets) >= 3 else "low")

    from app.services.inventory import get_product_stock_summary

    summary = get_product_stock_summary(db, hospital_id=hospital_id, product_id=product_id)
    avail = Decimal(str(summary["available_quantity"]))
    days_remaining = int(avail / avg_daily_30) if avg_daily_30 > Decimal("0") else None

    return {
        "product_id": str(product_id),
        "base_unit": prod.base_unit,
        "last_7_days": str(last_7),
        "last_30_days": str(last_30),
        "last_90_days": str(last_90),
        "avg_daily_30d": str(round(avg_daily_30, 4)),
        "median_daily": str(median_daily),
        "available_quantity": str(avail),
        "estimated_days_remaining": days_remaining,
        "confidence": confidence,
    }


def reject_stock_adjustment(
    db: Session,
    *,
    hospital_id: UUID,
    adjustment_id: UUID,
    actor_user_id: UUID,
    reason: str,
) -> dict[str, object]:
    adj = db.scalar(
        select(InventoryAdjustment)
        .where(InventoryAdjustment.hospital_id == hospital_id, InventoryAdjustment.adjustment_id == adjustment_id)
        .with_for_update()
    )
    if adj is None:
        raise HTTPException(status_code=404, detail={"code": "ADJUSTMENT_NOT_FOUND", "message": "Adjustment not found."})
    if adj.status != "pending_approval":
        raise HTTPException(status_code=409, detail={"code": "ADJUSTMENT_NOT_PENDING", "message": f"Adjustment is already {adj.status}."})
    if adj.requested_by_user_id == actor_user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "SEPARATION_OF_DUTIES", "message": "Requester cannot reject or approve their own stock adjustment."},
        )

    adj.status = "rejected"
    adj.approved_by_user_id = actor_user_id
    adj.approved_at = datetime.now(timezone.utc)
    adj.reason = f"{adj.reason} | Rejected: {reason.strip()}"[:400]

    record_audit_event(
        db,
        "inventory.adjustment.rejected",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_adjustment",
        target_id=adj.adjustment_id,
        details={"reason": reason.strip()},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(
        hospital_id,
        "inventory.adjustment_rejected",
        {"adjustment_id": str(adj.adjustment_id)},
    )
    return {
        "adjustment_id": str(adj.adjustment_id),
        "status": adj.status,
        "reason": adj.reason,
    }


def record_quarantine_disposition(
    db: Session,
    *,
    hospital_id: UUID,
    batch_id: UUID,
    location_id: UUID,
    actor_user_id: UUID,
    disposition_type: str,
    quantity: str,
    reason: str,
) -> dict[str, object]:
    if disposition_type not in ("supplier_return", "disposal"):
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_DISPOSITION_TYPE", "message": "disposition_type must be 'supplier_return' or 'disposal'."},
        )
    qty = parse_positive_decimal(quantity)
    bal = db.scalar(
        select(InventoryBalance)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.batch_id == batch_id,
            InventoryBalance.location_id == location_id,
        )
        .with_for_update()
    )
    if bal is None:
        raise HTTPException(status_code=404, detail={"code": "BALANCE_NOT_FOUND", "message": "Inventory balance not found for batch and location."})
    batch = db.scalar(select(InventoryBatch).where(InventoryBatch.batch_id == batch_id))
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.product_id == bal.product_id))
    if Decimal(bal.quarantined_quantity) >= qty:
        bal.quarantined_quantity = Decimal(bal.quarantined_quantity) - qty
        bal.record_version += 1
    elif batch is not None and batch.status in ("recalled", "quarantined", "damaged", "expired") and (
        Decimal(bal.physical_quantity) - Decimal(bal.reserved_quantity) >= qty
    ):
        bal.physical_quantity = Decimal(bal.physical_quantity) - qty
        bal.record_version += 1
        mov_type = "supplier_return" if disposition_type == "supplier_return" else "disposal"
        db.add(
            InventoryMovement(
                hospital_id=hospital_id,
                product_id=bal.product_id,
                batch_id=bal.batch_id,
                location_id=bal.location_id,
                movement_type=mov_type,
                signed_quantity=-qty,
                base_unit=prod.base_unit if prod else "units",
                reference_type="quarantine_disposition",
                reference_id=bal.batch_id,
                reason=reason.strip()[:400],
                actor_user_id=actor_user_id,
            )
        )
    else:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INSUFFICIENT_QUARANTINE_STOCK",
                "message": f"Quarantined/recalled stock ({bal.quarantined_quantity} quarantined, {bal.physical_quantity} physical) is insufficient for disposition ({qty}).",
            },
        )
    record_audit_event(
        db,
        f"inventory.quarantine.{disposition_type}",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_batch",
        target_id=batch_id,
        details={"location_id": str(location_id), "quantity": str(qty), "reason": reason.strip()},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(
        hospital_id,
        "inventory.stock_updated",
        {"product_id": str(bal.product_id), "batch_id": str(batch_id), "disposition_type": disposition_type},
    )
    return {
        "batch_id": str(batch_id),
        "location_id": str(location_id),
        "disposition_type": disposition_type,
        "quantity": str(qty),
        "remaining_quarantined_quantity": str(bal.quarantined_quantity),
        "remaining_physical_quantity": str(bal.physical_quantity),
    }


def list_reservations(db: Session, hospital_id: UUID, *, status_filter: str | None = None) -> list[dict[str, object]]:
    from app.services.inventory import expire_stale_reservations

    expire_stale_reservations(db, hospital_id=hospital_id, commit=True)
    stmt = select(InventoryReservation).where(InventoryReservation.hospital_id == hospital_id)
    if status_filter:
        stmt = stmt.where(InventoryReservation.status == status_filter)
    rows = db.scalars(stmt.order_by(InventoryReservation.created_at.desc()).limit(100)).all()
    out: list[dict[str, object]] = []
    for r in rows:
        items = db.scalars(
            select(InventoryReservationItem).where(InventoryReservationItem.reservation_id == r.reservation_id)
        ).all()
        out.append(
            {
                "reservation_id": str(r.reservation_id),
                "pharmacy_order_id": str(r.pharmacy_order_id),
                "pharmacy_order_item_id": str(r.pharmacy_order_item_id),
                "status": r.status,
                "expires_at": r.expires_at.isoformat(),
                "created_at": r.created_at.isoformat(),
                "items": [
                    {
                        "reservation_item_id": str(it.reservation_item_id),
                        "product_id": str(it.product_id),
                        "batch_id": str(it.batch_id),
                        "location_id": str(it.location_id),
                        "reserved_quantity": str(it.reserved_quantity),
                        "consumed_quantity": str(it.consumed_quantity),
                        "unit": it.unit,
                        "status": it.status,
                    }
                    for it in items
                ],
            }
        )
    return out


def list_stock_counts(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(
        select(InventoryStockCount)
        .where(InventoryStockCount.hospital_id == hospital_id)
        .order_by(InventoryStockCount.created_at.desc())
        .limit(50)
    ).all()
    out: list[dict[str, object]] = []
    for c in rows:
        items = db.scalars(
            select(InventoryStockCountItem).where(InventoryStockCountItem.count_id == c.count_id)
        ).all()
        out.append(
            {
                "count_id": str(c.count_id),
                "count_reference": c.count_reference,
                "scope_type": c.scope_type,
                "location_id": str(c.location_id) if c.location_id else None,
                "status": c.status,
                "created_at": c.created_at.isoformat(),
                "closed_at": c.closed_at.isoformat() if c.closed_at else None,
                "items": [
                    {
                        "count_item_id": str(it.count_item_id),
                        "product_id": str(it.product_id),
                        "batch_id": str(it.batch_id),
                        "location_id": str(it.location_id),
                        "expected_quantity": str(it.expected_quantity),
                        "counted_quantity": str(it.counted_quantity) if it.counted_quantity is not None else None,
                        "discrepancy_quantity": str(it.discrepancy_quantity) if it.discrepancy_quantity is not None else None,
                    }
                    for it in items
                ],
            }
        )
    return out


def list_adjustments(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(
        select(InventoryAdjustment)
        .where(InventoryAdjustment.hospital_id == hospital_id)
        .order_by(InventoryAdjustment.created_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "adjustment_id": str(a.adjustment_id),
            "product_id": str(a.product_id),
            "batch_id": str(a.batch_id),
            "location_id": str(a.location_id),
            "category": a.category,
            "signed_quantity": str(a.signed_quantity),
            "unit": a.unit,
            "reason": a.reason,
            "status": a.status,
            "requested_by_user_id": str(a.requested_by_user_id),
            "approved_by_user_id": str(a.approved_by_user_id) if a.approved_by_user_id else None,
            "created_at": a.created_at.isoformat(),
            "approved_at": a.approved_at.isoformat() if a.approved_at else None,
        }
        for a in rows
    ]


def list_transfers(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(
        select(InventoryTransfer)
        .where(InventoryTransfer.hospital_id == hospital_id)
        .order_by(InventoryTransfer.created_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "transfer_id": str(t.transfer_id),
            "transfer_reference": t.transfer_reference,
            "source_location_id": str(t.source_location_id),
            "destination_location_id": str(t.destination_location_id),
            "product_id": str(t.product_id),
            "batch_id": str(t.batch_id),
            "quantity": str(t.quantity),
            "unit": t.unit,
            "status": t.status,
            "notes": t.notes,
            "created_at": t.created_at.isoformat(),
            "received_at": t.received_at.isoformat() if t.received_at else None,
        }
        for t in rows
    ]


def list_recalls(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(
        select(InventoryRecall)
        .where(InventoryRecall.hospital_id == hospital_id)
        .order_by(InventoryRecall.issued_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "recall_id": str(r.recall_id),
            "batch_id": str(r.batch_id),
            "reason": r.reason,
            "status": r.status,
            "issued_at": r.issued_at.isoformat(),
            "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
            "resolution_note": r.resolution_note,
        }
        for r in rows
    ]
