"""Phase 4 models: medication catalog, dictation drafts, prescriptions, items, and immutable versions."""

from __future__ import annotations

from datetime import datetime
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
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MedicationCatalog(Base):
    __tablename__ = "medication_catalog"
    __table_args__ = (
        UniqueConstraint("hospital_id", "generic_name", name="uq_med_catalog_hospital_generic"),
        Index("ix_med_catalog_hospital_active", "hospital_id", "is_active"),
    )

    catalog_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    generic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand_names: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    available_formulations: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    available_strengths: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    default_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="mg")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    source_provenance: Mapped[str] = mapped_column(String(64), nullable=False, default="hospital_catalog")
    catalog_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DictationDraft(Base):
    __tablename__ = "dictation_drafts"
    __table_args__ = (Index("ix_dictation_drafts_encounter", "hospital_id", "encounter_id"),)

    dictation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    locale: Mapped[str] = mapped_column(String(16), nullable=False, default="en-IN")
    raw_transcript: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="transcribed")  # transcribed, extracted, applied, discarded
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class Prescription(Base):
    __tablename__ = "prescriptions"
    __table_args__ = (
        UniqueConstraint("hospital_id", "prescription_reference", name="uq_prescriptions_hospital_ref"),
        CheckConstraint(
            "status IN ('draft', 'awaiting_review', 'approved', 'superseded', 'cancelled')",
            name="ck_prescriptions_status",
        ),
        ForeignKeyConstraint(["hospital_id", "patient_id"], ["patients.hospital_id", "patients.patient_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["hospital_id", "doctor_id"], ["doctors.hospital_id", "doctors.doctor_id"], ondelete="RESTRICT"),
        Index("ix_prescriptions_hospital_patient", "hospital_id", "patient_id", "created_at"),
        Index("ix_prescriptions_hospital_encounter", "hospital_id", "encounter_id"),
    )

    prescription_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    prescription_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cancellation_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PrescriptionItem(Base):
    __tablename__ = "prescription_items"
    __table_args__ = (Index("ix_prescription_items_rx", "prescription_id", "sort_order"),)

    item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    prescription_id: Mapped[UUID] = mapped_column(ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False)
    medication_catalog_id: Mapped[UUID | None] = mapped_column(ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"), nullable=True)
    medication_name: Mapped[str] = mapped_column(String(200), nullable=False)
    generic_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    formulation: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strength: Mapped[str | None] = mapped_column(String(32), nullable=True)
    strength_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dose: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dose_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timing: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    as_needed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_limit: Mapped[str | None] = mapped_column(String(120), nullable=True)
    patient_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    additional_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_dictated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    is_unverified_medication: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    uncertain_flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    field_reviews: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    clinician_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class PrescriptionVersion(Base):
    __tablename__ = "prescription_versions"
    __table_args__ = (
        UniqueConstraint("prescription_id", "version_number", name="uq_prescription_version"),
        Index("ix_prescription_versions_rx", "prescription_id", "version_number"),
    )

    version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    prescription_id: Mapped[UUID] = mapped_column(ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status_at_version: Mapped[str] = mapped_column(String(24), nullable=False, default="approved")
    amendment_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
