"""phase4 dictation drafts, medication catalog, and digital prescriptions

Revision ID: k0a7c5d4f132
Revises: j9f6b4c3e021
Create Date: 2026-12-20 22:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "k0a7c5d4f132"
down_revision = "j9f6b4c3e021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "medication_catalog",
        sa.Column("catalog_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("generic_name", sa.String(200), nullable=False),
        sa.Column("brand_names", sa.JSON(), nullable=False),
        sa.Column("available_formulations", sa.JSON(), nullable=False),
        sa.Column("available_strengths", sa.JSON(), nullable=False),
        sa.Column("default_unit", sa.String(32), nullable=False, server_default="mg"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source_provenance", sa.String(64), nullable=False, server_default="hospital_catalog"),
        sa.Column("catalog_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "generic_name", name="uq_med_catalog_hospital_generic"),
    )
    op.create_index("ix_med_catalog_hospital_active", "medication_catalog", ["hospital_id", "is_active"])

    op.create_table(
        "dictation_drafts",
        sa.Column("dictation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("locale", sa.String(16), nullable=False, server_default="en-IN"),
        sa.Column("raw_transcript", sa.Text(), nullable=False),
        sa.Column("confirmed_transcript", sa.Text(), nullable=True),
        sa.Column("extracted_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="transcribed"),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_dictation_drafts_encounter", "dictation_drafts", ["hospital_id", "encounter_id"])

    op.create_table(
        "prescriptions",
        sa.Column("prescription_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("prescription_reference", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("cancellation_reason", sa.String(400), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "prescription_reference", name="uq_prescriptions_hospital_ref"),
        sa.CheckConstraint("status IN ('draft', 'awaiting_review', 'approved', 'superseded', 'cancelled')", name="ck_prescriptions_status"),
        sa.ForeignKeyConstraint(["hospital_id", "patient_id"], ["patients.hospital_id", "patients.patient_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.doctor_id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_prescriptions_hospital_patient", "prescriptions", ["hospital_id", "patient_id", "created_at"])
    op.create_index("ix_prescriptions_hospital_encounter", "prescriptions", ["hospital_id", "encounter_id"])

    op.create_table(
        "prescription_items",
        sa.Column("item_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False),
        sa.Column("medication_catalog_id", sa.Uuid(as_uuid=True), sa.ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_name", sa.String(200), nullable=False),
        sa.Column("generic_name", sa.String(200), nullable=True),
        sa.Column("brand_name", sa.String(200), nullable=True),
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
        sa.Column("quantity", sa.String(32), nullable=True),
        sa.Column("quantity_unit", sa.String(32), nullable=True),
        sa.Column("as_needed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("max_limit", sa.String(120), nullable=True),
        sa.Column("patient_instructions", sa.Text(), nullable=True),
        sa.Column("additional_notes", sa.Text(), nullable=True),
        sa.Column("original_dictated_text", sa.Text(), nullable=True),
        sa.Column("source_provenance", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("is_unverified_medication", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("uncertain_flags", sa.JSON(), nullable=False),
        sa.Column("clinician_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_prescription_items_rx", "prescription_items", ["prescription_id", "sort_order"])

    op.create_table(
        "prescription_versions",
        sa.Column("version_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("prescription_id", sa.Uuid(as_uuid=True), sa.ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status_at_version", sa.String(24), nullable=False, server_default="approved"),
        sa.Column("amendment_reason", sa.String(400), nullable=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("prescription_id", "version_number", name="uq_prescription_version"),
    )
    op.create_index("ix_prescription_versions_rx", "prescription_versions", ["prescription_id", "version_number"])


def downgrade() -> None:
    op.drop_index("ix_prescription_versions_rx", table_name="prescription_versions")
    op.drop_table("prescription_versions")
    op.drop_index("ix_prescription_items_rx", table_name="prescription_items")
    op.drop_table("prescription_items")
    op.drop_index("ix_prescriptions_hospital_encounter", table_name="prescriptions")
    op.drop_index("ix_prescriptions_hospital_patient", table_name="prescriptions")
    op.drop_table("prescriptions")
    op.drop_index("ix_dictation_drafts_encounter", table_name="dictation_drafts")
    op.drop_table("dictation_drafts")
    op.drop_index("ix_med_catalog_hospital_active", table_name="medication_catalog")
    op.drop_table("medication_catalog")
