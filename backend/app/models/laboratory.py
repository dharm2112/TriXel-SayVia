"""Phase 8 hospital-scoped Laboratory & Diagnostics SQLAlchemy models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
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


class LaboratorySequence(Base):
    __tablename__ = "lab_sequences"
    __table_args__ = (UniqueConstraint("hospital_id", "seq_key", "seq_year", name="uq_lab_seq_key_year"),)

    sequence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    seq_key: Mapped[str] = mapped_column(String(24), nullable=False)
    seq_year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class LaboratoryDepartment(Base):
    __tablename__ = "lab_departments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "code", name="uq_lab_dept_hosp_code"),
        UniqueConstraint("hospital_id", "lab_department_id", name="uq_lab_dept_hosp_id"),
    )

    lab_department_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class DiagnosticService(Base):
    __tablename__ = "lab_diagnostic_services"
    __table_args__ = (
        UniqueConstraint("hospital_id", "code", name="uq_lab_svc_hosp_code"),
        UniqueConstraint("hospital_id", "service_id", name="uq_lab_svc_hosp_id"),
        CheckConstraint(
            "category IN ('hematology', 'biochemistry', 'general_pathology', 'diagnostic_imaging', 'cardiology_diagnostics', 'other')",
            name="ck_lab_svc_cat",
        ),
        CheckConstraint(
            "result_format IN ('numeric', 'text', 'qualitative', 'structured', 'narrative', 'attachment')",
            name="ck_lab_svc_fmt",
        ),
    )

    service_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    lab_department_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_departments.lab_department_id", ondelete="SET NULL"), nullable=True)
    billing_service_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_service_catalog.service_id", ondelete="SET NULL"), nullable=True)
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    aliases_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="general_pathology")
    description: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    is_panel: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_specimen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_appointment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    turnaround_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    result_format: Mapped[str] = mapped_column(String(24), nullable=False, default="structured")
    patient_instructions: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_schema_json: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    catalog_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class LaboratoryPanelItem(Base):
    __tablename__ = "lab_panel_items"
    __table_args__ = (UniqueConstraint("hospital_id", "panel_service_id", "component_service_id", name="uq_lab_panel_comp"),)

    panel_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    panel_service_id: Mapped[UUID] = mapped_column(ForeignKey("lab_diagnostic_services.service_id", ondelete="CASCADE"), nullable=False)
    component_service_id: Mapped[UUID] = mapped_column(ForeignKey("lab_diagnostic_services.service_id", ondelete="RESTRICT"), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryOrder(Base):
    __tablename__ = "lab_orders"
    __table_args__ = (
        UniqueConstraint("hospital_id", "order_reference", name="uq_lab_order_ref"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_lab_order_idem"),
        CheckConstraint("priority IN ('routine', 'urgent', 'stat')", name="ck_lab_order_priority"),
        CheckConstraint(
            "status IN ('draft', 'ordered', 'scheduled', 'awaiting_registration', 'registered', 'in_progress', 'partially_completed', 'pending_review', 'correction_requested', 'verified', 'released', 'cancelled', 'rejected', 'recollection_requested', 'amendment_pending', 'amended')",
            name="ck_lab_order_status",
        ),
        ForeignKeyConstraint(["hospital_id", "patient_id"], ["patients.hospital_id", "patients.patient_id"], ondelete="RESTRICT"),
        Index("ix_lab_orders_hosp_status_created", "hospital_id", "status", "created_at"),
        Index("ix_lab_orders_hosp_pat", "hospital_id", "patient_id", "created_at"),
    )

    order_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_reference: Mapped[str] = mapped_column(String(40), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True, index=True)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True, index=True)
    ordering_doctor_id: Mapped[UUID | None] = mapped_column(ForeignKey("doctors.doctor_id", ondelete="SET NULL"), nullable=True)
    lab_department_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_departments.lab_department_id", ondelete="SET NULL"), nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="routine")
    clinical_context: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ordered")
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    repeat_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    cancelled_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class LaboratoryOrderItem(Base):
    __tablename__ = "lab_order_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'ordered', 'scheduled', 'awaiting_registration', 'registered', 'in_progress', 'pending_review', 'verified', 'released', 'cancelled', 'rejected', 'recollection_requested', 'amended')",
            name="ck_lab_item_status",
        ),
        Index("ix_lab_items_hosp_order", "hospital_id", "order_id"),
    )

    order_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[UUID] = mapped_column(ForeignKey("lab_diagnostic_services.service_id", ondelete="RESTRICT"), nullable=False)
    service_code_snapshot: Mapped[str] = mapped_column(String(48), nullable=False)
    service_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    is_panel_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_specimen_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    catalog_version_snapshot: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reference_schema_snapshot: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ordered")
    assigned_to_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    billing_charge_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_charges.charge_id", ondelete="SET NULL"), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class DiagnosticResource(Base):
    __tablename__ = "lab_diagnostic_resources"
    __table_args__ = (
        UniqueConstraint("hospital_id", "code", name="uq_lab_res_hosp_code"),
        CheckConstraint("capacity >= 1", name="ck_lab_res_cap_pos"),
        CheckConstraint("working_start_hour >= 0 AND working_end_hour <= 24 AND working_start_hour < working_end_hour", name="ck_lab_res_hours"),
    )

    resource_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    lab_department_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_departments.lab_department_id", ondelete="SET NULL"), nullable=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False, default="room")
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    working_start_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    working_end_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    maintenance_windows_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DiagnosticAppointment(Base):
    __tablename__ = "lab_diagnostic_appointments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_lab_diag_appt_idem"),
        CheckConstraint("attendance_status IN ('scheduled', 'checked_in', 'completed', 'no_show', 'cancelled')", name="ck_lab_appt_status"),
        CheckConstraint("scheduled_start < scheduled_end", name="ck_lab_appt_range"),
    )

    diagnostic_appointment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False, index=True)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    lab_department_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_departments.lab_department_id", ondelete="SET NULL"), nullable=True)
    resource_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_diagnostic_resources.resource_id", ondelete="SET NULL"), nullable=True, index=True)
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attendance_status: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduled")
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class SpecimenRecord(Base):
    __tablename__ = "lab_specimens"
    __table_args__ = (
        UniqueConstraint("hospital_id", "specimen_reference", name="uq_lab_spc_ref"),
        UniqueConstraint("hospital_id", "barcode_value", name="uq_lab_spc_barcode"),
        CheckConstraint(
            "status IN ('registered', 'received', 'in_progress', 'completed', 'rejected', 'recollection_requested', 'cancelled')",
            name="ck_lab_spc_status",
        ),
    )

    specimen_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_id: Mapped[UUID] = mapped_column(ForeignKey("lab_order_items.order_item_id", ondelete="CASCADE"), nullable=False, index=True)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    specimen_reference: Mapped[str] = mapped_column(String(40), nullable=False)
    barcode_value: Mapped[str] = mapped_column(String(64), nullable=False)
    lab_department_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_departments.lab_department_id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registered")
    rejection_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    replacement_for_specimen_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_specimens.specimen_id", ondelete="SET NULL"), nullable=True)
    registered_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    assigned_staff_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class SpecimenStatusHistory(Base):
    __tablename__ = "lab_specimen_history"

    history_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    specimen_id: Mapped[UUID] = mapped_column(ForeignKey("lab_specimens.specimen_id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryResult(Base):
    __tablename__ = "lab_results"
    __table_args__ = (
        UniqueConstraint("hospital_id", "order_item_id", name="uq_lab_res_item"),
        CheckConstraint("status IN ('draft', 'submitted', 'correction_requested', 'verified', 'released', 'amended')", name="ck_lab_res_status"),
    )

    result_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_id: Mapped[UUID] = mapped_column(ForeignKey("lab_order_items.order_item_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    entered_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    submitted_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    reviewer_comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    summary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_flagged_abnormal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class LaboratoryResultComponent(Base):
    __tablename__ = "lab_result_components"
    __table_args__ = (CheckConstraint("value_type IN ('numeric', 'text', 'qualitative')", name="ck_lab_comp_vtype"),)

    component_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    result_id: Mapped[UUID] = mapped_column(ForeignKey("lab_results.result_id", ondelete="CASCADE"), nullable=False, index=True)
    component_code: Mapped[str] = mapped_column(String(48), nullable=False)
    component_name: Mapped[str] = mapped_column(String(160), nullable=False)
    value_type: Mapped[str] = mapped_column(String(16), nullable=False, default="numeric")
    numeric_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    text_value: Mapped[str | None] = mapped_column(String(500), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(48), nullable=True)
    reference_range_text: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reference_source: Mapped[str | None] = mapped_column(String(160), nullable=True)
    flag: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryResultVersion(Base):
    __tablename__ = "lab_result_versions"
    __table_args__ = (UniqueConstraint("hospital_id", "result_id", "version_number", name="uq_lab_res_ver"),)

    result_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    result_id: Mapped[UUID] = mapped_column(ForeignKey("lab_results.result_id", ondelete="CASCADE"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    change_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryReport(Base):
    __tablename__ = "lab_reports"
    __table_args__ = (
        UniqueConstraint("hospital_id", "report_reference", name="uq_lab_rpt_ref"),
        UniqueConstraint("hospital_id", "order_id", name="uq_lab_rpt_order"),
        CheckConstraint("status IN ('draft', 'verified', 'released', 'amended', 'superseded')", name="ck_lab_rpt_status"),
    )

    report_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True, index=True)
    report_reference: Mapped[str] = mapped_column(String(40), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="released")
    released_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class LaboratoryReportVersion(Base):
    __tablename__ = "lab_report_versions"
    __table_args__ = (
        UniqueConstraint("hospital_id", "report_id", "version_number", name="uq_lab_rpt_ver"),
        CheckConstraint("status IN ('draft', 'correction_requested', 'verified', 'released', 'superseded')", name="ck_lab_rpt_ver_status"),
    )

    report_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    report_id: Mapped[UUID] = mapped_column(ForeignKey("lab_reports.report_id", ondelete="CASCADE"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="released")
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    diff_json: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    amendment_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    requested_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    verified_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    released_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryAttachment(Base):
    __tablename__ = "lab_attachments"
    __table_args__ = (CheckConstraint("content_type IN ('application/pdf', 'image/png', 'image/jpeg')", name="ck_lab_att_mime"),)

    attachment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False, index=True)
    order_item_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_order_items.order_item_id", ondelete="CASCADE"), nullable=True)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False)
    uploaded_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LaboratoryAlert(Base):
    __tablename__ = "lab_alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('info', 'high', 'critical')", name="ck_lab_alert_sev"),
        CheckConstraint("status IN ('created', 'acknowledged', 'escalated', 'resolved')", name="ck_lab_alert_status"),
        Index("ix_lab_alerts_hosp_status", "hospital_id", "status", "created_at"),
    )

    alert_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False, index=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("lab_orders.order_id", ondelete="CASCADE"), nullable=False, index=True)
    report_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_reports.report_id", ondelete="SET NULL"), nullable=True)
    report_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("lab_report_versions.report_version_id", ondelete="SET NULL"), nullable=True)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="high")
    alert_code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(String(400), nullable=False)
    assigned_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="created")
    delivery_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    acknowledged_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_comment: Mapped[str | None] = mapped_column(String(400), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
