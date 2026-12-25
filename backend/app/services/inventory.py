"""Phase 6 core inventory service: config, locations, products, batches, FEFO, reservations, alerts, and reconciliation."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Hospital,
    HospitalInventoryConfig,
    InventoryAlert,
    InventoryBalance,
    InventoryBatch,
    InventoryLocation,
    InventoryMovement,
    InventoryProduct,
    InventoryRecall,
    InventoryReservation,
    InventoryReservationItem,
    InventorySupplier,
    MedicationCatalog,
    PharmacyOrder,
    PharmacyOrderItem,
)
from app.services.audit import record_audit_event
from app.services.ws_queue import queue_ws_manager

_POS_DEC_RE = re.compile(r"^\d+(\.\d{1,4})?$")
_GS1_GTIN_RE = re.compile(r"01(\d{14})")
_GS1_EXP_RE = re.compile(r"17(\d{6})")
_GS1_LOT_RE = re.compile(r"10([^\x1d]{1,20})")


def _emit_inventory_ws_event(hospital_id: UUID, event_type: str, details: dict[str, object]) -> None:
    queue_ws_manager.broadcast_sync(
        hospital_id,
        {"event": event_type, "hospital_id": str(hospital_id), **details},
    )


def _hospital_today(db: Session, hospital_id: UUID, now: datetime | None = None) -> date:
    hosp = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
    tz_name = hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata"
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(ZoneInfo(tz_name)).date()


def parse_positive_decimal(raw: object, *, field: str = "quantity", allow_zero: bool = False) -> Decimal:
    text = str(raw).strip() if raw is not None else ""
    if not _POS_DEC_RE.fullmatch(text):
        raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": f"{field} must be a non-negative decimal (max 4 decimals)."})
    try:
        val = Decimal(text)
    except (InvalidOperation, ValueError):
        raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": f"Invalid {field}."})
    if not allow_zero and val <= Decimal("0"):
        raise HTTPException(status_code=422, detail={"code": "INVALID_QUANTITY", "message": f"{field} must be positive."})
    return val


def parse_gs1_or_plain_barcode(raw_barcode: str) -> dict[str, str | None]:
    """Parse plain barcodes or GS1-128 strings sequentially (preserving leading zeros)."""
    cleaned = raw_barcode.strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail={"code": "INVALID_BARCODE", "message": "Barcode cannot be empty."})
    gtin = None
    lot = None
    exp = None
    if cleaned.startswith("01") and len(cleaned) >= 16 and cleaned[2:16].isdigit():
        gtin = cleaned[2:16]  # Preserves leading zeros
        pos = 16
        while pos < len(cleaned):
            if cleaned[pos] == "\x1d":
                pos += 1
                continue
            ai = cleaned[pos : pos + 2]
            if ai == "17" and pos + 8 <= len(cleaned) and cleaned[pos + 2 : pos + 8].isdigit():
                exp = cleaned[pos + 2 : pos + 8]
                pos += 8
            elif ai == "10":
                end = cleaned.find("\x1d", pos + 2)
                lot = cleaned[pos + 2 :] if end == -1 else cleaned[pos + 2 : end]
                pos = len(cleaned) if end == -1 else end + 1
            else:
                break
    return {"raw": cleaned, "gtin": gtin, "batch_number": lot, "expiry_yymmdd": exp}


def get_or_create_inventory_config(db: Session, hospital_id: UUID) -> HospitalInventoryConfig:
    cfg = db.scalar(select(HospitalInventoryConfig).where(HospitalInventoryConfig.hospital_id == hospital_id))
    if cfg is None:
        cfg = HospitalInventoryConfig(hospital_id=hospital_id, inventory_enabled=False, enforce_strict_mapping=True)
        db.add(cfg)
        db.flush()
    return cfg


def get_cutover_readiness(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    """Evaluate hospital readiness for safe inventory activation or deactivation."""
    cfg = get_or_create_inventory_config(db, hospital_id)
    active_locs = db.scalar(
        select(func.count(InventoryLocation.location_id)).where(
            InventoryLocation.hospital_id == hospital_id,
            InventoryLocation.is_active.is_(True),
            InventoryLocation.is_dispensable.is_(True),
        )
    ) or 0
    total_prods = db.scalar(
        select(func.count(InventoryProduct.product_id)).where(
            InventoryProduct.hospital_id == hospital_id,
            InventoryProduct.is_active.is_(True),
        )
    ) or 0
    mapped_prods = db.scalar(
        select(func.count(InventoryProduct.product_id)).where(
            InventoryProduct.hospital_id == hospital_id,
            InventoryProduct.is_active.is_(True),
            InventoryProduct.mapping_verified.is_(True),
        )
    ) or 0
    missing_expiry_batches = db.scalar(
        select(func.count(InventoryBatch.batch_id))
        .join(InventoryProduct, InventoryProduct.product_id == InventoryBatch.product_id)
        .where(
            InventoryBatch.hospital_id == hospital_id,
            InventoryBatch.status == "available",
            InventoryProduct.requires_expiry_tracking.is_(True),
            InventoryBatch.expiry_date.is_(None),
        )
    ) or 0
    open_orders = db.scalar(
        select(func.count(PharmacyOrder.pharmacy_order_id)).where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.fulfillment_status.in_(["pending", "under_review", "preparing", "ready_for_collection", "partially_dispensed"]),
        )
    ) or 0
    active_reservations = db.scalar(
        select(func.count(InventoryReservation.reservation_id)).where(
            InventoryReservation.hospital_id == hospital_id,
            InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
        )
    ) or 0
    recon = verify_ledger_reconciliation(db, hospital_id=hospital_id)

    blockers: list[str] = []
    warnings: list[str] = []
    if active_locs == 0:
        blockers.append("No active dispensable storage location is configured.")
    if not recon["consistent"]:
        blockers.append(f"Ledger reconciliation has {len(recon['discrepancies'])} unresolved discrepancy(s).")
    if missing_expiry_batches > 0:
        blockers.append(f"{missing_expiry_batches} active batch(es) require expiry dates.")
    if total_prods > 0 and mapped_prods == 0:
        warnings.append("No active inventory products have verified medication catalog mappings.")
    if open_orders > 0:
        warnings.append(f"{open_orders} open pharmacy order(s) exist.")

    return {
        "hospital_id": str(hospital_id),
        "inventory_enabled": cfg.inventory_enabled,
        "enforce_strict_mapping": cfg.enforce_strict_mapping,
        "require_barcode_on_dispense": cfg.require_barcode_on_dispense,
        "ready_for_activation": len(blockers) == 0,
        "safe_for_deactivation": int(active_reservations) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "metrics": {
            "active_dispensable_locations": int(active_locs),
            "active_products": int(total_prods),
            "verified_mapped_products": int(mapped_prods),
            "missing_expiry_batches": int(missing_expiry_batches),
            "open_pharmacy_orders": int(open_orders),
            "active_reservations": int(active_reservations),
            "ledger_consistent": bool(recon["consistent"]),
        },
    }


def activate_inventory_module(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    enabled: bool = True,
    enforce_strict_mapping: bool = True,
    require_barcode_on_dispense: bool | None = None,
    enforce_readiness_check: bool = False,
    reason: str | None = None,
) -> dict[str, object]:
    cfg = get_or_create_inventory_config(db, hospital_id)
    if enabled and enforce_readiness_check:
        readiness = get_cutover_readiness(db, hospital_id=hospital_id)
        if not readiness["ready_for_activation"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CUTOVER_NOT_READY",
                    "message": "; ".join(readiness["blockers"]),
                },
            )
    if not enabled and cfg.inventory_enabled:
        active_res = db.scalar(
            select(func.count(InventoryReservation.reservation_id)).where(
                InventoryReservation.hospital_id == hospital_id,
                InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
            )
        ) or 0
        if active_res > 0:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ACTIVE_RESERVATIONS_EXIST",
                    "message": "Release or complete active inventory reservations before disabling inventory.",
                },
            )
    cfg.inventory_enabled = enabled
    cfg.enforce_strict_mapping = enforce_strict_mapping
    if require_barcode_on_dispense is not None:
        cfg.require_barcode_on_dispense = require_barcode_on_dispense
    if enabled and cfg.activated_at is None:
        cfg.activated_at = datetime.now(timezone.utc)
        cfg.activated_by_user_id = actor_user_id
    record_audit_event(
        db,
        "inventory.config.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="hospital_inventory_config",
        target_id=hospital_id,
        details={
            "enabled": enabled,
            "strict_mapping": enforce_strict_mapping,
            "require_barcode_on_dispense": cfg.require_barcode_on_dispense,
            **({"reason": reason.strip()} if reason and reason.strip() else {}),
        },
        commit=False,
    )
    db.commit()
    return {
        "hospital_id": str(hospital_id),
        "inventory_enabled": cfg.inventory_enabled,
        "enforce_strict_mapping": cfg.enforce_strict_mapping,
        "require_barcode_on_dispense": cfg.require_barcode_on_dispense,
        "activated_at": cfg.activated_at.isoformat() if cfg.activated_at else None,
    }


def create_inventory_location(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    code: str,
    name: str,
    location_type: str = "main_pharmacy",
    rack_code: str | None = None,
    shelf_code: str | None = None,
    is_dispensable: bool | None = None,
) -> dict[str, object]:
    norm_code = code.strip().upper()
    exists = db.scalar(
        select(InventoryLocation).where(InventoryLocation.hospital_id == hospital_id, InventoryLocation.code == norm_code)
    )
    if exists is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_LOCATION_CODE", "message": f"Location code '{norm_code}' already exists."})
    dispensable = is_dispensable if is_dispensable is not None else location_type in {"main_pharmacy", "satellite_pharmacy", "central_store"}
    loc = InventoryLocation(
        hospital_id=hospital_id,
        code=norm_code,
        name=name.strip(),
        location_type=location_type,
        rack_code=rack_code.strip() if rack_code else None,
        shelf_code=shelf_code.strip() if shelf_code else None,
        is_dispensable=dispensable,
    )
    db.add(loc)
    record_audit_event(
        db,
        "inventory.location.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_location",
        target_id=loc.location_id,
        details={"code": norm_code, "type": location_type},
        commit=False,
    )
    db.commit()
    return _serialize_location(loc)


def _serialize_location(loc: InventoryLocation) -> dict[str, object]:
    return {
        "location_id": str(loc.location_id),
        "code": loc.code,
        "name": loc.name,
        "location_type": loc.location_type,
        "rack_code": loc.rack_code,
        "shelf_code": loc.shelf_code,
        "is_dispensable": loc.is_dispensable,
        "is_active": loc.is_active,
    }


def list_inventory_locations(db: Session, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(
        select(InventoryLocation).where(InventoryLocation.hospital_id == hospital_id).order_by(InventoryLocation.code.asc())
    ).all()
    return [_serialize_location(r) for r in rows]


def create_inventory_product(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    sku: str,
    product_name: str,
    medication_catalog_id: UUID | None = None,
    generic_name: str | None = None,
    brand_name: str | None = None,
    formulation: str = "tablet",
    strength: str | None = None,
    strength_unit: str | None = None,
    manufacturer: str | None = None,
    barcode: str | None = None,
    pack_size: str = "1",
    base_unit: str = "tablets",
    dispensing_unit: str = "tablets",
    unit_conversion_factor: str = "1",
    storage_instructions: str | None = None,
    requires_batch_tracking: bool = True,
    requires_expiry_tracking: bool = True,
    reorder_threshold: str = "20",
    reorder_quantity: str = "100",
    preferred_supplier_id: UUID | None = None,
    mapping_verified: bool = False,
) -> dict[str, object]:
    norm_sku = sku.strip().upper()
    if db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.sku == norm_sku)) is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_SKU", "message": f"SKU '{norm_sku}' already exists."})
    norm_barcode = barcode.strip() if barcode and barcode.strip() else None
    if norm_barcode and db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.barcode == norm_barcode)) is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_BARCODE", "message": f"Barcode '{norm_barcode}' is already assigned."})

    if medication_catalog_id is not None:
        cat = db.scalar(select(MedicationCatalog).where(MedicationCatalog.hospital_id == hospital_id, MedicationCatalog.catalog_id == medication_catalog_id))
        if cat is None:
            raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND", "message": "Medication catalog item not found."})

    if preferred_supplier_id is not None:
        sup = db.scalar(select(InventorySupplier).where(InventorySupplier.hospital_id == hospital_id, InventorySupplier.supplier_id == preferred_supplier_id))
        if sup is None:
            raise HTTPException(status_code=404, detail={"code": "SUPPLIER_NOT_FOUND", "message": "Preferred supplier not found."})

    prod = InventoryProduct(
        hospital_id=hospital_id,
        medication_catalog_id=medication_catalog_id,
        sku=norm_sku,
        product_name=product_name.strip(),
        generic_name=generic_name.strip() if generic_name else None,
        brand_name=brand_name.strip() if brand_name else None,
        formulation=formulation.strip(),
        strength=strength.strip() if strength else None,
        strength_unit=strength_unit.strip() if strength_unit else None,
        manufacturer=manufacturer.strip() if manufacturer else None,
        barcode=norm_barcode,
        pack_size=parse_positive_decimal(pack_size, field="pack_size"),
        base_unit=base_unit.strip(),
        dispensing_unit=dispensing_unit.strip(),
        unit_conversion_factor=parse_positive_decimal(unit_conversion_factor, field="unit_conversion_factor"),
        storage_instructions=storage_instructions.strip() if storage_instructions else None,
        requires_batch_tracking=requires_batch_tracking,
        requires_expiry_tracking=requires_expiry_tracking,
        reorder_threshold=parse_positive_decimal(reorder_threshold, field="reorder_threshold", allow_zero=True),
        reorder_quantity=parse_positive_decimal(reorder_quantity, field="reorder_quantity", allow_zero=True),
        preferred_supplier_id=preferred_supplier_id,
        mapping_verified=bool(mapping_verified and medication_catalog_id is not None),
    )
    db.add(prod)
    record_audit_event(
        db,
        "inventory.product.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_product",
        target_id=prod.product_id,
        details={"sku": norm_sku, "mapping_verified": prod.mapping_verified},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.product_updated", {"product_id": str(prod.product_id)})
    return get_product_stock_summary(db, hospital_id=hospital_id, product_id=prod.product_id)


def is_batch_eligible_for_dispense(
    batch: InventoryBatch,
    *,
    hospital_today: date,
    min_shelf_life_days: int = 0,
) -> tuple[bool, str | None]:
    if batch.status == "recalled":
        return False, "recalled"
    if batch.status in {"quarantined", "expired", "damaged", "depleted", "returned", "disposed", "pending_inspection"}:
        return False, batch.status
    if batch.status != "available":
        return False, batch.status
    if batch.expiry_date is not None:
        if batch.expiry_date <= hospital_today:
            return False, "expired"
        if min_shelf_life_days > 0 and batch.expiry_date < hospital_today + timedelta(days=min_shelf_life_days):
            return False, "insufficient_shelf_life"
    return True, None


def get_product_stock_summary(db: Session, *, hospital_id: UUID, product_id: UUID) -> dict[str, object]:
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Inventory product not found."})

    today = _hospital_today(db, hospital_id)
    rows = db.execute(
        select(InventoryBalance, InventoryBatch, InventoryLocation)
        .join(InventoryBatch, InventoryBatch.batch_id == InventoryBalance.batch_id)
        .join(InventoryLocation, InventoryLocation.location_id == InventoryBalance.location_id)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.product_id == product_id,
        )
        .order_by(InventoryBatch.expiry_date.asc().nullslast(), InventoryBatch.received_at.asc(), InventoryBatch.batch_id.asc())
    ).all()

    physical_total = Decimal("0")
    eligible_physical = Decimal("0")
    reserved_total = Decimal("0")
    available_total = Decimal("0")
    quarantined_total = Decimal("0")
    expired_total = Decimal("0")
    recalled_total = Decimal("0")
    damaged_total = Decimal("0")
    in_transit_total = Decimal("0")
    batches_out: list[dict[str, object]] = []

    for bal, batch, loc in rows:
        phys = Decimal(bal.physical_quantity)
        res = Decimal(bal.reserved_quantity)
        physical_total += phys
        reserved_total += res
        quarantined_total += Decimal(bal.quarantined_quantity)
        damaged_total += Decimal(bal.damaged_quantity)
        in_transit_total += Decimal(bal.in_transit_quantity)

        eligible, reason = is_batch_eligible_for_dispense(batch, hospital_today=today)
        if reason == "expired":
            expired_total += phys
        elif reason == "recalled":
            recalled_total += phys
        elif eligible and loc.is_dispensable and loc.is_active and prod.is_active:
            eligible_physical += phys
            avail = max(Decimal("0"), phys - res)
            available_total += avail
        batches_out.append(
            {
                "balance_id": str(bal.balance_id),
                "batch_id": str(batch.batch_id),
                "batch_number": batch.batch_number,
                "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                "batch_status": batch.status,
                "eligible": bool(eligible and loc.is_dispensable and loc.is_active),
                "ineligible_reason": reason or (None if loc.is_dispensable else "non_dispensable_location"),
                "location_id": str(loc.location_id),
                "location_code": loc.code,
                "location_name": loc.name,
                "rack_code": loc.rack_code,
                "shelf_code": loc.shelf_code,
                "physical_quantity": str(phys),
                "reserved_quantity": str(res),
                "available_quantity": str(max(Decimal("0"), phys - res)) if (eligible and loc.is_dispensable and loc.is_active) else "0",
            }
        )

    stock_status = "healthy"
    if not prod.is_active:
        stock_status = "inactive"
    elif available_total <= Decimal("0"):
        stock_status = "out_of_stock"
    elif prod.reorder_threshold > Decimal("0") and available_total <= (prod.reorder_threshold / Decimal("2")):
        stock_status = "critical_stock"
    elif prod.reorder_threshold > Decimal("0") and available_total <= prod.reorder_threshold:
        stock_status = "low_stock"

    return {
        "product_id": str(prod.product_id),
        "medication_catalog_id": str(prod.medication_catalog_id) if prod.medication_catalog_id else None,
        "sku": prod.sku,
        "product_name": prod.product_name,
        "generic_name": prod.generic_name,
        "brand_name": prod.brand_name,
        "formulation": prod.formulation,
        "strength": prod.strength,
        "strength_unit": prod.strength_unit,
        "manufacturer": prod.manufacturer,
        "barcode": prod.barcode,
        "base_unit": prod.base_unit,
        "dispensing_unit": prod.dispensing_unit,
        "pack_size": str(prod.pack_size),
        "reorder_threshold": str(prod.reorder_threshold),
        "reorder_quantity": str(prod.reorder_quantity),
        "mapping_verified": prod.mapping_verified,
        "is_active": prod.is_active,
        "stock_status": stock_status,
        "physical_quantity": str(physical_total),
        "eligible_physical_quantity": str(eligible_physical),
        "reserved_quantity": str(reserved_total),
        "available_quantity": str(available_total),
        "quarantined_quantity": str(quarantined_total),
        "expired_quantity": str(expired_total),
        "recalled_quantity": str(recalled_total),
        "damaged_quantity": str(damaged_total),
        "in_transit_quantity": str(in_transit_total),
        "batches": batches_out,
    }


def summarize_hospital_inventory_metrics(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    """Compute hospital-scoped inventory stock breakdown and reorder metrics in batched queries."""
    today = _hospital_today(db, hospital_id)
    products = db.scalars(
        select(InventoryProduct).where(
            InventoryProduct.hospital_id == hospital_id,
            InventoryProduct.is_active.is_(True),
        )
    ).all()
    active_ids = {p.product_id for p in products}
    avail_by_product: dict[UUID, Decimal] = {p.product_id: Decimal("0") for p in products}

    rows = db.execute(
        select(InventoryBalance, InventoryBatch, InventoryLocation)
        .join(InventoryBatch, InventoryBatch.batch_id == InventoryBalance.batch_id)
        .join(InventoryLocation, InventoryLocation.location_id == InventoryBalance.location_id)
        .where(InventoryBalance.hospital_id == hospital_id)
    ).all()

    physical_total = Decimal("0")
    available_total = Decimal("0")
    reserved_total = Decimal("0")
    quarantined_total = Decimal("0")
    damaged_total = Decimal("0")
    expired_total = Decimal("0")
    in_transit_total = Decimal("0")

    for bal, batch, loc in rows:
        phys = Decimal(bal.physical_quantity)
        res = Decimal(bal.reserved_quantity)
        quar = Decimal(bal.quarantined_quantity)
        dmg = Decimal(bal.damaged_quantity)
        transit = Decimal(bal.in_transit_quantity)

        physical_total += phys
        reserved_total += res
        quarantined_total += quar
        damaged_total += dmg
        in_transit_total += transit

        eligible, reason = is_batch_eligible_for_dispense(batch, hospital_today=today)
        if reason == "expired":
            expired_total += phys
        elif reason == "quarantined" and quar == Decimal("0"):
            quarantined_total += phys
        elif reason == "damaged" and dmg == Decimal("0"):
            damaged_total += phys
        elif eligible and loc.is_dispensable and loc.is_active and bal.product_id in active_ids:
            avail = max(Decimal("0"), phys - res)
            available_total += avail
            avail_by_product[bal.product_id] = avail_by_product.get(bal.product_id, Decimal("0")) + avail

    low_stock = 0
    out_of_stock = 0
    reorder_alert_products = 0
    for prod in products:
        avail = avail_by_product.get(prod.product_id, Decimal("0"))
        if avail <= Decimal("0"):
            out_of_stock += 1
            if prod.reorder_threshold > Decimal("0"):
                reorder_alert_products += 1
        elif prod.reorder_threshold > Decimal("0") and avail <= prod.reorder_threshold:
            low_stock += 1
            reorder_alert_products += 1

    cutoff_30d = today + timedelta(days=30)
    expiring_batches_30d = int(
        db.scalar(
            select(func.count(InventoryBatch.batch_id)).where(
                InventoryBatch.hospital_id == hospital_id,
                InventoryBatch.status == "available",
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date > today,
                InventoryBatch.expiry_date <= cutoff_30d,
            )
        )
        or 0
    )

    return {
        "hospital_today": today.isoformat(),
        "active_products": len(products),
        "low_stock_products": low_stock,
        "out_of_stock_products": out_of_stock,
        "reorder_alert_products": reorder_alert_products,
        "expiring_batches_30d": expiring_batches_30d,
        "physical_stock": str(physical_total.quantize(Decimal("0.0001"))),
        "available_stock": str(available_total.quantize(Decimal("0.0001"))),
        "reserved_stock": str(reserved_total.quantize(Decimal("0.0001"))),
        "quarantined_stock": str(quarantined_total.quantize(Decimal("0.0001"))),
        "damaged_stock": str(damaged_total.quantize(Decimal("0.0001"))),
        "expired_stock": str(expired_total.quantize(Decimal("0.0001"))),
        "in_transit_stock": str(in_transit_total.quantize(Decimal("0.0001"))),
    }


def list_inventory_products(
    db: Session,
    *,
    hospital_id: UUID,
    q: str = "",
    active_only: bool = False,
) -> list[dict[str, object]]:
    stmt = select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id)
    if active_only:
        stmt = stmt.where(InventoryProduct.is_active.is_(True))
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            InventoryProduct.product_name.ilike(pat)
            | InventoryProduct.sku.ilike(pat)
            | InventoryProduct.barcode.ilike(pat)
            | InventoryProduct.generic_name.ilike(pat)
        )
    prods = db.scalars(stmt.order_by(InventoryProduct.product_name.asc())).all()
    return [get_product_stock_summary(db, hospital_id=hospital_id, product_id=p.product_id) for p in prods]


def lookup_product_or_batch_by_barcode(
    db: Session,
    *,
    hospital_id: UUID,
    raw_barcode: str,
) -> dict[str, object]:
    parsed = parse_gs1_or_plain_barcode(raw_barcode)
    code = parsed["gtin"] or parsed["raw"]
    batch = db.scalar(
        select(InventoryBatch).where(
            InventoryBatch.hospital_id == hospital_id,
            (InventoryBatch.barcode == parsed["raw"]) | (InventoryBatch.batch_number == (parsed["batch_number"] or "")),
        )
    )
    prod = db.scalar(
        select(InventoryProduct).where(
            InventoryProduct.hospital_id == hospital_id,
            (InventoryProduct.barcode == code) | (InventoryProduct.sku == code.upper()),
        )
    )
    if prod is None and batch is not None:
        prod = db.scalar(select(InventoryProduct).where(InventoryProduct.product_id == batch.product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "BARCODE_NOT_FOUND", "message": "No inventory product or batch matched the scanned barcode."})
    summary = get_product_stock_summary(db, hospital_id=hospital_id, product_id=prod.product_id)
    return {
        "parsed": parsed,
        "product": summary,
        "matched_batch_id": str(batch.batch_id) if batch else None,
        "matched_batch_number": batch.batch_number if batch else None,
    }


def resolve_product_for_order_item(
    db: Session,
    *,
    hospital_id: UUID,
    order_item: PharmacyOrderItem,
) -> InventoryProduct | None:
    """Resolve ONLY via verified medication_catalog_id mapping — never approximate name matching."""
    if order_item.medication_catalog_id is None:
        return None
    return db.scalar(
        select(InventoryProduct)
        .where(
            InventoryProduct.hospital_id == hospital_id,
            InventoryProduct.medication_catalog_id == order_item.medication_catalog_id,
            InventoryProduct.mapping_verified.is_(True),
            InventoryProduct.is_active.is_(True),
        )
        .order_by(InventoryProduct.created_at.asc())
        .limit(1)
    )


def select_fefo_allocations(
    db: Session,
    *,
    hospital_id: UUID,
    product_id: UUID,
    required_quantity: Decimal,
    min_shelf_life_days: int = 0,
    lock_for_update: bool = False,
) -> list[dict[str, object]]:
    """Select eligible balances ordered by earliest expiry, earliest receipt, deterministic balance_id."""
    today = _hospital_today(db, hospital_id)
    stmt = (
        select(InventoryBalance, InventoryBatch, InventoryLocation)
        .join(InventoryBatch, InventoryBatch.batch_id == InventoryBalance.batch_id)
        .join(InventoryLocation, InventoryLocation.location_id == InventoryBalance.location_id)
        .where(
            InventoryBalance.hospital_id == hospital_id,
            InventoryBalance.product_id == product_id,
            InventoryLocation.is_dispensable.is_(True),
            InventoryLocation.is_active.is_(True),
            InventoryBatch.status == "available",
        )
        .order_by(
            InventoryBatch.expiry_date.asc().nullslast(),
            InventoryBatch.received_at.asc(),
            InventoryBalance.balance_id.asc(),
        )
    )
    if lock_for_update:
        stmt = stmt.with_for_update(of=InventoryBalance)

    rows = db.execute(stmt).all()
    allocations: list[dict[str, object]] = []
    remaining = required_quantity
    for bal, batch, loc in rows:
        if remaining <= Decimal("0"):
            break
        eligible, _reason = is_batch_eligible_for_dispense(batch, hospital_today=today, min_shelf_life_days=min_shelf_life_days)
        if not eligible:
            continue
        avail = Decimal(bal.physical_quantity) - Decimal(bal.reserved_quantity)
        if avail <= Decimal("0"):
            continue
        take = min(avail, remaining)
        allocations.append(
            {
                "balance": bal,
                "batch": batch,
                "location": loc,
                "quantity": take,
            }
        )
        remaining -= take
    return allocations


def expire_stale_reservations(
    db: Session,
    *,
    hospital_id: UUID | None = None,
    now: datetime | None = None,
    batch_limit: int = 100,
    commit: bool = True,
) -> dict[str, int]:
    """Atomically and idempotently expire overdue reservations, releasing unconsumed stock without touching physical stock."""
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)

    stmt = (
        select(InventoryReservation)
        .where(
            InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
            InventoryReservation.expires_at <= current_time,
        )
        .order_by(InventoryReservation.expires_at.asc(), InventoryReservation.reservation_id.asc())
        .limit(batch_limit)
        .with_for_update(skip_locked=True)
    )
    if hospital_id is not None:
        stmt = stmt.where(InventoryReservation.hospital_id == hospital_id)

    expired_hdrs = db.scalars(stmt).all()
    if not expired_hdrs:
        return {"expired_reservations": 0, "released_items": 0}

    released_items_count = 0
    touched_hospitals: set[UUID] = set()
    for hdr in expired_hdrs:
        res_items = db.scalars(
            select(InventoryReservationItem)
            .where(
                InventoryReservationItem.reservation_id == hdr.reservation_id,
                InventoryReservationItem.status == "active",
            )
            .order_by(InventoryReservationItem.reservation_item_id.asc())
            .with_for_update()
        ).all()
        for ri in res_items:
            unconsumed = Decimal(ri.reserved_quantity) - Decimal(ri.consumed_quantity)
            if unconsumed > Decimal("0"):
                bal = db.scalar(
                    select(InventoryBalance)
                    .where(
                        InventoryBalance.hospital_id == hdr.hospital_id,
                        InventoryBalance.product_id == ri.product_id,
                        InventoryBalance.batch_id == ri.batch_id,
                        InventoryBalance.location_id == ri.location_id,
                    )
                    .with_for_update()
                )
                if bal is not None:
                    bal.reserved_quantity = max(Decimal("0"), Decimal(bal.reserved_quantity) - unconsumed)
                    bal.record_version += 1
            ri.status = "expired"
            released_items_count += 1
        hdr.status = "expired"
        touched_hospitals.add(hdr.hospital_id)
        record_audit_event(
            db,
            "inventory.reservation.expired",
            "success",
            hospital_id=hdr.hospital_id,
            actor_user_id=None,
            target_type="pharmacy_order",
            target_id=hdr.pharmacy_order_id,
            details={"reservation_id": str(hdr.reservation_id)},
            commit=False,
        )

    if commit:
        db.commit()
        for hid in touched_hospitals:
            _emit_inventory_ws_event(hid, "inventory.reservation_expired", {"expired_reservations": len(expired_hdrs)})
    return {"expired_reservations": len(expired_hdrs), "released_items": released_items_count}


def reserve_inventory_for_pharmacy_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    ttl_minutes: int = 120,
    min_shelf_life_days: int = 0,
    item_quantities: dict[UUID, Decimal] | None = None,
) -> dict[str, object]:
    """Transactionally reserve FEFO-eligible stock for a pharmacy order without reducing physical stock."""
    expire_stale_reservations(db, hospital_id=hospital_id, commit=False)
    order = db.scalar(
        select(PharmacyOrder)
        .where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.pharmacy_order_id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail={"code": "PHARMACY_ORDER_NOT_FOUND", "message": "Pharmacy order not found."})
    if order.fulfillment_status in {"cancelled", "superseded", "dispensed", "closed_external", "expired"}:
        raise HTTPException(status_code=409, detail={"code": "ORDER_NOT_ELIGIBLE", "message": f"Cannot reserve stock for order in status '{order.fulfillment_status}'."})

    order_items = db.scalars(
        select(PharmacyOrderItem)
        .where(PharmacyOrderItem.pharmacy_order_id == order.pharmacy_order_id)
        .order_by(PharmacyOrderItem.pharmacy_order_item_id.asc())
        .with_for_update()
    ).all()

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ttl_minutes)
    created_reservations: list[dict[str, object]] = []

    for oi in order_items:
        if oi.fulfillment_status in {"dispensed", "cancelled", "superseded"}:
            continue
        if oi.prescribed_quantity is None:
            continue
        auth_rem = Decimal(oi.prescribed_quantity) - Decimal(oi.supplied_quantity or 0)
        if auth_rem <= Decimal("0"):
            continue
        desired = item_quantities.get(oi.pharmacy_order_item_id, auth_rem) if item_quantities else auth_rem
        if desired <= Decimal("0"):
            continue
        if desired > auth_rem:
            raise HTTPException(status_code=422, detail={"code": "EXCEEDS_PRESCRIPTION_AUTH", "message": f"Requested reservation exceeds remaining prescription authorization for {oi.medication_name}."})

        # Check existing active reservation for this order item (idempotent against duplicate reserve)
        existing_res_items = db.scalars(
            select(InventoryReservationItem)
            .where(
                InventoryReservationItem.hospital_id == hospital_id,
                InventoryReservationItem.pharmacy_order_item_id == oi.pharmacy_order_item_id,
                InventoryReservationItem.status == "active",
            )
            .with_for_update()
        ).all()
        already_reserved = sum((Decimal(ri.reserved_quantity) - Decimal(ri.consumed_quantity)) for ri in existing_res_items)
        need_more = desired - already_reserved
        if need_more <= Decimal("0"):
            created_reservations.append(
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "reserved_quantity": str(already_reserved),
                    "allocations": [
                        {
                            "reservation_item_id": str(ri.reservation_item_id),
                            "batch_id": str(ri.batch_id),
                            "location_id": str(ri.location_id),
                            "reserved_quantity": str(Decimal(ri.reserved_quantity) - Decimal(ri.consumed_quantity)),
                        }
                        for ri in existing_res_items
                    ],
                }
            )
            continue

        prod = resolve_product_for_order_item(db, hospital_id=hospital_id, order_item=oi)
        if prod is None:
            raise HTTPException(
                status_code=422,
                detail={"code": "UNMAPPED_INVENTORY_PRODUCT", "message": f"No verified inventory product is mapped to '{oi.medication_name}'."},
            )

        allocs = select_fefo_allocations(
            db,
            hospital_id=hospital_id,
            product_id=prod.product_id,
            required_quantity=need_more,
            min_shelf_life_days=min_shelf_life_days,
            lock_for_update=True,
        )
        total_alloc = sum((Decimal(a["quantity"]) for a in allocs), Decimal("0"))
        if total_alloc < need_more:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "INSUFFICIENT_ELIGIBLE_STOCK",
                    "message": f"Insufficient eligible stock for '{oi.medication_name}': needed {need_more}, available {total_alloc}.",
                },
            )

        res_hdr = InventoryReservation(
            hospital_id=hospital_id,
            pharmacy_order_id=order.pharmacy_order_id,
            prescription_version_id=order.prescription_version_id,
            pharmacy_order_item_id=oi.pharmacy_order_item_id,
            status="active",
            expires_at=expires_at,
            created_by_user_id=actor_user_id,
        )
        db.add(res_hdr)
        db.flush()

        alloc_out = []
        for a in allocs:
            bal: InventoryBalance = a["balance"]  # type: ignore[assignment]
            batch: InventoryBatch = a["batch"]  # type: ignore[assignment]
            loc: InventoryLocation = a["location"]  # type: ignore[assignment]
            q: Decimal = a["quantity"]  # type: ignore[assignment]

            bal.reserved_quantity = Decimal(bal.reserved_quantity) + q
            bal.record_version += 1
            ri = InventoryReservationItem(
                hospital_id=hospital_id,
                reservation_id=res_hdr.reservation_id,
                pharmacy_order_item_id=oi.pharmacy_order_item_id,
                product_id=prod.product_id,
                batch_id=batch.batch_id,
                location_id=loc.location_id,
                reserved_quantity=q,
                consumed_quantity=Decimal("0"),
                unit=oi.quantity_unit or prod.dispensing_unit,
                status="active",
            )
            db.add(ri)
            db.flush()
            alloc_out.append(
                {
                    "reservation_item_id": str(ri.reservation_item_id),
                    "batch_id": str(batch.batch_id),
                    "batch_number": batch.batch_number,
                    "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                    "location_id": str(loc.location_id),
                    "location_code": loc.code,
                    "reserved_quantity": str(q),
                }
            )
        created_reservations.append(
            {
                "reservation_id": str(res_hdr.reservation_id),
                "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                "reserved_quantity": str(desired),
                "allocations": alloc_out,
            }
        )

    record_audit_event(
        db,
        "inventory.stock.reserved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="pharmacy_order",
        target_id=order.pharmacy_order_id,
        details={"item_count": len(created_reservations)},
        commit=False,
    )
    db.commit()
    _emit_inventory_ws_event(hospital_id, "inventory.stock_reserved", {"pharmacy_order_id": str(order.pharmacy_order_id)})
    return {"pharmacy_order_id": str(order.pharmacy_order_id), "reservations": created_reservations}


def renew_reservation_for_pharmacy_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID,
    ttl_minutes: int = 120,
    min_shelf_life_days: int = 0,
) -> dict[str, object]:
    """Extend active reservation TTL or re-reserve unconsumed order balances if expired."""
    expire_stale_reservations(db, hospital_id=hospital_id, commit=False)
    now = datetime.now(timezone.utc)
    new_exp = now + timedelta(minutes=ttl_minutes)
    active_hdrs = db.scalars(
        select(InventoryReservation)
        .where(
            InventoryReservation.hospital_id == hospital_id,
            InventoryReservation.pharmacy_order_id == order_id,
            InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
        )
        .with_for_update()
    ).all()
    if active_hdrs:
        for hdr in active_hdrs:
            hdr.expires_at = new_exp
        record_audit_event(
            db,
            "inventory.reservation.renewed",
            "success",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="pharmacy_order",
            target_id=order_id,
            details={"expires_at": new_exp.isoformat()},
            commit=False,
        )
        db.commit()
        _emit_inventory_ws_event(hospital_id, "inventory.reservation_renewed", {"pharmacy_order_id": str(order_id)})
        return {"pharmacy_order_id": str(order_id), "renewed": len(active_hdrs), "expires_at": new_exp.isoformat()}
    return reserve_inventory_for_pharmacy_order(
        db,
        hospital_id=hospital_id,
        order_id=order_id,
        actor_user_id=actor_user_id,
        ttl_minutes=ttl_minutes,
        min_shelf_life_days=min_shelf_life_days,
    )


def release_reservations_for_order(
    db: Session,
    *,
    hospital_id: UUID,
    order_id: UUID,
    actor_user_id: UUID | None,
    release_reason: str = "order_released",
    commit: bool = True,
) -> int:
    """Release unused active reservations back to available stock without altering physical stock."""
    res_items = db.scalars(
        select(InventoryReservationItem)
        .join(InventoryReservation, InventoryReservation.reservation_id == InventoryReservationItem.reservation_id)
        .where(
            InventoryReservation.hospital_id == hospital_id,
            InventoryReservation.pharmacy_order_id == order_id,
            InventoryReservationItem.status == "active",
        )
        .with_for_update()
    ).all()

    released_count = 0
    for ri in res_items:
        unconsumed = Decimal(ri.reserved_quantity) - Decimal(ri.consumed_quantity)
        if unconsumed > Decimal("0"):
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
            if bal is not None:
                bal.reserved_quantity = max(Decimal("0"), Decimal(bal.reserved_quantity) - unconsumed)
                bal.record_version += 1
        ri.status = "released"
        released_count += 1

    res_hdrs = db.scalars(
        select(InventoryReservation)
        .where(
            InventoryReservation.hospital_id == hospital_id,
            InventoryReservation.pharmacy_order_id == order_id,
            InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
        )
        .with_for_update()
    ).all()
    for hdr in res_hdrs:
        hdr.status = "released"

    if released_count > 0:
        record_audit_event(
            db,
            "inventory.reservation.released",
            "success",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="pharmacy_order",
            target_id=order_id,
            details={"released_items": released_count, "reason": release_reason},
            commit=False,
        )
    if commit:
        db.commit()
        if released_count > 0:
            _emit_inventory_ws_event(hospital_id, "inventory.reservation_released", {"pharmacy_order_id": str(order_id)})
    return released_count


def evaluate_product_and_expiry_alerts(
    db: Session,
    *,
    hospital_id: UUID,
    product_id: UUID | None = None,
) -> list[dict[str, object]]:
    """Deterministically evaluate low-stock and expiry alerts, resolving cleared ones and avoiding duplicates."""
    today = _hospital_today(db, hospital_id)
    prods = db.scalars(
        select(InventoryProduct).where(
            InventoryProduct.hospital_id == hospital_id,
            InventoryProduct.is_active.is_(True),
            *( [InventoryProduct.product_id == product_id] if product_id else [] ),
        )
    ).all()

    now = datetime.now(timezone.utc)
    for prod in prods:
        summary = get_product_stock_summary(db, hospital_id=hospital_id, product_id=prod.product_id)
        avail = Decimal(str(summary["available_quantity"]))
        desired_type: str | None = None
        if avail <= Decimal("0"):
            desired_type = "out_of_stock"
        elif prod.reorder_threshold > Decimal("0") and avail <= (prod.reorder_threshold / Decimal("2")):
            desired_type = "critical_stock"
        elif prod.reorder_threshold > Decimal("0") and avail <= prod.reorder_threshold:
            desired_type = "low_stock"

        open_stock_alerts = db.scalars(
            select(InventoryAlert).where(
                InventoryAlert.hospital_id == hospital_id,
                InventoryAlert.product_id == prod.product_id,
                InventoryAlert.alert_type.in_(["low_stock", "critical_stock", "out_of_stock"]),
                InventoryAlert.status.in_(["open", "acknowledged"]),
            )
        ).all()
        already_open = False
        for al in open_stock_alerts:
            if al.alert_type == desired_type:
                already_open = True
            else:
                al.status = "resolved"
                al.resolved_at = now
        if desired_type and not already_open:
            db.add(
                InventoryAlert(
                    hospital_id=hospital_id,
                    product_id=prod.product_id,
                    alert_type=desired_type,
                    status="open",
                    message=f"{prod.product_name} ({prod.sku}) is {desired_type.replace('_', ' ')}: {avail} {prod.base_unit} available.",
                )
            )

    # Expiry alerts
    batches = db.scalars(
        select(InventoryBatch).where(
            InventoryBatch.hospital_id == hospital_id,
            InventoryBatch.status == "available",
            InventoryBatch.expiry_date.is_not(None),
        )
    ).all()
    for b in batches:
        assert b.expiry_date is not None
        days_left = (b.expiry_date - today).days
        exp_type: str | None = None
        if days_left <= 0:
            exp_type = "expired"
        elif days_left <= 7:
            exp_type = "expiring_7d"
        elif days_left <= 30:
            exp_type = "expiring_30d"
        elif days_left <= 60:
            exp_type = "expiring_60d"
        elif days_left <= 90:
            exp_type = "expiring_90d"
        if exp_type is None:
            continue
        exists = db.scalar(
            select(InventoryAlert.alert_id).where(
                InventoryAlert.hospital_id == hospital_id,
                InventoryAlert.batch_id == b.batch_id,
                InventoryAlert.alert_type == exp_type,
                InventoryAlert.status.in_(["open", "acknowledged"]),
            )
        )
        if exists is None:
            db.add(
                InventoryAlert(
                    hospital_id=hospital_id,
                    product_id=b.product_id,
                    batch_id=b.batch_id,
                    alert_type=exp_type,
                    status="open",
                    message=f"Batch {b.batch_number} expires on {b.expiry_date.isoformat()} ({exp_type.replace('_', ' ')}).",
                )
            )
    db.flush()
    active = db.scalars(
        select(InventoryAlert)
        .where(InventoryAlert.hospital_id == hospital_id, InventoryAlert.status.in_(["open", "acknowledged"]))
        .order_by(InventoryAlert.created_at.desc())
    ).all()
    return [
        {
            "alert_id": str(a.alert_id),
            "product_id": str(a.product_id) if a.product_id else None,
            "batch_id": str(a.batch_id) if a.batch_id else None,
            "alert_type": a.alert_type,
            "status": a.status,
            "message": a.message,
            "created_at": a.created_at.isoformat(),
        }
        for a in active
    ]


def verify_ledger_reconciliation(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    """Verify bi-directional ledger consistency: balances vs movements, orphan movements, reservations, and dispense allocations."""
    from app.models import DispenseBatchAllocation

    balances = db.scalars(
        select(InventoryBalance).where(InventoryBalance.hospital_id == hospital_id)
    ).all()
    discrepancies: list[dict[str, object]] = []
    seen_keys: set[tuple[UUID, UUID, UUID]] = set()

    for bal in balances:
        seen_keys.add((bal.product_id, bal.batch_id, bal.location_id))
        mov_sum = db.scalar(
            select(func.coalesce(func.sum(InventoryMovement.signed_quantity), 0)).where(
                InventoryMovement.hospital_id == hospital_id,
                InventoryMovement.product_id == bal.product_id,
                InventoryMovement.batch_id == bal.batch_id,
                InventoryMovement.location_id == bal.location_id,
            )
        )
        ledger_qty = Decimal(str(mov_sum or 0))
        phys_qty = Decimal(bal.physical_quantity)
        if ledger_qty != phys_qty:
            discrepancies.append(
                {
                    "type": "physical_vs_ledger_mismatch",
                    "product_id": str(bal.product_id),
                    "batch_id": str(bal.batch_id),
                    "location_id": str(bal.location_id),
                    "physical_quantity": str(phys_qty),
                    "ledger_quantity": str(ledger_qty),
                }
            )

        res_sum = db.scalar(
            select(func.coalesce(func.sum(InventoryReservationItem.reserved_quantity - InventoryReservationItem.consumed_quantity), 0)).where(
                InventoryReservationItem.hospital_id == hospital_id,
                InventoryReservationItem.product_id == bal.product_id,
                InventoryReservationItem.batch_id == bal.batch_id,
                InventoryReservationItem.location_id == bal.location_id,
                InventoryReservationItem.status == "active",
            )
        )
        active_res_qty = Decimal(str(res_sum or 0))
        bal_res_qty = Decimal(bal.reserved_quantity)
        if active_res_qty != bal_res_qty:
            discrepancies.append(
                {
                    "type": "reserved_vs_active_reservations_mismatch",
                    "product_id": str(bal.product_id),
                    "batch_id": str(bal.batch_id),
                    "location_id": str(bal.location_id),
                    "balance_reserved": str(bal_res_qty),
                    "active_reservations": str(active_res_qty),
                }
            )

    # Check orphan movements without a balance row
    mov_groups = db.execute(
        select(
            InventoryMovement.product_id,
            InventoryMovement.batch_id,
            InventoryMovement.location_id,
            func.coalesce(func.sum(InventoryMovement.signed_quantity), 0),
        )
        .where(InventoryMovement.hospital_id == hospital_id)
        .group_by(InventoryMovement.product_id, InventoryMovement.batch_id, InventoryMovement.location_id)
    ).all()
    for pid, bid, lid, net_qty in mov_groups:
        if (pid, bid, lid) not in seen_keys and Decimal(str(net_qty or 0)) != Decimal("0"):
            discrepancies.append(
                {
                    "type": "orphan_movement_without_balance",
                    "product_id": str(pid),
                    "batch_id": str(bid),
                    "location_id": str(lid),
                    "ledger_quantity": str(Decimal(str(net_qty))),
                }
            )

    # Check total DispenseBatchAllocation vs total dispensing movements
    alloc_sum = Decimal(
        str(
            db.scalar(
                select(func.coalesce(func.sum(DispenseBatchAllocation.allocated_quantity), 0)).where(
                    DispenseBatchAllocation.hospital_id == hospital_id
                )
            )
            or 0
        )
    )
    disp_mov_sum = abs(
        Decimal(
            str(
                db.scalar(
                    select(func.coalesce(func.sum(InventoryMovement.signed_quantity), 0)).where(
                        InventoryMovement.hospital_id == hospital_id,
                        InventoryMovement.movement_type == "dispensing",
                    )
                )
                or 0
            )
        )
    )
    if alloc_sum != disp_mov_sum:
        discrepancies.append(
            {
                "type": "dispense_allocation_vs_movement_mismatch",
                "allocated_quantity": str(alloc_sum),
                "dispensing_movement_quantity": str(disp_mov_sum),
            }
        )

    return {
        "hospital_id": str(hospital_id),
        "balances_checked": len(balances),
        "consistent": len(discrepancies) == 0,
        "discrepancies": discrepancies,
    }


def get_inventory_dashboard(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    cfg = get_or_create_inventory_config(db, hospital_id)
    products = list_inventory_products(db, hospital_id=hospital_id)
    alerts = evaluate_product_and_expiry_alerts(db, hospital_id=hospital_id)
    today = _hospital_today(db, hospital_id)
    batches = db.scalars(select(InventoryBatch).where(InventoryBatch.hospital_id == hospital_id)).all()
    open_res = db.scalar(
        select(func.count(InventoryReservation.reservation_id)).where(
            InventoryReservation.hospital_id == hospital_id,
            InventoryReservation.status.in_(["active", "picked", "partially_consumed"]),
        )
    ) or 0
    recent_movements = db.scalars(
        select(InventoryMovement)
        .where(InventoryMovement.hospital_id == hospital_id)
        .order_by(InventoryMovement.created_at.desc())
        .limit(20)
    ).all()
    db.commit()

    return {
        "inventory_enabled": cfg.inventory_enabled,
        "enforce_strict_mapping": cfg.enforce_strict_mapping,
        "stats": {
            "active_products": sum(1 for p in products if p["is_active"]),
            "available_products": sum(1 for p in products if Decimal(str(p["available_quantity"])) > Decimal("0")),
            "out_of_stock_products": sum(1 for p in products if p["stock_status"] == "out_of_stock"),
            "low_stock_products": sum(1 for p in products if p["stock_status"] == "low_stock"),
            "critical_stock_products": sum(1 for p in products if p["stock_status"] == "critical_stock"),
            "active_batches": sum(1 for b in batches if b.status == "available"),
            "expiring_30d_batches": sum(
                1 for b in batches if b.status == "available" and b.expiry_date is not None and 0 < (b.expiry_date - today).days <= 30
            ),
            "quarantined_batches": sum(1 for b in batches if b.status == "quarantined"),
            "recalled_batches": sum(1 for b in batches if b.status == "recalled"),
            "open_reservations": int(open_res),
            "open_alerts": len(alerts),
        },
        "alerts": alerts[:25],
        "products": products[:50],
        "recent_movements": [
            {
                "movement_id": str(m.movement_id),
                "product_id": str(m.product_id),
                "batch_id": str(m.batch_id),
                "location_id": str(m.location_id),
                "movement_type": m.movement_type,
                "signed_quantity": str(m.signed_quantity),
                "base_unit": m.base_unit,
                "reference_type": m.reference_type,
                "created_at": m.created_at.isoformat(),
            }
            for m in recent_movements
        ],
    }
