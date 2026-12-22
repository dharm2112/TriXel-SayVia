"""phase6_6_ws_ticket_audience

Revision ID: p5f2b0c9e687
Revises: o4e1a9b8d576
Create Date: 2026-12-22 15:45:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "p5f2b0c9e687"
down_revision = "o4e1a9b8d576"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ws_tickets", sa.Column("audience", sa.String(32), nullable=False, server_default="patient"))
    op.add_column(
        "ws_tickets",
        sa.Column("staff_user_id", sa.Uuid(), sa.ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=True),
    )
    op.add_column(
        "ws_tickets",
        sa.Column("staff_session_id", sa.Uuid(), sa.ForeignKey("staff_sessions.session_id", ondelete="CASCADE"), nullable=True),
    )
    op.add_column("ws_tickets", sa.Column("role", sa.String(48), nullable=True))


def downgrade() -> None:
    op.drop_column("ws_tickets", "role")
    op.drop_column("ws_tickets", "staff_session_id")
    op.drop_column("ws_tickets", "staff_user_id")
    op.drop_column("ws_tickets", "audience")
