"""Phase 9 hospital administration, settings, scheduling, alerts, and export models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class HospitalSettings(Base):
    __tablename__ = "hospital_settings"
    __table_args__ = (UniqueConstraint("hospital_id", name="uq_hospital_settings_hospital"),)

    settings_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    contact_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    address: Mapped[str] = mapped_column(String(400), nullable=False)
    location_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    preferred_language: Mapped[str] = mapped_column(String(16), nullable=False, default="en-IN")
    supported_languages: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=lambda: ["en-IN", "hi-IN", "gu-IN"])
    operating_hours_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    default_appointment_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    max_appointments_per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    checkin_window_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    queue_config_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    notification_preferences_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    payment_methods_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=lambda: ["cash", "upi", "card"])
    laboratory_config_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    document_header: Mapped[str | None] = mapped_column(String(400), nullable=True)
    document_footer: Mapped[str | None] = mapped_column(String(400), nullable=True)
    voice_config_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class HospitalSettingsHistory(Base):
    __tablename__ = "hospital_settings_history"
    __table_args__ = (
        UniqueConstraint("settings_id", "version_number", name="uq_hospital_settings_history_ver"),
        Index("ix_hospital_settings_history_hosp", "hospital_id", "created_at"),
    )

    history_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    settings_id: Mapped[UUID] = mapped_column(ForeignKey("hospital_settings.settings_id", ondelete="CASCADE"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    change_summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    changed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class HospitalHoliday(Base):
    __tablename__ = "hospital_holidays"
    __table_args__ = (UniqueConstraint("hospital_id", "holiday_date", name="uq_hospital_holidays_date"),)

    holiday_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DepartmentSchedule(Base):
    __tablename__ = "department_schedules"
    __table_args__ = (
        UniqueConstraint("hospital_id", "department_id", name="uq_department_schedules_dept"),
    )

    schedule_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.department_id", ondelete="CASCADE"), nullable=False)
    head_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    working_hours_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    room_location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    services_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class DoctorAdminProfile(Base):
    __tablename__ = "doctor_admin_profiles"
    __table_args__ = (UniqueConstraint("hospital_id", "doctor_id", name="uq_doctor_admin_profiles_doc"),)

    profile_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    doctor_id: Mapped[UUID] = mapped_column(ForeignKey("doctors.doctor_id", ondelete="CASCADE"), nullable=False)
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    registration_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    supported_languages: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=lambda: ["en-IN"])
    consultation_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    consultation_fee_ref: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("500.00"))
    followup_fee_ref: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("300.00"))
    leave_status: Mapped[str] = mapped_column(String(24), nullable=False, default="available")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class StaffProfile(Base):
    __tablename__ = "staff_profiles"
    __table_args__ = (UniqueConstraint("hospital_id", "user_id", name="uq_staff_profiles_hosp_user"),)

    profile_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=False)
    employee_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    department_id: Mapped[UUID | None] = mapped_column(ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True)
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    employment_status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    joining_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    availability_notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class StaffShift(Base):
    __tablename__ = "staff_shifts"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled', 'completed', 'cancelled')", name="ck_staff_shifts_status"),
        Index("ix_staff_shifts_hosp_date_user", "hospital_id", "shift_date", "user_id"),
    )

    shift_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=False)
    department_id: Mapped[UUID | None] = mapped_column(ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True)
    shift_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[str] = mapped_column(String(8), nullable=False)
    end_time: Mapped[str] = mapped_column(String(8), nullable=False)
    break_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    shift_template: Mapped[str] = mapped_column(String(40), nullable=False, default="day")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduled")
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class StaffLeaveRequest(Base):
    __tablename__ = "staff_leave_requests"
    __table_args__ = (
        CheckConstraint("status IN ('requested', 'approved', 'rejected', 'cancelled')", name="ck_staff_leave_status"),
        Index("ix_staff_leave_hosp_dates", "hospital_id", "start_date", "end_date"),
    )

    leave_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=False)
    doctor_id: Mapped[UUID | None] = mapped_column(ForeignKey("doctors.doctor_id", ondelete="SET NULL"), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="requested")
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AdministrativeAlert(Base):
    __tablename__ = "administrative_alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('low', 'medium', 'high', 'critical')", name="ck_admin_alerts_severity"),
        CheckConstraint("status IN ('open', 'acknowledged', 'resolved', 'escalated')", name="ck_admin_alerts_status"),
        Index("ix_admin_alerts_hosp_cond_status", "hospital_id", "condition_key", "status"),
    )

    alert_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    condition_key: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    department_id: Mapped[UUID | None] = mapped_column(ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True)
    assigned_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    acknowledged_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ReportExportJob(Base):
    __tablename__ = "report_export_jobs"
    __table_args__ = (
        CheckConstraint("export_format IN ('csv', 'pdf', 'xlsx')", name="ck_report_export_format"),
        CheckConstraint("status IN ('queued', 'processing', 'completed', 'failed', 'expired')", name="ck_report_export_status"),
        Index("ix_report_export_hosp_created", "hospital_id", "created_at"),
    )

    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    report_type: Mapped[str] = mapped_column(String(64), nullable=False)
    export_format: Mapped[str] = mapped_column(String(12), nullable=False)
    filters_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    storage_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
