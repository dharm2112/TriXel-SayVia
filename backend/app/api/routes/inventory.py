"""Authenticated Phase 6 inventory, batch, procurement, reservation, and reconciliation API routes."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.models import InventoryBatch, InventoryMovement
from app.services.inventory import (
    activate_inventory_module,
    create_inventory_location,
    create_inventory_product,
    evaluate_product_and_expiry_alerts,
    expire_stale_reservations,
    get_cutover_readiness,
    get_inventory_dashboard,
    get_product_stock_summary,
    list_inventory_locations,
    list_inventory_products,
    lookup_product_or_batch_by_barcode,
    release_reservations_for_order,
    renew_reservation_for_pharmacy_order,
    reserve_inventory_for_pharmacy_order,
    verify_ledger_reconciliation,
)
from app.services.inventory_ops import (
    approve_purchase_order,
    approve_stock_adjustment,
    compute_consumption_forecast,
    create_purchase_order,
    create_stock_adjustment,
    create_stock_count,
    create_supplier,
    issue_batch_recall,
    list_adjustments,
    list_purchase_orders,
    list_recalls,
    list_reservations,
    list_stock_counts,
    list_suppliers,
    list_transfers,
    receive_purchase_order_goods,
    record_quarantine_disposition,
    reject_stock_adjustment,
    submit_and_close_stock_count,
    transfer_stock_between_locations,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


class InventoryConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_enabled: bool = True
    enforce_strict_mapping: bool = True
    require_barcode_on_dispense: bool | None = None
    enforce_readiness_check: bool = True
    reason: str | None = Field(default=None, max_length=400)


class LocationCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(..., min_length=2, max_length=48)
    name: str = Field(..., min_length=2, max_length=160)
    location_type: str = Field(default="main_pharmacy", max_length=32)
    rack_code: str | None = Field(default=None, max_length=48)
    shelf_code: str | None = Field(default=None, max_length=48)
    is_dispensable: bool | None = None


class ProductCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(..., min_length=2, max_length=64)
    product_name: str = Field(..., min_length=2, max_length=200)
    medication_catalog_id: UUID | None = None
    generic_name: str | None = Field(default=None, max_length=200)
    brand_name: str | None = Field(default=None, max_length=200)
    formulation: str = Field(default="tablet", max_length=64)
    strength: str | None = Field(default=None, max_length=48)
    strength_unit: str | None = Field(default=None, max_length=32)
    manufacturer: str | None = Field(default=None, max_length=200)
    barcode: str | None = Field(default=None, max_length=64)
    pack_size: str = Field(default="1", max_length=32)
    base_unit: str = Field(default="tablets", max_length=32)
    dispensing_unit: str = Field(default="tablets", max_length=32)
    unit_conversion_factor: str = Field(default="1", max_length=32)
    storage_instructions: str | None = Field(default=None, max_length=240)
    requires_batch_tracking: bool = True
    requires_expiry_tracking: bool = True
    reorder_threshold: str = Field(default="20", max_length=32)
    reorder_quantity: str = Field(default="100", max_length=32)
    preferred_supplier_id: UUID | None = None
    mapping_verified: bool = False


class SupplierCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplier_code: str = Field(..., min_length=2, max_length=48)
    name: str = Field(..., min_length=2, max_length=200)
    contact_person: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = None
    registration_number: str | None = Field(default=None, max_length=120)
    lead_time_days: int = Field(default=3, ge=0, le=180)
    verification_status: str = Field(default="verified", max_length=24)


class PurchaseOrderItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: UUID
    ordered_quantity: str = Field(..., min_length=1, max_length=32)
    purchase_unit: str | None = Field(default=None, max_length=32)
    pack_conversion_factor: str = Field(default="1", max_length=32)
    unit_cost: str | None = Field(default=None, max_length=32)


class PurchaseOrderCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplier_id: UUID
    items: list[PurchaseOrderItemInput] = Field(..., min_length=1)
    expected_delivery_date: date | None = None
    notes: str | None = None
    submit_immediately: bool = True


class GoodsReceiptItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    po_item_id: UUID
    location_id: UUID
    batch_number: str = Field(..., min_length=1, max_length=80)
    batch_barcode: str | None = Field(default=None, max_length=96)
    manufacturing_date: date | None = None
    expiry_date: date | None = None
    delivered_quantity: str = Field(..., min_length=1, max_length=32)
    accepted_quantity: str = Field(..., min_length=1, max_length=32)
    rejected_quantity: str = Field(default="0", max_length=32)
    quarantined_quantity: str = Field(default="0", max_length=32)


class GoodsReceiptCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[GoodsReceiptItemInput] = Field(..., min_length=1)
    notes: str | None = None


class RecallCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=5, max_length=500)


class StockCountCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_type: str = Field(default="full", max_length=24)
    location_id: UUID | None = None
    product_id: UUID | None = None


class StockCountItemSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    count_item_id: UUID
    counted_quantity: str = Field(..., min_length=1, max_length=32)


class StockCountCloseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[StockCountItemSubmitInput] = Field(..., min_length=1)
    auto_adjust_discrepancies: bool = False
    reason: str = Field(default="Physical cycle count reconciliation", max_length=400)


class AdjustmentCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: UUID
    batch_id: UUID
    location_id: UUID
    category: str = Field(..., max_length=48)
    signed_quantity: str = Field(..., min_length=1, max_length=32)
    reason: str = Field(..., min_length=5, max_length=400)


class TransferCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_location_id: UUID
    destination_location_id: UUID
    product_id: UUID
    batch_id: UUID
    quantity: str = Field(..., min_length=1, max_length=32)
    notes: str | None = None


@router.post("/config")
def update_inventory_config(
    payload: InventoryConfigInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return activate_inventory_module(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        enabled=payload.inventory_enabled,
        enforce_strict_mapping=payload.enforce_strict_mapping,
        require_barcode_on_dispense=payload.require_barcode_on_dispense,
        enforce_readiness_check=True if payload.inventory_enabled else False,
        reason=payload.reason,
    )


@router.get("/cutover-readiness")
def cutover_readiness(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_cutover_readiness(db, hospital_id=staff.hospital.hospital_id)


@router.get("/dashboard")
def inventory_dashboard(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return get_inventory_dashboard(db, hospital_id=staff.hospital.hospital_id)


@router.get("/locations")
def get_locations(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_inventory_locations(db, staff.hospital.hospital_id)


@router.post("/locations")
def post_location(
    payload: LocationCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:product:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_inventory_location(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )


@router.get("/products")
def get_products(
    response: Response,
    q: str = Query(default="", max_length=120),
    active_only: bool = Query(default=False),
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_inventory_products(db, hospital_id=staff.hospital.hospital_id, q=q, active_only=active_only)


@router.post("/products")
def post_product(
    payload: ProductCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:product:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_inventory_product(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )


@router.get("/products/{product_id}")
def get_product_detail(
    product_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    summary = get_product_stock_summary(db, hospital_id=staff.hospital.hospital_id, product_id=product_id)
    summary["forecast"] = compute_consumption_forecast(db, hospital_id=staff.hospital.hospital_id, product_id=product_id)
    return summary


@router.get("/barcode/{raw_barcode}")
def scan_barcode_lookup(
    raw_barcode: str,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return lookup_product_or_batch_by_barcode(db, hospital_id=staff.hospital.hospital_id, raw_barcode=raw_barcode)


@router.get("/batches")
def list_batches(
    response: Response,
    status: str | None = Query(default=None, max_length=32),
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    stmt = select(InventoryBatch).where(InventoryBatch.hospital_id == staff.hospital.hospital_id)
    if status:
        stmt = stmt.where(InventoryBatch.status == status)
    rows = db.scalars(stmt.order_by(InventoryBatch.expiry_date.asc().nullslast())).all()
    return [
        {
            "batch_id": str(b.batch_id),
            "product_id": str(b.product_id),
            "batch_number": b.batch_number,
            "expiry_date": b.expiry_date.isoformat() if b.expiry_date else None,
            "status": b.status,
            "recall_reason": b.recall_reason,
            "received_at": b.received_at.isoformat(),
        }
        for b in rows
    ]


@router.post("/batches/{batch_id}/recall")
def post_batch_recall(
    batch_id: UUID,
    payload: RecallCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:recall")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return issue_batch_recall(
        db,
        hospital_id=staff.hospital.hospital_id,
        batch_id=batch_id,
        actor_user_id=staff.user.user_id,
        reason=payload.reason,
    )


@router.get("/suppliers")
def get_suppliers(
    response: Response,
    staff: StaffContext = Depends(require_permission("procurement:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_suppliers(db, staff.hospital.hospital_id)


@router.post("/suppliers")
def post_supplier(
    payload: SupplierCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("suppliers:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_supplier(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )


@router.get("/purchase-orders")
def get_pos(
    response: Response,
    staff: StaffContext = Depends(require_permission("procurement:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_purchase_orders(db, staff.hospital.hospital_id)


@router.post("/purchase-orders")
def post_po(
    payload: PurchaseOrderCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("procurement:create")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_purchase_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        supplier_id=payload.supplier_id,
        items=[i.model_dump(mode="json") for i in payload.items],
        expected_delivery_date=payload.expected_delivery_date,
        notes=payload.notes,
        submit_immediately=payload.submit_immediately,
    )


@router.post("/purchase-orders/{po_id}/approve")
def post_approve_po(
    po_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("procurement:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return approve_purchase_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        po_id=po_id,
        actor_user_id=staff.user.user_id,
    )


@router.post("/purchase-orders/{po_id}/receive")
def post_receive_po(
    po_id: UUID,
    payload: GoodsReceiptCreateInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("inventory:receive")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return receive_purchase_order_goods(
        db,
        hospital_id=staff.hospital.hospital_id,
        po_id=po_id,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        items=[i.model_dump(mode="json") for i in payload.items],
        notes=payload.notes,
    )


@router.post("/reservations/orders/{order_id}")
def post_reserve_order(
    order_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:reserve")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return reserve_inventory_for_pharmacy_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        ttl_minutes=settings.inventory_default_reservation_ttl_minutes,
        min_shelf_life_days=settings.inventory_min_shelf_life_days,
    )


class ReservationReleaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=5, max_length=300)


class AdjustmentRejectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=5, max_length=300)


class QuarantineDispositionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location_id: UUID
    disposition_type: str = Field(..., max_length=32)
    quantity: str = Field(..., min_length=1, max_length=32)
    reason: str = Field(..., min_length=5, max_length=400)


@router.get("/reservations")
def get_reservations(
    response: Response,
    status: str | None = Query(default=None, max_length=32),
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_reservations(db, staff.hospital.hospital_id, status_filter=status)


@router.post("/reservations/expire-overdue")
def post_expire_overdue_reservations(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:reserve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return expire_stale_reservations(db, hospital_id=staff.hospital.hospital_id, commit=True)


@router.post("/reservations/orders/{order_id}/renew")
def post_renew_order_reservation(
    order_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:reserve")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return renew_reservation_for_pharmacy_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        ttl_minutes=settings.inventory_default_reservation_ttl_minutes,
    )


@router.post("/reservations/orders/{order_id}/release")
def post_release_order(
    order_id: UUID,
    payload: ReservationReleaseInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:reserve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    released = release_reservations_for_order(
        db,
        hospital_id=staff.hospital.hospital_id,
        order_id=order_id,
        actor_user_id=staff.user.user_id,
        release_reason=payload.reason.strip(),
    )
    return {"pharmacy_order_id": str(order_id), "released_count": released}


@router.get("/counts")
def get_stock_counts(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_stock_counts(db, staff.hospital.hospital_id)


@router.post("/counts")
def post_stock_count(
    payload: StockCountCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:count")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_stock_count(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        scope_type=payload.scope_type,
        location_id=payload.location_id,
        product_id=payload.product_id,
    )


@router.post("/counts/{count_id}/close")
def post_close_stock_count(
    count_id: UUID,
    payload: StockCountCloseInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:count")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return submit_and_close_stock_count(
        db,
        hospital_id=staff.hospital.hospital_id,
        count_id=count_id,
        actor_user_id=staff.user.user_id,
        counted_items=[i.model_dump(mode="json") for i in payload.items],
        auto_adjust_discrepancies=payload.auto_adjust_discrepancies,
        reason=payload.reason,
    )


@router.get("/adjustments")
def get_adjustments(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_adjustments(db, staff.hospital.hospital_id)


@router.post("/adjustments")
def post_adjustment(
    payload: AdjustmentCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:adjust")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_stock_adjustment(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )


@router.post("/adjustments/{adjustment_id}/approve")
def post_approve_adjustment(
    adjustment_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:adjust:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return approve_stock_adjustment(
        db,
        hospital_id=staff.hospital.hospital_id,
        adjustment_id=adjustment_id,
        actor_user_id=staff.user.user_id,
    )


@router.post("/adjustments/{adjustment_id}/reject")
def post_reject_adjustment(
    adjustment_id: UUID,
    payload: AdjustmentRejectInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:adjust:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return reject_stock_adjustment(
        db,
        hospital_id=staff.hospital.hospital_id,
        adjustment_id=adjustment_id,
        actor_user_id=staff.user.user_id,
        reason=payload.reason,
    )


@router.get("/transfers")
def get_transfers(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_transfers(db, staff.hospital.hospital_id)


@router.post("/transfers")
def post_transfer(
    payload: TransferCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:transfer")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return transfer_stock_between_locations(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )


@router.get("/recalls")
def get_recalls(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    return list_recalls(db, staff.hospital.hospital_id)


@router.post("/batches/{batch_id}/quarantine-disposition")
def post_quarantine_disposition(
    batch_id: UUID,
    payload: QuarantineDispositionInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:adjust:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return record_quarantine_disposition(
        db,
        hospital_id=staff.hospital.hospital_id,
        batch_id=batch_id,
        location_id=payload.location_id,
        actor_user_id=staff.user.user_id,
        disposition_type=payload.disposition_type,
        quantity=payload.quantity,
        reason=payload.reason,
    )


@router.get("/movements")
def list_movements(
    response: Response,
    product_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    stmt = select(InventoryMovement).where(InventoryMovement.hospital_id == staff.hospital.hospital_id)
    if product_id is not None:
        stmt = stmt.where(InventoryMovement.product_id == product_id)
    rows = db.scalars(stmt.order_by(InventoryMovement.created_at.desc()).limit(limit)).all()
    return [
        {
            "movement_id": str(m.movement_id),
            "product_id": str(m.product_id),
            "batch_id": str(m.batch_id),
            "location_id": str(m.location_id),
            "movement_type": m.movement_type,
            "signed_quantity": str(m.signed_quantity),
            "base_unit": m.base_unit,
            "reference_type": m.reference_type,
            "reference_id": str(m.reference_id),
            "reason": m.reason,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


@router.get("/alerts")
def get_alerts(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    res = evaluate_product_and_expiry_alerts(db, hospital_id=staff.hospital.hospital_id)
    db.commit()
    return res


class InventoryVoiceQueryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(..., min_length=2, max_length=500)
    language: str = Field(default="en-IN", max_length=16)


@router.post("/voice-query")
def post_inventory_voice_query(
    payload: InventoryVoiceQueryInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    from app.services.inventory_voice import handle_authorized_inventory_voice_query

    return handle_authorized_inventory_voice_query(
        db,
        hospital_id=staff.hospital.hospital_id,
        transcript=payload.transcript,
        language=payload.language,
    )


@router.get("/reconciliation")
def get_reconciliation(
    response: Response,
    staff: StaffContext = Depends(require_permission("inventory:reports")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return verify_ledger_reconciliation(db, hospital_id=staff.hospital.hospital_id)
