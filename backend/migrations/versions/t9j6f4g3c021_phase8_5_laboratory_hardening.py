"""Phase 8.5 laboratory hardening: diagnostic resources, appointment capacity, and report amendment draft lifecycle."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "t9j6f4g3c021"
down_revision: Union[str, Sequence[str], None] = "s8i5e3f2b910"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_col(insp: sa.Inspector, table: str, col: str) -> bool:
    return any(c["name"] == col for c in insp.get_columns(table))


def upgrade() -> None:
    from app.models.laboratory import DiagnosticResource

    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "lab_diagnostic_resources" not in existing:
        DiagnosticResource.__table__.create(bind=bind, checkfirst=True)

    if "lab_diagnostic_appointments" in existing:
        added_res = False
        if not _has_col(insp, "lab_diagnostic_appointments", "resource_id"):
            op.add_column("lab_diagnostic_appointments", sa.Column("resource_id", sa.Uuid(), nullable=True))
            added_res = True
        if not _has_col(insp, "lab_diagnostic_appointments", "idempotency_key"):
            op.add_column("lab_diagnostic_appointments", sa.Column("idempotency_key", sa.String(length=120), nullable=True))
        if bind.dialect.name == "postgresql":
            if added_res:
                op.create_foreign_key(
                    "fk_lab_diag_appt_resource",
                    "lab_diagnostic_appointments",
                    "lab_diagnostic_resources",
                    ["resource_id"],
                    ["resource_id"],
                    ondelete="SET NULL",
                )
            uq_names = {u["name"] for u in insp.get_unique_constraints("lab_diagnostic_appointments")}
            if "uq_lab_diag_appt_idem" not in uq_names:
                op.create_unique_constraint("uq_lab_diag_appt_idem", "lab_diagnostic_appointments", ["hospital_id", "idempotency_key"])

    if "lab_report_versions" in existing:
        if not _has_col(insp, "lab_report_versions", "diff_json"):
            op.add_column("lab_report_versions", sa.Column("diff_json", sa.JSON(), nullable=True))
        if not _has_col(insp, "lab_report_versions", "requested_by_user_id"):
            op.add_column("lab_report_versions", sa.Column("requested_by_user_id", sa.Uuid(), nullable=True))
        if bind.dialect.name == "postgresql":
            op.drop_constraint("ck_lab_rpt_ver_status", "lab_report_versions", type_="check")
            op.create_check_constraint(
                "ck_lab_rpt_ver_status",
                "lab_report_versions",
                "status IN ('draft', 'correction_requested', 'verified', 'released', 'superseded')",
            )

    if "lab_orders" in existing and bind.dialect.name == "postgresql":
        op.drop_constraint("ck_lab_order_status", "lab_orders", type_="check")
        op.create_check_constraint(
            "ck_lab_order_status",
            "lab_orders",
            "status IN ('draft', 'ordered', 'scheduled', 'awaiting_registration', 'registered', 'in_progress', 'partially_completed', 'pending_review', 'correction_requested', 'verified', 'released', 'cancelled', 'rejected', 'recollection_requested', 'amendment_pending', 'amended')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    if "lab_orders" in existing and bind.dialect.name == "postgresql":
        op.drop_constraint("ck_lab_order_status", "lab_orders", type_="check")
        op.create_check_constraint(
            "ck_lab_order_status",
            "lab_orders",
            "status IN ('draft', 'ordered', 'scheduled', 'awaiting_registration', 'registered', 'in_progress', 'partially_completed', 'pending_review', 'verified', 'released', 'cancelled', 'rejected', 'recollection_requested', 'amended')",
        )
    if "lab_report_versions" in existing:
        if bind.dialect.name == "postgresql":
            op.drop_constraint("ck_lab_rpt_ver_status", "lab_report_versions", type_="check")
            op.create_check_constraint("ck_lab_rpt_ver_status", "lab_report_versions", "status IN ('verified', 'released', 'superseded')")
        if _has_col(insp, "lab_report_versions", "requested_by_user_id"):
            op.drop_column("lab_report_versions", "requested_by_user_id")
        if _has_col(insp, "lab_report_versions", "diff_json"):
            op.drop_column("lab_report_versions", "diff_json")
    if "lab_diagnostic_appointments" in existing:
        if bind.dialect.name == "postgresql":
            uq_names = {u["name"] for u in insp.get_unique_constraints("lab_diagnostic_appointments")}
            if "uq_lab_diag_appt_idem" in uq_names:
                op.drop_constraint("uq_lab_diag_appt_idem", "lab_diagnostic_appointments", type_="unique")
            fk_names = {f["name"] for f in insp.get_foreign_keys("lab_diagnostic_appointments")}
            if "fk_lab_diag_appt_resource" in fk_names:
                op.drop_constraint("fk_lab_diag_appt_resource", "lab_diagnostic_appointments", type_="foreignkey")
        if _has_col(insp, "lab_diagnostic_appointments", "idempotency_key"):
            op.drop_column("lab_diagnostic_appointments", "idempotency_key")
        if _has_col(insp, "lab_diagnostic_appointments", "resource_id"):
            op.drop_column("lab_diagnostic_appointments", "resource_id")
    if "lab_diagnostic_resources" in existing:
        op.drop_table("lab_diagnostic_resources")
