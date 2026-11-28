"""add voice conversation sessions

Revision ID: e4a91c2b7f10
Revises: d3c169c5d8bb
Create Date: 2026-11-28 16:22:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e4a91c2b7f10"
down_revision: Union[str, Sequence[str], None] = "d3c169c5d8bb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "voice_conversation_sessions",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("hospital_id", sa.Uuid(), nullable=False),
        sa.Column("staff_user_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=False),
        sa.Column("consent_acknowledged", sa.Boolean(), nullable=False),
        sa.Column("turns", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "locale IN ('gu-IN', 'hi-IN', 'en-IN')",
            name="ck_voice_sessions_locale",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.hospital_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["staff_user_id"],
            ["staff_users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("session_id"),
    )
    op.create_index(
        op.f("ix_voice_conversation_sessions_token_hash"),
        "voice_conversation_sessions",
        ["token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_voice_sessions_hospital_expires",
        "voice_conversation_sessions",
        ["hospital_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_voice_sessions_hospital_expires", table_name="voice_conversation_sessions")
    op.drop_index(
        op.f("ix_voice_conversation_sessions_token_hash"),
        table_name="voice_conversation_sessions",
    )
    op.drop_table("voice_conversation_sessions")
