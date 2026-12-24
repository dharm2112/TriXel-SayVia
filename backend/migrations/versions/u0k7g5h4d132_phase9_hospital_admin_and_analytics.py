"""Phase 9 hospital administration, staff scheduling, alerts, and analytics exports."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "u0k7g5h4d132"
down_revision: Union[str, Sequence[str], None] = "t9j6f4g3c021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.models.admin import (
        AdministrativeAlert,
        DepartmentSchedule,
        DoctorAdminProfile,
        HospitalHoliday,
        HospitalSettings,
        HospitalSettingsHistory,
        ReportExportJob,
        StaffLeaveRequest,
        StaffProfile,
        StaffShift,
    )

    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = set(insp.get_table_names())

    for model in (
        HospitalSettings,
        HospitalSettingsHistory,
        HospitalHoliday,
        DepartmentSchedule,
        DoctorAdminProfile,
        StaffProfile,
        StaffShift,
        StaffLeaveRequest,
        AdministrativeAlert,
        ReportExportJob,
    ):
        if model.__tablename__ not in existing:
            model.__table__.create(bind=bind, checkfirst=True)

    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE hospital_memberships DROP CONSTRAINT IF EXISTS ck_hospital_memberships_role")
        op.execute(
            "ALTER TABLE hospital_memberships ADD CONSTRAINT ck_hospital_memberships_role "
            "CHECK (role IN ('hospital_admin', 'hospital_owner', 'operations_manager', "
            "'department_head', 'hr_manager', 'read_only_analyst', 'auditor', "
            "'receptionist', 'doctor', 'laboratory_staff', 'laboratory_reviewer', 'laboratory_manager', "
            "'pharmacist', 'inventory_manager', 'cashier', 'billing_manager', 'accountant', 'emergency_staff'))"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE hospital_memberships DROP CONSTRAINT IF EXISTS ck_hospital_memberships_role")
        op.execute(
            "ALTER TABLE hospital_memberships ADD CONSTRAINT ck_hospital_memberships_role "
            "CHECK (role IN ('hospital_admin', 'receptionist', 'doctor', "
            "'laboratory_staff', 'laboratory_reviewer', 'laboratory_manager', "
            "'pharmacist', 'inventory_manager', 'cashier', 'billing_manager', 'accountant', 'emergency_staff'))"
        )

    for tbl in (
        "report_export_jobs",
        "administrative_alerts",
        "staff_leave_requests",
        "staff_shifts",
        "staff_profiles",
        "doctor_admin_profiles",
        "department_schedules",
        "hospital_holidays",
        "hospital_settings_history",
        "hospital_settings",
    ):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
