"""phase3 doctor workspace, clinical records, and part-a tracking/ws/notification tables

Revision ID: j9f6b4c3e021
Revises: i8e5a3b2d910
Create Date: 2026-12-20 21:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "j9f6b4c3e021"
down_revision = "i8e5a3b2d910"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Part A: notification cycle, tracking recovery challenges, DB-backed WS tickets
    op.add_column(
        "appointment_notification_preferences",
        sa.Column("notification_cycle", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "notification_outbox",
        sa.Column("notification_cycle", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "tracking_recovery_challenges",
        sa.Column("challenge_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_tracking_recovery_hospital_email", "tracking_recovery_challenges", ["hospital_id", "email", "created_at"])

    op.create_table(
        "ws_tickets",
        sa.Column("ticket_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("ticket_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("ticket_hash", name="uq_ws_tickets_hash"),
    )
    op.create_index("ix_ws_tickets_expires", "ws_tickets", ["expires_at"])

    # Part B: Patient MRN & reconciliation columns
    op.add_column("patients", sa.Column("medical_record_number", sa.String(32), nullable=True))
    op.add_column("patients", sa.Column("reconciled_into_patient_id", sa.Uuid(as_uuid=True), nullable=True))
    op.add_column("patients", sa.Column("verified_by_user_id", sa.Uuid(as_uuid=True), nullable=True))
    op.add_column("patients", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("uq_patients_hospital_mrn", "patients", ["hospital_id", "medical_record_number"])

    op.create_table(
        "doctor_staff_assignments",
        sa.Column("assignment_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("assigned_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("hospital_id", "user_id", name="uq_doctor_staff_hospital_user"),
        sa.UniqueConstraint("hospital_id", "doctor_id", name="uq_doctor_staff_hospital_doctor"),
        sa.ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.doctor_id"], ondelete="CASCADE"),
    )

    op.create_table(
        "patient_reconciliation_events",
        sa.Column("reconciliation_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(400), nullable=True),
        sa.Column("performed_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_patient_reconcil_hospital_target", "patient_reconciliation_events", ["hospital_id", "target_patient_id"])

    op.create_table(
        "encounters",
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("department_id", sa.Uuid(as_uuid=True), sa.ForeignKey("departments.department_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("encounter_type", sa.String(32), nullable=False, server_default="new_consultation"),
        sa.Column("status", sa.String(24), nullable=False, server_default="in_progress"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("finalized_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("appointment_id", name="uq_encounters_appointment"),
        sa.CheckConstraint("encounter_type IN ('new_consultation', 'follow_up', 'walk_in', 'referral')", name="ck_encounters_type"),
        sa.CheckConstraint("status IN ('in_progress', 'draft', 'awaiting_review', 'finalized', 'amended', 'cancelled')", name="ck_encounters_status"),
        sa.ForeignKeyConstraint(["hospital_id", "patient_id"], ["patients.hospital_id", "patients.patient_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.doctor_id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_encounters_hospital_patient_started", "encounters", ["hospital_id", "patient_id", "started_at"])
    op.create_index("ix_encounters_hospital_doctor_status", "encounters", ["hospital_id", "doctor_id", "status"])

    op.create_table(
        "clinical_notes",
        sa.Column("note_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False),
        sa.Column("chief_complaint", sa.Text(), nullable=True),
        sa.Column("presenting_history", sa.Text(), nullable=True),
        sa.Column("past_medical_history", sa.Text(), nullable=True),
        sa.Column("examination_findings", sa.Text(), nullable=True),
        sa.Column("assessment", sa.Text(), nullable=True),
        sa.Column("diagnosis", sa.Text(), nullable=True),
        sa.Column("management_plan", sa.Text(), nullable=True),
        sa.Column("patient_instructions", sa.Text(), nullable=True),
        sa.Column("finding_provenance", sa.JSON(), nullable=False),
        sa.Column("is_finalized", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("encounter_id", name="uq_clinical_notes_encounter"),
    )

    op.create_table(
        "clinical_note_versions",
        sa.Column("version_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("amendment_reason", sa.String(400), nullable=True),
        sa.Column("author_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("encounter_id", "version_number", name="uq_clinical_note_version"),
    )
    op.create_index("ix_clinical_note_versions_encounter", "clinical_note_versions", ["encounter_id", "version_number"])

    op.create_table(
        "patient_allergies",
        sa.Column("allergy_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True),
        sa.Column("substance", sa.String(160), nullable=False),
        sa.Column("reaction", sa.String(240), nullable=True),
        sa.Column("severity", sa.String(32), nullable=True),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="clinician_confirmed"),
        sa.Column("recorded_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "verification_status IN ('unknown', 'not_assessed', 'patient_reported', 'clinician_confirmed', 'explicit_negative')",
            name="ck_patient_allergies_status",
        ),
    )
    op.create_index("ix_patient_allergies_hospital_patient", "patient_allergies", ["hospital_id", "patient_id"])

    op.create_table(
        "patient_conditions",
        sa.Column("condition_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("clinical_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="clinician_confirmed"),
        sa.Column("recorded_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_patient_conditions_hospital_patient", "patient_conditions", ["hospital_id", "patient_id"])

    op.create_table(
        "patient_medication_history",
        sa.Column("medication_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True),
        sa.Column("medication_name", sa.String(200), nullable=False),
        sa.Column("dosage_text", sa.String(160), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="patient_reported"),
        sa.Column("recorded_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_patient_meds_hospital_patient", "patient_medication_history", ["hospital_id", "patient_id"])

    op.create_table(
        "patient_vitals",
        sa.Column("vital_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True),
        sa.Column("systolic_bp_mmhg", sa.Integer(), nullable=True),
        sa.Column("diastolic_bp_mmhg", sa.Integer(), nullable=True),
        sa.Column("heart_rate_bpm", sa.Integer(), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.Column("spo2_percent", sa.Integer(), nullable=True),
        sa.Column("respiratory_rate_bpm", sa.Integer(), nullable=True),
        sa.Column("height_cm", sa.Float(), nullable=True),
        sa.Column("weight_kg", sa.Float(), nullable=True),
        sa.Column("bmi_kg_m2", sa.Float(), nullable=True),
        sa.Column("provenance", sa.String(32), nullable=False, server_default="clinician_confirmed"),
        sa.Column("recorded_by_user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_patient_vitals_hospital_patient_recorded", "patient_vitals", ["hospital_id", "patient_id", "recorded_at"])

    op.create_table(
        "follow_ups",
        sa.Column("follow_up_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("encounter_id", sa.Uuid(as_uuid=True), sa.ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), sa.ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), sa.ForeignKey("doctors.doctor_id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", sa.Uuid(as_uuid=True), sa.ForeignKey("departments.department_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recommended", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("suggested_date", sa.Date(), nullable=True),
        sa.Column("interval_label", sa.String(64), nullable=True),
        sa.Column("reason", sa.String(400), nullable=True),
        sa.Column("patient_instructions", sa.Text(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_follow_ups_hospital_doctor_date", "follow_ups", ["hospital_id", "doctor_id", "suggested_date"])
    op.create_index("ix_follow_ups_hospital_patient", "follow_ups", ["hospital_id", "patient_id"])


def downgrade() -> None:
    op.drop_index("ix_follow_ups_hospital_patient", table_name="follow_ups")
    op.drop_index("ix_follow_ups_hospital_doctor_date", table_name="follow_ups")
    op.drop_table("follow_ups")
    op.drop_index("ix_patient_vitals_hospital_patient_recorded", table_name="patient_vitals")
    op.drop_table("patient_vitals")
    op.drop_index("ix_patient_meds_hospital_patient", table_name="patient_medication_history")
    op.drop_table("patient_medication_history")
    op.drop_index("ix_patient_conditions_hospital_patient", table_name="patient_conditions")
    op.drop_table("patient_conditions")
    op.drop_index("ix_patient_allergies_hospital_patient", table_name="patient_allergies")
    op.drop_table("patient_allergies")
    op.drop_index("ix_clinical_note_versions_encounter", table_name="clinical_note_versions")
    op.drop_table("clinical_note_versions")
    op.drop_table("clinical_notes")
    op.drop_index("ix_encounters_hospital_doctor_status", table_name="encounters")
    op.drop_index("ix_encounters_hospital_patient_started", table_name="encounters")
    op.drop_table("encounters")
    op.drop_index("ix_patient_reconcil_hospital_target", table_name="patient_reconciliation_events")
    op.drop_table("patient_reconciliation_events")
    op.drop_table("doctor_staff_assignments")
    op.drop_constraint("uq_patients_hospital_mrn", "patients", type_="unique")
    op.drop_column("patients", "verified_at")
    op.drop_column("patients", "verified_by_user_id")
    op.drop_column("patients", "reconciled_into_patient_id")
    op.drop_column("patients", "medical_record_number")
    op.drop_index("ix_ws_tickets_expires", table_name="ws_tickets")
    op.drop_table("ws_tickets")
    op.drop_index("ix_tracking_recovery_hospital_email", table_name="tracking_recovery_challenges")
    op.drop_table("tracking_recovery_challenges")
    op.drop_column("notification_outbox", "notification_cycle")
    op.drop_column("appointment_notification_preferences", "notification_cycle")
