"""add queue_entries and voice booking state

Revision ID: a8c4e1f9b201
Revises: f5b20d4a8c31
Create Date: 2026-11-29 17:32:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8c4e1f9b201"
down_revision: str | Sequence[str] | None = "f5b20d4a8c31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "queue_entries",
        sa.Column("queue_entry_id", sa.Uuid(), nullable=False),
        sa.Column("hospital_id", sa.Uuid(), nullable=False),
        sa.Column("appointment_id", sa.Uuid(), nullable=True),
        sa.Column("doctor_id", sa.Uuid(), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("queue_date", sa.Date(), nullable=False),
        sa.Column("token_sequence", sa.Integer(), nullable=False),
        sa.Column("token_number", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('waiting', 'called', 'serving', 'completed', 'cancelled', 'no_show')",
            name="ck_queue_entries_status",
        ),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.patient_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("queue_entry_id"),
        sa.UniqueConstraint("appointment_id", name="uq_queue_entries_appointment"),
        sa.UniqueConstraint(
            "hospital_id",
            "queue_date",
            "token_sequence",
            name="uq_queue_entries_hospital_date_seq",
        ),
        sa.UniqueConstraint(
            "hospital_id",
            "queue_date",
            "token_number",
            name="uq_queue_entries_hospital_date_token",
        ),
    )
    op.create_index(
        "ix_queue_entries_hospital_date_status",
        "queue_entries",
        ["hospital_id", "queue_date", "status", "token_sequence"],
        unique=False,
    )

    with op.batch_alter_table("appointments") as batch_op:
        batch_op.alter_column("created_by_user_id", existing_type=sa.Uuid(), nullable=True)

    op.add_column(
        "voice_conversation_sessions",
        sa.Column("booking_state", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("voice_conversation_sessions", "booking_state")
    with op.batch_alter_table("appointments") as batch_op:
        batch_op.alter_column("created_by_user_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index("ix_queue_entries_hospital_date_status", table_name="queue_entries")
    op.drop_table("queue_entries")

