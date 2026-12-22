"""phase4_5_durable_pending_email

Revision ID: l1b8d6e5a243
Revises: k0a7c5d4f132
Create Date: 2026-12-21 14:30:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "l1b8d6e5a243"
down_revision = "k0a7c5d4f132"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voice_pending_emails",
        sa.Column("pending_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), sa.ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False),
        sa.Column("voice_session_id", sa.Uuid(as_uuid=True), sa.ForeignKey("voice_conversation_sessions.session_id", ondelete="CASCADE"), nullable=True),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), sa.ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=True),
        sa.Column("ref_token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email_value", sa.String(320), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_voice_pending_emails_ref_hash", "voice_pending_emails", ["ref_token_hash"], unique=True)
    op.create_index("ix_voice_pending_emails_expires", "voice_pending_emails", ["expires_at"])
    op.create_index("ix_voice_pending_emails_session", "voice_pending_emails", ["hospital_id", "voice_session_id"])


def downgrade() -> None:
    op.drop_index("ix_voice_pending_emails_session", table_name="voice_pending_emails")
    op.drop_index("ix_voice_pending_emails_expires", table_name="voice_pending_emails")
    op.drop_index("ix_voice_pending_emails_ref_hash", table_name="voice_pending_emails")
    op.drop_table("voice_pending_emails")
