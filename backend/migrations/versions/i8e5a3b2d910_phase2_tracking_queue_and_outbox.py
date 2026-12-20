"""phase2 tracking credentials, queue control, email verification, and outbox

Revision ID: i8e5a3b2d910
Revises: h7d4f2a1c809
Create Date: 2026-12-20 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "i8e5a3b2d910"
down_revision: Union[str, Sequence[str], None] = "h7d4f2a1c809"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_queue_entries_status", "queue_entries", type_="check")
    op.create_check_constraint(
        "ck_queue_entries_status",
        "queue_entries",
        "status IN ('scheduled', 'checked_in', 'waiting', 'called', 'serving', 'completed', 'cancelled', 'no_show', 'skipped', 'rescheduled')",
    )
    op.add_column("queue_entries", sa.Column("clinic_session_label", sa.String(length=64), nullable=True))
    op.add_column("queue_entries", sa.Column("queue_order", sa.Integer(), nullable=True))
    op.add_column("queue_entries", sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("queue_entries", sa.Column("serving_started_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_queue_entries_hospital_doctor_date_status",
        "queue_entries",
        ["hospital_id", "doctor_id", "queue_date", "status", "token_sequence"],
    )

    op.create_table(
        "queue_control_states",
        sa.Column("control_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("doctor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("queue_date", sa.Date(), nullable=False),
        sa.Column("is_paused", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("pause_reason", sa.String(length=240), nullable=True),
        sa.Column("delay_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("default_consult_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("updated_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.doctor_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("control_id"),
        sa.UniqueConstraint("hospital_id", "doctor_id", "queue_date", name="uq_queue_control_hospital_doctor_date"),
    )

    op.create_table(
        "appointment_tracking_credentials",
        sa.Column("credential_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tracking_reference", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("credential_id"),
        sa.UniqueConstraint("appointment_id", name="uq_tracking_cred_appointment"),
        sa.UniqueConstraint("hospital_id", "tracking_reference", name="uq_tracking_cred_hospital_ref"),
        sa.UniqueConstraint("token_hash", name="uq_tracking_cred_token_hash"),
    )
    op.create_index("ix_tracking_cred_hospital_ref", "appointment_tracking_credentials", ["hospital_id", "tracking_reference"])

    op.create_table(
        "tracking_sessions",
        sa.Column("tracking_session_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("session_token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("tracking_session_id"),
        sa.UniqueConstraint("session_token_hash", name="uq_tracking_session_hash"),
    )
    op.create_index("ix_tracking_session_appt", "tracking_sessions", ["hospital_id", "appointment_id"])

    op.create_table(
        "appointment_notification_preferences",
        sa.Column("preference_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("patient_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("consent_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("locale", sa.String(length=16), nullable=False, server_default="en-IN"),
        sa.Column("near_turn_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.patient_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("preference_id"),
        sa.UniqueConstraint("appointment_id", name="uq_notif_pref_appointment"),
    )
    op.create_index("ix_notif_pref_hospital_patient", "appointment_notification_preferences", ["hospital_id", "patient_id"])

    op.create_table(
        "email_verification_challenges",
        sa.Column("challenge_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("challenge_id"),
    )
    op.create_index("ix_email_verif_appt_created", "email_verification_challenges", ["hospital_id", "appointment_id", "created_at"])

    op.create_table(
        "notification_outbox",
        sa.Column("outbox_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_key", sa.String(length=128), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False, server_default="email"),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=False, server_default="en-IN"),
        sa.Column("patients_ahead_at_enqueue", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=64), nullable=True),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("last_error", sa.String(length=240), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'processing', 'sent', 'suppressed', 'failed')", name="ck_notification_outbox_status"),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("outbox_id"),
        sa.UniqueConstraint("event_key", name="uq_notification_outbox_event_key"),
    )
    op.create_index("ix_notification_outbox_pending", "notification_outbox", ["status", "next_attempt_at"])
    op.create_index("ix_notification_outbox_hospital_appt", "notification_outbox", ["hospital_id", "appointment_id"])


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        ext_count = bind.execute(
            sa.text("SELECT count(*) FROM queue_entries WHERE status IN ('skipped', 'rescheduled')")
        ).scalar_one()
        if ext_count:
            raise RuntimeError("Downgrade aborted: queue_entries contains Phase 2 status values.")
        bind.execute(
            sa.text("UPDATE queue_entries SET status = 'waiting' WHERE status IN ('scheduled', 'checked_in')")
        )

    op.drop_index("ix_notification_outbox_hospital_appt", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_pending", table_name="notification_outbox")
    op.drop_table("notification_outbox")
    op.drop_index("ix_email_verif_appt_created", table_name="email_verification_challenges")
    op.drop_table("email_verification_challenges")
    op.drop_index("ix_notif_pref_hospital_patient", table_name="appointment_notification_preferences")
    op.drop_table("appointment_notification_preferences")
    op.drop_index("ix_tracking_session_appt", table_name="tracking_sessions")
    op.drop_table("tracking_sessions")
    op.drop_index("ix_tracking_cred_hospital_ref", table_name="appointment_tracking_credentials")
    op.drop_table("appointment_tracking_credentials")
    op.drop_table("queue_control_states")
    op.drop_index("ix_queue_entries_hospital_doctor_date_status", table_name="queue_entries")
    op.drop_column("queue_entries", "serving_started_at")
    op.drop_column("queue_entries", "checked_in_at")
    op.drop_column("queue_entries", "queue_order")
    op.drop_column("queue_entries", "clinic_session_label")
    op.drop_constraint("ck_queue_entries_status", "queue_entries", type_="check")
    op.create_check_constraint(
        "ck_queue_entries_status",
        "queue_entries",
        "status IN ('waiting', 'called', 'serving', 'completed', 'cancelled', 'no_show')",
    )
