"""add doctor room location fields

Revision ID: b2f7d4a8c103
Revises: a8c4e1f9b201
Create Date: 2026-11-29 23:05:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2f7d4a8c103"
down_revision: str | None = "a8c4e1f9b201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("doctors", sa.Column("room_number", sa.String(length=40), nullable=True))
    op.add_column("doctors", sa.Column("floor_number", sa.String(length=40), nullable=True))
    op.add_column("doctors", sa.Column("building_name", sa.String(length=120), nullable=True))
    op.add_column("doctors", sa.Column("wing", sa.String(length=80), nullable=True))
    op.add_column("doctors", sa.Column("location_description", sa.String(length=400), nullable=True))


def downgrade() -> None:
    op.drop_column("doctors", "location_description")
    op.drop_column("doctors", "wing")
    op.drop_column("doctors", "building_name")
    op.drop_column("doctors", "floor_number")
    op.drop_column("doctors", "room_number")
