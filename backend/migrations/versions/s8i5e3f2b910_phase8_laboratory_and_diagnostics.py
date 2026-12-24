"""Phase 8 laboratory and diagnostics domain tables."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "s8i5e3f2b910"
down_revision: Union[str, Sequence[str], None] = "r7h4d2e1a809"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.models.laboratory import (
        DiagnosticAppointment,
        DiagnosticResource,
        DiagnosticService,
        LaboratoryAlert,
        LaboratoryAttachment,
        LaboratoryDepartment,
        LaboratoryOrder,
        LaboratoryOrderItem,
        LaboratoryPanelItem,
        LaboratoryReport,
        LaboratoryReportVersion,
        LaboratoryResult,
        LaboratoryResultComponent,
        LaboratoryResultVersion,
        LaboratorySequence,
        SpecimenRecord,
        SpecimenStatusHistory,
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("ck_hospital_memberships_role", "hospital_memberships", type_="check")
        op.create_check_constraint(
            "ck_hospital_memberships_role",
            "hospital_memberships",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'laboratory_reviewer', 'laboratory_manager', 'pharmacist', 'inventory_manager', 'cashier', 'billing_manager', 'accountant', 'emergency_staff')",
        )
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())
    for tbl in [
        LaboratorySequence.__table__,
        LaboratoryDepartment.__table__,
        DiagnosticService.__table__,
        LaboratoryPanelItem.__table__,
        LaboratoryOrder.__table__,
        LaboratoryOrderItem.__table__,
        DiagnosticResource.__table__,
        DiagnosticAppointment.__table__,
        SpecimenRecord.__table__,
        SpecimenStatusHistory.__table__,
        LaboratoryResult.__table__,
        LaboratoryResultComponent.__table__,
        LaboratoryResultVersion.__table__,
        LaboratoryReport.__table__,
        LaboratoryReportVersion.__table__,
        LaboratoryAttachment.__table__,
        LaboratoryAlert.__table__,
    ]:
        if tbl.name not in existing:
            tbl.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("ck_hospital_memberships_role", "hospital_memberships", type_="check")
        op.create_check_constraint(
            "ck_hospital_memberships_role",
            "hospital_memberships",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'pharmacist', 'inventory_manager', 'cashier', 'billing_manager', 'accountant', 'emergency_staff')",
        )
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())
    for name in [
        "lab_alerts",
        "lab_attachments",
        "lab_report_versions",
        "lab_reports",
        "lab_result_versions",
        "lab_result_components",
        "lab_results",
        "lab_specimen_history",
        "lab_specimens",
        "lab_diagnostic_appointments",
        "lab_order_items",
        "lab_orders",
        "lab_panel_items",
        "lab_diagnostic_services",
        "lab_departments",
        "lab_sequences",
    ]:
        if name in existing:
            op.drop_table(name)
