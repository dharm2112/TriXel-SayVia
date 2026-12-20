"""Phase 3 models: doctor-staff mapping, patient reconciliation, clinical encounters, notes, vitals, allergies, conditions, medications, and follow-ups."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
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


class DoctorStaffAssignment(Base):
    """Maps an authenticated StaffUser (role=doctor) to a hospital's directory Doctor record."""

    __tablename__ = "doctor_staff_assignments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "user_id", name="uq_doctor_staff_hospital_user"),
        UniqueConstraint("hospital_id", "doctor_id", name="uq_doctor_staff_hospital_doctor"),
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="CASCADE",
        ),
    )

    assignment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=False)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    assigned_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PatientReconciliationEvent(Base):
    """Audited provenance when verifying or linking a provisional patient record to a canonical file."""

    __tablename__ = "patient_reconciliation_events"
    __table_args__ = (
        Index("ix_patient_reconcil_hospital_target", "hospital_id", "target_patient_id"),
    )

    reconciliation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    source_patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    target_patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)  # verified_new, linked_existing, escalated
    reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    performed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Encounter(Base):
    """Canonical clinical visit/consultation record linked to a patient, doctor, and optional appointment."""

    __tablename__ = "encounters"
    __table_args__ = (
        UniqueConstraint("appointment_id", name="uq_encounters_appointment"),
        CheckConstraint(
            "encounter_type IN ('new_consultation', 'follow_up', 'walk_in', 'referral')",
            name="ck_encounters_type",
        ),
        CheckConstraint(
            "status IN ('in_progress', 'draft', 'awaiting_review', 'finalized', 'amended', 'cancelled')",
            name="ck_encounters_status",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.patient_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_encounters_hospital_patient_started", "hospital_id", "patient_id", "started_at"),
        Index("ix_encounters_hospital_doctor_status", "hospital_id", "doctor_id", "status"),
    )

    encounter_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.department_id", ondelete="RESTRICT"), nullable=False)
    encounter_type: Mapped[str] = mapped_column(String(32), nullable=False, default="new_consultation")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="in_progress")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    finalized_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ClinicalNote(Base):
    """Structured clinical documentation for an encounter (mutable only while draft/in_progress)."""

    __tablename__ = "clinical_notes"
    __table_args__ = (
        UniqueConstraint("encounter_id", name="uq_clinical_notes_encounter"),
    )

    note_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False)
    chief_complaint: Mapped[str | None] = mapped_column(Text, nullable=True)
    presenting_history: Mapped[str | None] = mapped_column(Text, nullable=True)
    past_medical_history: Mapped[str | None] = mapped_column(Text, nullable=True)
    examination_findings: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagnosis: Mapped[str | None] = mapped_column(Text, nullable=True)
    management_plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    patient_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    finding_provenance: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    is_finalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ClinicalNoteVersion(Base):
    """Immutable snapshot of finalized and amended clinical notes."""

    __tablename__ = "clinical_note_versions"
    __table_args__ = (
        UniqueConstraint("encounter_id", "version_number", name="uq_clinical_note_version"),
        Index("ix_clinical_note_versions_encounter", "encounter_id", "version_number"),
    )

    version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    amendment_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    author_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PatientAllergy(Base):
    """Explicit allergy record distinguishing unknown, not_assessed, patient_reported, clinician_confirmed, no_known_allergies."""

    __tablename__ = "patient_allergies"
    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('unknown', 'not_assessed', 'patient_reported', 'clinician_confirmed', 'explicit_negative')",
            name="ck_patient_allergies_status",
        ),
        Index("ix_patient_allergies_hospital_patient", "hospital_id", "patient_id"),
    )

    allergy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    substance: Mapped[str] = mapped_column(String(160), nullable=False)
    reaction: Mapped[str | None] = mapped_column(String(240), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="clinician_confirmed")
    recorded_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PatientCondition(Base):
    __tablename__ = "patient_conditions"
    __table_args__ = (Index("ix_patient_conditions_hospital_patient", "hospital_id", "patient_id"),)

    condition_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    clinical_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="clinician_confirmed")
    recorded_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PatientMedicationHistory(Base):
    __tablename__ = "patient_medication_history"
    __table_args__ = (Index("ix_patient_meds_hospital_patient", "hospital_id", "patient_id"),)

    medication_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    medication_name: Mapped[str] = mapped_column(String(200), nullable=False)
    dosage_text: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="patient_reported")
    recorded_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PatientVital(Base):
    """Clinician-entered structured vitals with explicit units and provenance."""

    __tablename__ = "patient_vitals"
    __table_args__ = (Index("ix_patient_vitals_hospital_patient_recorded", "hospital_id", "patient_id", "recorded_at"),)

    vital_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    systolic_bp_mmhg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diastolic_bp_mmhg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heart_rate_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    spo2_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    respiratory_rate_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    bmi_kg_m2: Mapped[float | None] = mapped_column(Float, nullable=True)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="clinician_confirmed")
    recorded_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FollowUp(Base):
    __tablename__ = "follow_ups"
    __table_args__ = (
        Index("ix_follow_ups_hospital_doctor_date", "hospital_id", "doctor_id", "suggested_date"),
        Index("ix_follow_ups_hospital_patient", "hospital_id", "patient_id"),
    )

    follow_up_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    doctor_id: Mapped[UUID] = mapped_column(ForeignKey("doctors.doctor_id", ondelete="CASCADE"), nullable=False)
    department_id: Mapped[UUID] = mapped_column(ForeignKey("departments.department_id", ondelete="RESTRICT"), nullable=False)
    recommended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    suggested_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    interval_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(400), nullable=True)
    patient_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")  # pending, booked, completed, dismissed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
