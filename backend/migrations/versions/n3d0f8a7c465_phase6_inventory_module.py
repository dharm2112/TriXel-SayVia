"""phase6_inventory_module

Revision ID: n3d0f8a7c465
Revises: m2c9e7f6b354
Create Date: 2026-12-22 14:15:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "n3d0f8a7c465"
down_revision = "m2c9e7f6b354"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("hospital_memberships") as batch_op:
        batch_op.drop_constraint("ck_hospital_memberships_role", type_="check")
        batch_op.create_check_constraint(
            "ck_hospital_memberships_role",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'pharmacist', 'inventory_manager', 'emergency_staff')",
        )

    op.create_table(
        "hospital_inventory_configs",
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("inventory_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("enforce_strict_mapping", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("default_reservation_ttl_minutes", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("min_shelf_life_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "inventory_locations",
        sa.Column("location_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("location_type", sa.String(32), nullable=False, server_default="main_pharmacy"),
        sa.Column("rack_code", sa.String(48), nullable=True),
        sa.Column("shelf_code", sa.String(48), nullable=True),
        sa.Column("is_dispensable", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "code", name="uq_inv_locations_hospital_code"),
        sa.CheckConstraint(
            "location_type IN ('central_store', 'main_pharmacy', 'satellite_pharmacy', 'quarantine', 'disposal', 'in_transit')",
            name="ck_inv_locations_type",
        ),
    )
    op.create_index("ix_inv_locations_hospital", "inventory_locations", ["hospital_id", "is_active"])

    op.create_table(
        "inventory_suppliers",
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier_code", sa.String(48), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("contact_person", sa.String(160), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("registration_number", sa.String(120), nullable=True),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="verified"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "supplier_code", name="uq_inv_suppliers_code"),
        sa.CheckConstraint("verification_status IN ('pending', 'verified', 'suspended')", name="ck_inv_suppliers_verification"),
    )
    op.create_index("ix_inv_suppliers_hospital", "inventory_suppliers", ["hospital_id", "is_active"])

    op.create_table(
        "inventory_products",
        sa.Column("product_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("medication_catalog_id", sa.Uuid(as_uuid=True), sa.ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"), nullable=True),
        sa.Column("sku", sa.String(64), nullable=False),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("generic_name", sa.String(200), nullable=True),
        sa.Column("brand_name", sa.String(200), nullable=True),
        sa.Column("formulation", sa.String(64), nullable=False, server_default="tablet"),
        sa.Column("strength", sa.String(48), nullable=True),
        sa.Column("strength_unit", sa.String(32), nullable=True),
        sa.Column("manufacturer", sa.String(200), nullable=True),
        sa.Column("barcode", sa.String(64), nullable=True),
        sa.Column("pack_size", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("base_unit", sa.String(32), nullable=False, server_default="tablets"),
        sa.Column("dispensing_unit", sa.String(32), nullable=False, server_default="tablets"),
        sa.Column("unit_conversion_factor", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("storage_instructions", sa.String(240), nullable=True),
        sa.Column("requires_batch_tracking", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("requires_expiry_tracking", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("reorder_threshold", sa.Numeric(14, 4), nullable=False, server_default="20"),
        sa.Column("reorder_quantity", sa.Numeric(14, 4), nullable=False, server_default="100"),
        sa.Column("preferred_supplier_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_suppliers.supplier_id", ondelete="SET NULL"), nullable=True),
        sa.Column("mapping_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "sku", name="uq_inv_products_sku"),
        sa.UniqueConstraint("hospital_id", "barcode", name="uq_inv_products_barcode"),
        sa.CheckConstraint("pack_size > 0", name="ck_inv_products_pack_size"),
        sa.CheckConstraint("unit_conversion_factor > 0", name="ck_inv_products_conv"),
        sa.CheckConstraint("reorder_threshold >= 0", name="ck_inv_products_reorder_thresh"),
        sa.CheckConstraint("reorder_quantity >= 0", name="ck_inv_products_reorder_qty"),
    )
    op.create_index("ix_inv_products_hospital_catalog", "inventory_products", ["hospital_id", "medication_catalog_id"])
    op.create_index("ix_inv_products_hospital_active", "inventory_products", ["hospital_id", "is_active"])

    op.create_table(
        "inventory_batches",
        sa.Column("batch_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_suppliers.supplier_id", ondelete="SET NULL"), nullable=True),
        sa.Column("batch_number", sa.String(80), nullable=False),
        sa.Column("barcode", sa.String(96), nullable=True),
        sa.Column("manufacturer", sa.String(200), nullable=True),
        sa.Column("manufacturing_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(32), nullable=False, server_default="available"),
        sa.Column("goods_receipt_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("recall_reason", sa.String(400), nullable=True),
        sa.Column("recalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recalled_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "product_id", "batch_number", name="uq_inv_batches_prod_lot"),
        sa.CheckConstraint(
            "status IN ('pending_inspection', 'available', 'quarantined', 'recalled', 'expired', 'damaged', 'depleted', 'returned', 'disposed')",
            name="ck_inv_batches_status",
        ),
    )
    op.create_index("ix_inv_batches_fefo", "inventory_batches", ["hospital_id", "product_id", "status", "expiry_date", "received_at"])
    op.create_index("ix_inv_batches_barcode", "inventory_batches", ["hospital_id", "barcode"])

    op.create_table(
        "inventory_balances",
        sa.Column("balance_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("physical_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("reserved_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("quarantined_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("damaged_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("in_transit_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "product_id", "batch_id", "location_id", name="uq_inv_balances_key"),
        sa.CheckConstraint("physical_quantity >= 0", name="ck_inv_bal_phys_nonneg"),
        sa.CheckConstraint("reserved_quantity >= 0", name="ck_inv_bal_res_nonneg"),
        sa.CheckConstraint("quarantined_quantity >= 0", name="ck_inv_bal_quar_nonneg"),
        sa.CheckConstraint("damaged_quantity >= 0", name="ck_inv_bal_dmg_nonneg"),
        sa.CheckConstraint("in_transit_quantity >= 0", name="ck_inv_bal_transit_nonneg"),
        sa.CheckConstraint("reserved_quantity <= physical_quantity", name="ck_inv_bal_res_le_phys"),
    )
    op.create_index("ix_inv_balances_product_loc", "inventory_balances", ["hospital_id", "product_id", "location_id"])

    op.create_table(
        "inventory_movements",
        sa.Column("movement_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("movement_type", sa.String(36), nullable=False),
        sa.Column("signed_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("base_unit", sa.String(32), nullable=False),
        sa.Column("reference_type", sa.String(48), nullable=False),
        sa.Column("reference_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reason", sa.String(400), nullable=True),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("related_movement_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "movement_type IN ('opening_balance', 'goods_receipt', 'transfer_out', 'transfer_in', 'dispensing', 'adjustment_increase', 'adjustment_decrease', 'supplier_return', 'damage', 'expiry_write_off', 'recall_quarantine', 'quarantine_move', 'disposal', 'correction')",
            name="ck_inv_movements_type",
        ),
    )
    op.create_index("ix_inv_movements_hospital_prod", "inventory_movements", ["hospital_id", "product_id", "created_at"])
    op.create_index("ix_inv_movements_ref", "inventory_movements", ["hospital_id", "reference_type", "reference_id"])

    op.create_table(
        "inventory_reservations",
        sa.Column("reservation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("pharmacy_order_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('active', 'picked', 'partially_consumed', 'consumed', 'released', 'expired', 'cancelled')", name="ck_inv_reservations_status"),
    )
    op.create_index("ix_inv_reservations_order", "inventory_reservations", ["hospital_id", "pharmacy_order_id", "status"])

    op.create_table(
        "inventory_reservation_items",
        sa.Column("reservation_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("reservation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_reservations.reservation_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reserved_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("consumed_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("is_physically_picked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("reserved_quantity > 0", name="ck_inv_res_item_qty_pos"),
        sa.CheckConstraint("consumed_quantity >= 0", name="ck_inv_res_item_cons_nonneg"),
        sa.CheckConstraint("consumed_quantity <= reserved_quantity", name="ck_inv_res_item_cons_le_res"),
        sa.CheckConstraint("status IN ('active', 'consumed', 'released', 'expired')", name="ck_inv_res_item_status"),
    )
    op.create_index("ix_inv_res_items_order_item", "inventory_reservation_items", ["pharmacy_order_item_id", "status"])

    op.create_table(
        "dispense_batch_allocations",
        sa.Column("allocation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("dispense_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_dispense_items.dispense_item_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reservation_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_reservation_items.reservation_item_id", ondelete="SET NULL"), nullable=True),
        sa.Column("allocated_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("allocated_quantity > 0", name="ck_disp_alloc_qty_pos"),
    )
    op.create_index("ix_disp_alloc_item", "dispense_batch_allocations", ["dispense_item_id"])
    op.create_index("ix_disp_alloc_batch", "dispense_batch_allocations", ["hospital_id", "batch_id"])

    op.create_table(
        "inventory_purchase_orders",
        sa.Column("po_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_suppliers.supplier_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("po_reference", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "po_reference", name="uq_inv_po_ref"),
        sa.CheckConstraint("status IN ('draft', 'submitted', 'awaiting_approval', 'approved', 'partially_received', 'fully_received', 'cancelled', 'closed')", name="ck_inv_po_status"),
    )
    op.create_index("ix_inv_po_hospital_status", "inventory_purchase_orders", ["hospital_id", "status", "created_at"])

    op.create_table(
        "inventory_purchase_order_items",
        sa.Column("po_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("po_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_purchase_orders.po_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ordered_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("received_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("purchase_unit", sa.String(32), nullable=False),
        sa.Column("pack_conversion_factor", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("unit_cost", sa.Numeric(14, 4), nullable=True),
        sa.CheckConstraint("ordered_quantity > 0", name="ck_inv_po_item_ord_pos"),
        sa.CheckConstraint("received_quantity >= 0", name="ck_inv_po_item_rec_nonneg"),
    )
    op.create_index("ix_inv_po_items_po", "inventory_purchase_order_items", ["po_id"])

    op.create_table(
        "inventory_goods_receipts",
        sa.Column("receipt_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("po_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_purchase_orders.po_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supplier_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_suppliers.supplier_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("receipt_reference", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("received_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("hospital_id", "receipt_reference", name="uq_inv_gr_ref"),
        sa.UniqueConstraint("hospital_id", "idempotency_key", name="uq_inv_gr_idem"),
    )
    op.create_index("ix_inv_gr_po", "inventory_goods_receipts", ["hospital_id", "po_id"])

    op.create_table(
        "inventory_goods_receipt_items",
        sa.Column("receipt_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("receipt_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_goods_receipts.receipt_id", ondelete="CASCADE"), nullable=False),
        sa.Column("po_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_purchase_order_items.po_item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="SET NULL"), nullable=True),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_number", sa.String(80), nullable=False),
        sa.Column("manufacturing_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("delivered_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("accepted_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("rejected_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("quarantined_quantity", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.CheckConstraint("delivered_quantity > 0", name="ck_inv_gri_del_pos"),
        sa.CheckConstraint("accepted_quantity >= 0", name="ck_inv_gri_acc_nonneg"),
        sa.CheckConstraint("rejected_quantity >= 0", name="ck_inv_gri_rej_nonneg"),
        sa.CheckConstraint("quarantined_quantity >= 0", name="ck_inv_gri_quar_nonneg"),
    )
    op.create_index("ix_inv_gri_receipt", "inventory_goods_receipt_items", ["receipt_id"])

    op.create_table(
        "inventory_adjustments",
        sa.Column("adjustment_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column("signed_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(400), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending_approval"),
        sa.Column("requested_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("movement_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_movements.movement_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "category IN ('count_discrepancy', 'damaged_stock', 'expired_stock', 'goods_receipt_correction', 'manufacturer_correction', 'authorized_write_off', 'supplier_return', 'patient_return_quarantine', 'other')",
            name="ck_inv_adj_category",
        ),
        sa.CheckConstraint("status IN ('pending_approval', 'approved', 'rejected')", name="ck_inv_adj_status"),
    )
    op.create_index("ix_inv_adj_hospital_status", "inventory_adjustments", ["hospital_id", "status", "created_at"])

    op.create_table(
        "inventory_stock_counts",
        sa.Column("count_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("count_reference", sa.String(32), nullable=False),
        sa.Column("scope_type", sa.String(24), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("closed_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "count_reference", name="uq_inv_count_ref"),
        sa.CheckConstraint("scope_type IN ('full', 'product', 'location', 'batch')", name="ck_inv_count_scope"),
        sa.CheckConstraint("status IN ('open', 'review', 'closed')", name="ck_inv_count_status"),
    )
    op.create_index("ix_inv_count_hospital", "inventory_stock_counts", ["hospital_id", "status", "created_at"])

    op.create_table(
        "inventory_stock_count_items",
        sa.Column("count_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("count_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_stock_counts.count_id", ondelete="CASCADE"), nullable=False),
        sa.Column("balance_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_balances.balance_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("expected_quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("baseline_balance_version", sa.Integer(), nullable=False),
        sa.Column("counted_quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("discrepancy_quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("adjustment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_adjustments.adjustment_id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_inv_count_items_count", "inventory_stock_count_items", ["count_id"])

    op.create_table(
        "inventory_transfers",
        sa.Column("transfer_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("transfer_reference", sa.String(32), nullable=False),
        sa.Column("source_location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("destination_location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("initiated_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("received_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "transfer_reference", name="uq_inv_transfer_ref"),
        sa.CheckConstraint("quantity > 0", name="ck_inv_transfer_qty_pos"),
        sa.CheckConstraint("status IN ('draft', 'approved', 'in_transit', 'received', 'cancelled', 'discrepancy')", name="ck_inv_transfer_status"),
    )
    op.create_index("ix_inv_transfer_hospital", "inventory_transfers", ["hospital_id", "status", "created_at"])

    op.create_table(
        "inventory_recalls",
        sa.Column("recall_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("issued_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.String(500), nullable=True),
        sa.CheckConstraint("status IN ('active', 'resolved')", name="ck_inv_recalls_status"),
    )
    op.create_index("ix_inv_recalls_batch", "inventory_recalls", ["hospital_id", "batch_id", "status"])

    op.create_table(
        "inventory_alerts",
        sa.Column("alert_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_products.product_id", ondelete="CASCADE"), nullable=True),
        sa.Column("batch_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_batches.batch_id", ondelete="CASCADE"), nullable=True),
        sa.Column("location_id", sa.Uuid(as_uuid=True), sa.ForeignKey("inventory_locations.location_id", ondelete="CASCADE"), nullable=True),
        sa.Column("alert_type", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("message", sa.String(400), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "alert_type IN ('low_stock', 'critical_stock', 'out_of_stock', 'expiring_90d', 'expiring_60d', 'expiring_30d', 'expiring_7d', 'expired', 'recall', 'quarantine')",
            name="ck_inv_alerts_type",
        ),
        sa.CheckConstraint("status IN ('open', 'acknowledged', 'resolved')", name="ck_inv_alerts_status"),
    )
    op.create_index("ix_inv_alerts_hospital_open", "inventory_alerts", ["hospital_id", "status", "alert_type"])


def downgrade() -> None:
    for tbl in [
        "inventory_alerts",
        "inventory_recalls",
        "inventory_transfers",
        "inventory_stock_count_items",
        "inventory_stock_counts",
        "inventory_adjustments",
        "inventory_goods_receipt_items",
        "inventory_goods_receipts",
        "inventory_purchase_order_items",
        "inventory_purchase_orders",
        "dispense_batch_allocations",
        "inventory_reservation_items",
        "inventory_reservations",
        "inventory_movements",
        "inventory_balances",
        "inventory_batches",
        "inventory_products",
        "inventory_suppliers",
        "inventory_locations",
        "hospital_inventory_configs",
    ]:
        op.drop_table(tbl)
    with op.batch_alter_table("hospital_memberships") as batch_op:
        batch_op.drop_constraint("ck_hospital_memberships_role", type_="check")
        batch_op.create_check_constraint(
            "ck_hospital_memberships_role",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'pharmacist', 'emergency_staff')",
        )
