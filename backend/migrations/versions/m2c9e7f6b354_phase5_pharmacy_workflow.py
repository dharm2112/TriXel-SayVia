"""phase5_pharmacy_workflow

Revision ID: m2c9e7f6b354
Revises: l1b8d6e5a243
Create Date: 2026-12-21 15:05:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "m2c9e7f6b354"
down_revision = "l1b8d6e5a243"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "prescription_items",
        sa.Column("field_reviews", sa.JSON(), nullable=False, server_default="[]"),
    )

    op.create_table(
        "pharmacy_orders",
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("pharmacy_reference", sa.String(32), nullable=False),
        sa.Column("fulfillment_status", sa.String(36), nullable=False, server_default="pending"),
        sa.Column("pharmacy_choice", sa.String(24), nullable=False, server_default="hospital_pharmacy"),
        sa.Column("assigned_pharmacist_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("patient_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("verification_method", sa.String(64), nullable=True),
        sa.Column("verified_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_note", sa.String(300), nullable=True),
        sa.Column("medicine_ready_notify_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("medicine_ready_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "pharmacy_reference", name="uq_pharmacy_orders_hospital_ref"),
        sa.UniqueConstraint("prescription_version_id", name="uq_pharmacy_orders_rx_version"),
        sa.CheckConstraint(
            "fulfillment_status IN ("
            "'pending', 'awaiting_patient_verification', 'under_review', 'preparing', "
            "'clarification_required', 'ready_for_collection', 'partially_dispensed', "
            "'dispensed', 'cancelled', 'superseded', 'expired', 'closed_external'"
            ")",
            name="ck_pharmacy_orders_status",
        ),
    )
    op.create_index("ix_pharmacy_orders_hospital_status", "pharmacy_orders", ["hospital_id", "fulfillment_status", "created_at"])
    op.create_index("ix_pharmacy_orders_hospital_patient", "pharmacy_orders", ["hospital_id", "patient_id"])

    op.create_table(
        "pharmacy_order_items",
        sa.Column("pharmacy_order_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_version_item_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("medication_catalog_id", sa.Uuid(as_uuid=True), sa.ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_name", sa.String(200), nullable=False),
        sa.Column("generic_name", sa.String(200), nullable=True),
        sa.Column("formulation", sa.String(64), nullable=True),
        sa.Column("strength", sa.String(32), nullable=True),
        sa.Column("strength_unit", sa.String(32), nullable=True),
        sa.Column("dose", sa.String(32), nullable=True),
        sa.Column("dose_unit", sa.String(32), nullable=True),
        sa.Column("route", sa.String(64), nullable=True),
        sa.Column("frequency", sa.String(64), nullable=True),
        sa.Column("timing", sa.String(64), nullable=True),
        sa.Column("duration", sa.String(32), nullable=True),
        sa.Column("duration_unit", sa.String(32), nullable=True),
        sa.Column("patient_instructions", sa.Text(), nullable=True),
        sa.Column("prescribed_quantity", sa.Numeric(12, 4), nullable=True),
        sa.Column("quantity_unit", sa.String(32), nullable=True),
        sa.Column("supplied_quantity", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("preparing_quantity", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("preparation_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("partial_dispense_allowed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("fulfillment_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("pharmacy_order_id", "prescription_version_item_id", name="uq_pharmacy_order_item_stable"),
    )
    op.create_index("ix_pharmacy_order_items_order", "pharmacy_order_items", ["pharmacy_order_id"])

    op.create_table(
        "pharmacy_dispenses",
        sa.Column("dispense_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("pharmacist_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("receipt_reference", sa.String(32), nullable=False),
        sa.Column("verification_method", sa.String(64), nullable=False),
        sa.Column("handover_timestamp", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("idempotency_key", sa.String(120), nullable=True),
        sa.Column("request_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "receipt_reference", name="uq_pharmacy_dispenses_receipt"),
        sa.UniqueConstraint("hospital_id", "pharmacy_order_id", "idempotency_key", name="uq_pharmacy_dispense_idempotency"),
    )
    op.create_index("ix_pharmacy_dispenses_order", "pharmacy_dispenses", ["pharmacy_order_id", "handover_timestamp"])

    op.create_table(
        "pharmacy_dispense_items",
        sa.Column("dispense_item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("dispense_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_dispenses.dispense_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supplied_quantity", sa.Numeric(12, 4), nullable=False),
        sa.Column("quantity_unit", sa.String(32), nullable=False),
        sa.Column("medication_identity_reference", sa.String(200), nullable=True),
        sa.Column("batch_reference", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_pharmacy_dispense_items_dispense", "pharmacy_dispense_items", ["dispense_id"])

    op.create_table(
        "pharmacy_dispense_corrections",
        sa.Column("correction_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("dispense_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_dispenses.dispense_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dispense_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_dispense_items.dispense_item_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("corrected_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("correction_type", sa.String(32), nullable=False),
        sa.Column("quantity_delta", sa.Numeric(12, 4), nullable=False),
        sa.Column("reason", sa.String(400), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "pharmacy_clarifications",
        sa.Column("clarification_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_item_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="SET NULL"), nullable=True),
        sa.Column("prescription_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reason_category", sa.String(48), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_prescription_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescription_versions.version_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_pharmacy_clarifications_order", "pharmacy_clarifications", ["pharmacy_order_id", "status"])
    op.create_index("ix_pharmacy_clarifications_doctor", "pharmacy_clarifications", ["hospital_id", "assigned_doctor_id", "status"])

    op.create_table(
        "pharmacy_status_events",
        sa.Column("event_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("pharmacy_order_id", sa.Uuid(as_uuid=True), sa.ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_status", sa.String(36), nullable=True),
        sa.Column("to_status", sa.String(36), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("note", sa.String(400), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_pharmacy_status_events_order", "pharmacy_status_events", ["pharmacy_order_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_pharmacy_status_events_order", table_name="pharmacy_status_events")
    op.drop_table("pharmacy_status_events")
    op.drop_index("ix_pharmacy_clarifications_doctor", table_name="pharmacy_clarifications")
    op.drop_index("ix_pharmacy_clarifications_order", table_name="pharmacy_clarifications")
    op.drop_table("pharmacy_clarifications")
    op.drop_table("pharmacy_dispense_corrections")
    op.drop_index("ix_pharmacy_dispense_items_dispense", table_name="pharmacy_dispense_items")
    op.drop_table("pharmacy_dispense_items")
    op.drop_index("ix_pharmacy_dispenses_order", table_name="pharmacy_dispenses")
    op.drop_table("pharmacy_dispenses")
    op.drop_index("ix_pharmacy_order_items_order", table_name="pharmacy_order_items")
    op.drop_table("pharmacy_order_items")
    op.drop_index("ix_pharmacy_orders_hospital_patient", table_name="pharmacy_orders")
    op.drop_index("ix_pharmacy_orders_hospital_status", table_name="pharmacy_orders")
    op.drop_table("pharmacy_orders")
    op.drop_column("prescription_items", "field_reviews")
