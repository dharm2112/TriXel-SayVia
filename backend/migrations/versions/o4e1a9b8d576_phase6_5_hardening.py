"""phase6_5_hardening

Revision ID: o4e1a9b8d576
Revises: n3d0f8a7c465
Create Date: 2026-12-22 15:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "o4e1a9b8d576"
down_revision = "n3d0f8a7c465"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "hospital_inventory_configs",
        sa.Column("require_barcode_on_dispense", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "inventory_goods_receipts",
        sa.Column("request_hash", sa.String(64), nullable=True),
    )
    op.alter_column("ws_tickets", "appointment_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.alter_column("ws_tickets", "appointment_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_column("inventory_goods_receipts", "request_hash")
    op.drop_column("hospital_inventory_configs", "require_barcode_on_dispense")
