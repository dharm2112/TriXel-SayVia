"""Phase 7.5 financial hardening: invoice adjustments, reconciliation exceptions, request hashes, and gateway tracking."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "r7h4d2e1a809"
down_revision: Union[str, Sequence[str], None] = "q6g3c1d0f798"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_col(insp: sa.Inspector, table: str, col: str) -> bool:
    return any(c["name"] == col for c in insp.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    col_specs = [
        ("billing_invoices", sa.Column("request_hash", sa.String(length=64), nullable=True)),
        ("billing_cashier_shifts", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True)),
        ("billing_payments", sa.Column("provider_order_id", sa.String(length=120), nullable=True)),
        ("billing_payments", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)),
        ("billing_patient_advances", sa.Column("request_hash", sa.String(length=64), nullable=True)),
        ("billing_refunds", sa.Column("provider_refund_id", sa.String(length=120), nullable=True)),
        ("billing_refunds", sa.Column("failure_reason", sa.String(length=300), nullable=True)),
        ("billing_refunds", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True)),
        ("billing_refunds", sa.Column("request_hash", sa.String(length=64), nullable=True)),
    ]
    for tbl, col in col_specs:
        if tbl in existing_tables and not _has_col(insp, tbl, col.name):
            op.add_column(tbl, col)

    if "billing_invoice_adjustments" not in existing_tables:
        op.create_table(
            "billing_invoice_adjustments",
            sa.Column("adjustment_id", sa.Uuid(), nullable=False),
            sa.Column("hospital_id", sa.Uuid(), nullable=False),
            sa.Column("invoice_id", sa.Uuid(), nullable=False),
            sa.Column("credit_note_id", sa.Uuid(), nullable=True),
            sa.Column("adjustment_type", sa.String(length=24), nullable=False),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("reason", sa.String(length=400), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
            sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.CheckConstraint("amount > 0", name="ck_billing_adj_amt_pos"),
            sa.CheckConstraint("adjustment_type IN ('concession', 'write_off', 'correction', 'late_fee')", name="ck_billing_adj_type"),
            sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_billing_adj_status"),
            sa.ForeignKeyConstraint(["approved_by_user_id"], ["staff_users.user_id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["staff_users.user_id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["credit_note_id"], ["billing_credit_notes.credit_note_id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.invoice_id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("adjustment_id"),
        )
        op.create_index("ix_billing_adj_inv", "billing_invoice_adjustments", ["hospital_id", "invoice_id"])

    if "billing_reconciliation_exceptions" not in existing_tables:
        op.create_table(
            "billing_reconciliation_exceptions",
            sa.Column("exception_id", sa.Uuid(), nullable=False),
            sa.Column("hospital_id", sa.Uuid(), nullable=False),
            sa.Column("reconciliation_id", sa.Uuid(), nullable=False),
            sa.Column("exception_type", sa.String(length=64), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("reference_type", sa.String(length=32), nullable=False),
            sa.Column("reference_id", sa.Uuid(), nullable=False),
            sa.Column("expected_value", sa.String(length=64), nullable=True),
            sa.Column("actual_value", sa.String(length=64), nullable=True),
            sa.Column("description", sa.String(length=400), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("resolution_note", sa.String(length=400), nullable=True),
            sa.Column("resolved_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.CheckConstraint(
                "status IN ('open', 'under_investigation', 'resolved', 'approved_adjustment', 'escalated')",
                name="ck_billing_recon_exc_status",
            ),
            sa.ForeignKeyConstraint(["hospital_id"], ["hospitals.hospital_id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["reconciliation_id"], ["billing_reconciliations.reconciliation_id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["resolved_by_user_id"], ["staff_users.user_id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("exception_id"),
        )
        op.create_index("ix_billing_recon_exc_hosp", "billing_reconciliation_exceptions", ["hospital_id", "status", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    if "billing_reconciliation_exceptions" in existing_tables:
        idx_names = {i["name"] for i in insp.get_indexes("billing_reconciliation_exceptions")}
        if "ix_billing_recon_exc_hosp" in idx_names:
            op.drop_index("ix_billing_recon_exc_hosp", table_name="billing_reconciliation_exceptions")
        op.drop_table("billing_reconciliation_exceptions")
    if "billing_invoice_adjustments" in existing_tables:
        idx_names = {i["name"] for i in insp.get_indexes("billing_invoice_adjustments")}
        if "ix_billing_adj_inv" in idx_names:
            op.drop_index("ix_billing_adj_inv", table_name="billing_invoice_adjustments")
        op.drop_table("billing_invoice_adjustments")

    for tbl, col in [
        ("billing_refunds", "request_hash"),
        ("billing_refunds", "processed_at"),
        ("billing_refunds", "failure_reason"),
        ("billing_refunds", "provider_refund_id"),
        ("billing_patient_advances", "request_hash"),
        ("billing_payments", "expires_at"),
        ("billing_payments", "provider_order_id"),
        ("billing_cashier_shifts", "reviewed_at"),
        ("billing_invoices", "request_hash"),
    ]:
        if tbl in existing_tables and _has_col(insp, tbl, col):
            op.drop_column(tbl, col)
