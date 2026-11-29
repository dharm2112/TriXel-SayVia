"""add password_hash and email uniqueness for native staff auth

Revision ID: g6c31e5b9d42
Revises: f5b20d4a8c31
Create Date: 2026-11-30 00:18:30.000000

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "g6c31e5b9d42"
down_revision: Union[str, Sequence[str], None] = "b2f7d4a8c103"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        duplicate_rows = bind.execute(
            sa.text(
                "SELECT lower(email) AS normalized_email, count(*) AS cnt "
                "FROM staff_users "
                "GROUP BY lower(email) "
                "HAVING count(*) > 1"
            )
        ).fetchall()
        if duplicate_rows:
            raise RuntimeError(
                "Cannot create uq_staff_users_email_lower: duplicate case-insensitive emails exist in staff_users. "
                "Resolve duplicate staff_users rows manually before re-running this migration."
            )

    op.add_column(
        "staff_users",
        sa.Column("password_hash", sa.String(length=255), nullable=True),
    )
    op.alter_column(
        "staff_users",
        "oidc_issuer",
        existing_type=sa.String(length=512),
        nullable=True,
    )
    op.alter_column(
        "staff_users",
        "oidc_subject",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.create_index(
        "uq_staff_users_email_lower",
        "staff_users",
        [sa.text("lower(email)")],
        unique=True,
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        native_or_password_count = bind.execute(
            sa.text(
                "SELECT count(*) FROM staff_users "
                "WHERE oidc_issuer IS NULL OR oidc_subject IS NULL OR password_hash IS NOT NULL"
            )
        ).scalar_one()
        if native_or_password_count:
            raise RuntimeError(
                "Downgrade aborted: staff_users contains native password-authenticated or OIDC-null accounts. "
                "Automated rollback would violate NOT NULL constraints or discard password hashes. "
                "Use forward-recovery or restore the pre-migration Neon branch/backup instead."
            )

    op.drop_index("uq_staff_users_email_lower", table_name="staff_users")
    op.alter_column(
        "staff_users",
        "oidc_subject",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.alter_column(
        "staff_users",
        "oidc_issuer",
        existing_type=sa.String(length=512),
        nullable=False,
    )
    op.drop_column("staff_users", "password_hash")
