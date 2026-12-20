"""phase1 accurate booking idempotency and patient age without guessed dob

Revision ID: h7d4f2a1c809
Revises: g6c31e5b9d42
Create Date: 2026-12-20 15:10:00.000000

"""

from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "h7d4f2a1c809"
down_revision: Union[str, Sequence[str], None] = "g6c31e5b9d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "patients",
        "date_of_birth",
        existing_type=sa.Date(),
        nullable=True,
    )
    op.add_column(
        "patients",
        sa.Column("reported_age_years", sa.Integer(), nullable=True),
    )
    op.add_column(
        "patients",
        sa.Column("age_observed_at", sa.Date(), nullable=True),
    )
    # Do not grant 'verified' to legacy rows without explicit evidence; preserve Jan 1 birthdays as-is.
    op.add_column(
        "patients",
        sa.Column(
            "identity_verification_status",
            sa.String(length=24),
            nullable=False,
            server_default="pending_review",
        ),
    )
    op.create_check_constraint(
        "ck_patients_identity_verification_status",
        "patients",
        "identity_verification_status IN ('verified', 'unverified_voice', 'pending_review')",
    )

    op.create_table(
        "booking_idempotency_keys",
        sa.Column("idempotency_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("hospital_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("voice_session_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("appointment_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_number", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("scope IN ('staff', 'voice')", name="ck_booking_idempotency_scope"),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.appointment_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("idempotency_id"),
        sa.UniqueConstraint(
            "hospital_id",
            "scope",
            "idempotency_key",
            name="uq_booking_idempotency_key",
        ),
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        null_dob_count = bind.execute(
            sa.text("SELECT count(*) FROM patients WHERE date_of_birth IS NULL")
        ).scalar_one()
        if null_dob_count:
            raise RuntimeError(
                "Downgrade aborted: patients contains rows with NULL date_of_birth. "
                "Reversing nullable date_of_birth would lose or invent birth dates. "
                "Resolve or archive unverified voice patient records before downgrading."
            )

    op.drop_table("booking_idempotency_keys")
    op.drop_constraint("ck_patients_identity_verification_status", "patients", type_="check")
    op.drop_column("patients", "identity_verification_status")
    op.drop_column("patients", "age_observed_at")
    op.drop_column("patients", "reported_age_years")
    op.alter_column(
        "patients",
        "date_of_birth",
        existing_type=sa.Date(),
        nullable=False,
    )
