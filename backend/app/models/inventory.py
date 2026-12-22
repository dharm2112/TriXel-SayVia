"""Phase 6 models: hospital pharmacy inventory, batches, ledger, reservations, suppliers, procurement, counts, transfers, recalls, and alerts."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class HospitalInventoryConfig(Base):
    __tablename__ = "hospital_inventory_configs"

    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        primary_key=True,
    )
    inventory_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enforce_strict_mapping: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    require_barcode_on_dispense: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_reservation_ttl_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    min_shelf_life_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("staff_users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InventoryLocation(Base):
    __tablename__ = "inventory_locations"
    __table_args__ = (
        UniqueConstraint("hospital_id", "code", name="uq_inv_locations_hospital_code"),
        CheckConstraint(
            "location_type IN ('central_store', 'main_pharmacy', 'satellite_pharmacy', 'quarantine', 'disposal', 'in_transit')",
            name="ck_inv_locations_type",
        ),
        Index("ix_inv_locations_hospital", "hospital_id", "is_active"),
    )

    location_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    location_type: Mapped[str] = mapped_column(String(32), nullable=False, default="main_pharmacy")
    rack_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    shelf_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    is_dispensable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InventorySupplier(Base):
    __tablename__ = "inventory_suppliers"
    __table_args__ = (
        UniqueConstraint("hospital_id", "supplier_code", name="uq_inv_suppliers_code"),
        CheckConstraint(
            "verification_status IN ('pending', 'verified', 'suspended')",
            name="ck_inv_suppliers_verification",
        ),
        Index("ix_inv_suppliers_hospital", "hospital_id", "is_active"),
    )

    supplier_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    supplier_code: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(160), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    registration_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="verified")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InventoryProduct(Base):
    __tablename__ = "inventory_products"
    __table_args__ = (
        UniqueConstraint("hospital_id", "sku", name="uq_inv_products_sku"),
        UniqueConstraint("hospital_id", "barcode", name="uq_inv_products_barcode"),
        CheckConstraint("pack_size > 0", name="ck_inv_products_pack_size"),
        CheckConstraint("unit_conversion_factor > 0", name="ck_inv_products_conv"),
        CheckConstraint("reorder_threshold >= 0", name="ck_inv_products_reorder_thresh"),
        CheckConstraint("reorder_quantity >= 0", name="ck_inv_products_reorder_qty"),
        Index("ix_inv_products_hospital_catalog", "hospital_id", "medication_catalog_id"),
        Index("ix_inv_products_hospital_active", "hospital_id", "is_active"),
    )

    product_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    medication_catalog_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"),
        nullable=True,
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    generic_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    formulation: Mapped[str] = mapped_column(String(64), nullable=False, default="tablet")
    strength: Mapped[str | None] = mapped_column(String(48), nullable=True)
    strength_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    barcode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pack_size: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("1"))
    base_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="tablets")
    dispensing_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="tablets")
    unit_conversion_factor: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("1"))
    storage_instructions: Mapped[str | None] = mapped_column(String(240), nullable=True)
    requires_batch_tracking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_expiry_tracking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reorder_threshold: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("20"))
    reorder_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("100"))
    preferred_supplier_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("inventory_suppliers.supplier_id", ondelete="SET NULL"),
        nullable=True,
    )
    mapping_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InventoryBatch(Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("hospital_id", "product_id", "batch_number", name="uq_inv_batches_prod_lot"),
        CheckConstraint(
            "status IN ('pending_inspection', 'available', 'quarantined', 'recalled', 'expired', 'damaged', 'depleted', 'returned', 'disposed')",
            name="ck_inv_batches_status",
        ),
        Index("ix_inv_batches_fefo", "hospital_id", "product_id", "status", "expiry_date", "received_at"),
        Index("ix_inv_batches_barcode", "hospital_id", "barcode"),
    )

    batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    supplier_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_suppliers.supplier_id", ondelete="SET NULL"), nullable=True)
    batch_number: Mapped[str] = mapped_column(String(80), nullable=False)
    barcode: Mapped[str | None] = mapped_column(String(96), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    manufacturing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="available")
    goods_receipt_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    recall_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    recalled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recalled_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InventoryBalance(Base):
    __tablename__ = "inventory_balances"
    __table_args__ = (
        UniqueConstraint("hospital_id", "product_id", "batch_id", "location_id", name="uq_inv_balances_key"),
        CheckConstraint("physical_quantity >= 0", name="ck_inv_bal_phys_nonneg"),
        CheckConstraint("reserved_quantity >= 0", name="ck_inv_bal_res_nonneg"),
        CheckConstraint("quarantined_quantity >= 0", name="ck_inv_bal_quar_nonneg"),
        CheckConstraint("damaged_quantity >= 0", name="ck_inv_bal_dmg_nonneg"),
        CheckConstraint("in_transit_quantity >= 0", name="ck_inv_bal_transit_nonneg"),
        CheckConstraint("reserved_quantity <= physical_quantity", name="ck_inv_bal_res_le_phys"),
        Index("ix_inv_balances_product_loc", "hospital_id", "product_id", "location_id"),
    )

    balance_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    physical_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    reserved_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    quarantined_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    damaged_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    in_transit_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ("
            "'opening_balance', 'goods_receipt', 'transfer_out', 'transfer_in', 'dispensing', "
            "'adjustment_increase', 'adjustment_decrease', 'supplier_return', 'damage', "
            "'expiry_write_off', 'recall_quarantine', 'quarantine_move', 'disposal', 'correction'"
            ")",
            name="ck_inv_movements_type",
        ),
        Index("ix_inv_movements_hospital_prod", "hospital_id", "product_id", "created_at"),
        Index("ix_inv_movements_ref", "hospital_id", "reference_type", "reference_id"),
    )

    movement_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(36), nullable=False)
    signed_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    base_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(48), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    related_movement_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InventoryReservation(Base):
    __tablename__ = "inventory_reservations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'picked', 'partially_consumed', 'consumed', 'released', 'expired', 'cancelled')",
            name="ck_inv_reservations_status",
        ),
        Index("ix_inv_reservations_order", "hospital_id", "pharmacy_order_id", "status"),
    )

    reservation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False)
    prescription_version_id: Mapped[UUID] = mapped_column(ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False)
    pharmacy_order_item_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InventoryReservationItem(Base):
    __tablename__ = "inventory_reservation_items"
    __table_args__ = (
        CheckConstraint("reserved_quantity > 0", name="ck_inv_res_item_qty_pos"),
        CheckConstraint("consumed_quantity >= 0", name="ck_inv_res_item_cons_nonneg"),
        CheckConstraint("consumed_quantity <= reserved_quantity", name="ck_inv_res_item_cons_le_res"),
        CheckConstraint("status IN ('active', 'consumed', 'released', 'expired')", name="ck_inv_res_item_status"),
        Index("ix_inv_res_items_order_item", "pharmacy_order_item_id", "status"),
    )

    reservation_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    reservation_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_reservations.reservation_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_item_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    reserved_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    consumed_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    is_physically_picked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class DispenseBatchAllocation(Base):
    __tablename__ = "dispense_batch_allocations"
    __table_args__ = (
        CheckConstraint("allocated_quantity > 0", name="ck_disp_alloc_qty_pos"),
        Index("ix_disp_alloc_item", "dispense_item_id"),
        Index("ix_disp_alloc_batch", "hospital_id", "batch_id"),
    )

    allocation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    dispense_item_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_dispense_items.dispense_item_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    reservation_item_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_reservation_items.reservation_item_id", ondelete="SET NULL"), nullable=True)
    allocated_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PurchaseOrder(Base):
    __tablename__ = "inventory_purchase_orders"
    __table_args__ = (
        UniqueConstraint("hospital_id", "po_reference", name="uq_inv_po_ref"),
        CheckConstraint(
            "status IN ('draft', 'submitted', 'awaiting_approval', 'approved', 'partially_received', 'fully_received', 'cancelled', 'closed')",
            name="ck_inv_po_status",
        ),
        Index("ix_inv_po_hospital_status", "hospital_id", "status", "created_at"),
    )

    po_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_suppliers.supplier_id", ondelete="RESTRICT"), nullable=False)
    po_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    expected_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PurchaseOrderItem(Base):
    __tablename__ = "inventory_purchase_order_items"
    __table_args__ = (
        CheckConstraint("ordered_quantity > 0", name="ck_inv_po_item_ord_pos"),
        CheckConstraint("received_quantity >= 0", name="ck_inv_po_item_rec_nonneg"),
        Index("ix_inv_po_items_po", "po_id"),
    )

    po_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    po_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_purchase_orders.po_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    ordered_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    purchase_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    pack_conversion_factor: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("1"))
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)


class GoodsReceipt(Base):
    __tablename__ = "inventory_goods_receipts"
    __table_args__ = (
        UniqueConstraint("hospital_id", "receipt_reference", name="uq_inv_gr_ref"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_inv_gr_idem"),
        Index("ix_inv_gr_po", "hospital_id", "po_id"),
    )

    receipt_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    po_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_purchase_orders.po_id", ondelete="RESTRICT"), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_suppliers.supplier_id", ondelete="RESTRICT"), nullable=False)
    receipt_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class GoodsReceiptItem(Base):
    __tablename__ = "inventory_goods_receipt_items"
    __table_args__ = (
        CheckConstraint("delivered_quantity > 0", name="ck_inv_gri_del_pos"),
        CheckConstraint("accepted_quantity >= 0", name="ck_inv_gri_acc_nonneg"),
        CheckConstraint("rejected_quantity >= 0", name="ck_inv_gri_rej_nonneg"),
        CheckConstraint("quarantined_quantity >= 0", name="ck_inv_gri_quar_nonneg"),
        Index("ix_inv_gri_receipt", "receipt_id"),
    )

    receipt_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    receipt_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_goods_receipts.receipt_id", ondelete="CASCADE"), nullable=False)
    po_item_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_purchase_order_items.po_item_id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="SET NULL"), nullable=True)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    batch_number: Mapped[str] = mapped_column(String(80), nullable=False)
    manufacturing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivered_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    accepted_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    rejected_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    quarantined_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False, default=Decimal("0"))
    unit: Mapped[str] = mapped_column(String(32), nullable=False)


class InventoryAdjustment(Base):
    __tablename__ = "inventory_adjustments"
    __table_args__ = (
        CheckConstraint(
            "category IN ('count_discrepancy', 'damaged_stock', 'expired_stock', 'goods_receipt_correction', 'manufacturer_correction', 'authorized_write_off', 'supplier_return', 'patient_return_quarantine', 'other')",
            name="ck_inv_adj_category",
        ),
        CheckConstraint("status IN ('pending_approval', 'approved', 'rejected')", name="ck_inv_adj_status"),
        Index("ix_inv_adj_hospital_status", "hospital_id", "status", "created_at"),
    )

    adjustment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    signed_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_approval")
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    movement_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_movements.movement_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InventoryStockCount(Base):
    __tablename__ = "inventory_stock_counts"
    __table_args__ = (
        UniqueConstraint("hospital_id", "count_reference", name="uq_inv_count_ref"),
        CheckConstraint("scope_type IN ('full', 'product', 'location', 'batch')", name="ck_inv_count_scope"),
        CheckConstraint("status IN ('open', 'review', 'closed')", name="ck_inv_count_status"),
        Index("ix_inv_count_hospital", "hospital_id", "status", "created_at"),
    )

    count_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    count_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(24), nullable=False)
    location_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    closed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InventoryStockCountItem(Base):
    __tablename__ = "inventory_stock_count_items"
    __table_args__ = (
        Index("ix_inv_count_items_count", "count_id"),
    )

    count_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    count_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_stock_counts.count_id", ondelete="CASCADE"), nullable=False)
    balance_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_balances.balance_id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    expected_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    baseline_balance_version: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    discrepancy_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    adjustment_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_adjustments.adjustment_id", ondelete="SET NULL"), nullable=True)


class InventoryTransfer(Base):
    __tablename__ = "inventory_transfers"
    __table_args__ = (
        UniqueConstraint("hospital_id", "transfer_reference", name="uq_inv_transfer_ref"),
        CheckConstraint("quantity > 0", name="ck_inv_transfer_qty_pos"),
        CheckConstraint(
            "status IN ('draft', 'approved', 'in_transit', 'received', 'cancelled', 'discrepancy')",
            name="ck_inv_transfer_status",
        ),
        Index("ix_inv_transfer_hospital", "hospital_id", "status", "created_at"),
    )

    transfer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    transfer_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    source_location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    destination_location_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    initiated_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    received_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InventoryRecall(Base):
    __tablename__ = "inventory_recalls"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'resolved')", name="ck_inv_recalls_status"),
        Index("ix_inv_recalls_batch", "hospital_id", "batch_id", "status"),
    )

    recall_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    issued_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class InventoryAlert(Base):
    __tablename__ = "inventory_alerts"
    __table_args__ = (
        CheckConstraint(
            "alert_type IN ('low_stock', 'critical_stock', 'out_of_stock', 'expiring_90d', 'expiring_60d', 'expiring_30d', 'expiring_7d', 'expired', 'recall', 'quarantine')",
            name="ck_inv_alerts_type",
        ),
        CheckConstraint("status IN ('open', 'acknowledged', 'resolved')", name="ck_inv_alerts_status"),
        Index("ix_inv_alerts_hospital_open", "hospital_id", "status", "alert_type"),
    )

    alert_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="CASCADE"), nullable=True)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="CASCADE"), nullable=True)
    location_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_locations.location_id", ondelete="CASCADE"), nullable=True)
    alert_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    message: Mapped[str] = mapped_column(String(400), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
