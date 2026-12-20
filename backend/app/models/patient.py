from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (
        UniqueConstraint("hospital_id", "patient_id", name="uq_patients_hospital_patient"),
        UniqueConstraint("hospital_id", "medical_record_number", name="uq_patients_hospital_mrn"),
        UniqueConstraint(
            "hospital_id",
            "full_name_key",
            "date_of_birth",
            "mobile_number",
            name="uq_patients_duplicate_identity",
        ),
        CheckConstraint(
            "gender IN ('female', 'male', 'non_binary', 'other', 'prefer_not_to_say')",
            name="ck_patients_gender",
        ),
        CheckConstraint("status IN ('active', 'inactive')", name="ck_patients_status"),
        CheckConstraint(
            "identity_verification_status IN ('verified', 'unverified_voice', 'pending_review')",
            name="ck_patients_identity_verification_status",
        ),
        Index("ix_patients_hospital_name_key", "hospital_id", "full_name_key"),
        Index("ix_patients_hospital_mobile", "hospital_id", "mobile_number"),
    )

    patient_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    full_name_key: Mapped[str] = mapped_column(String(160), nullable=False)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    reported_age_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    age_observed_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    identity_verification_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="pending_review",
    )
    gender: Mapped[str] = mapped_column(String(32), nullable=False)
    mobile_number: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    address: Mapped[str | None] = mapped_column(String(500))
    emergency_contact_name: Mapped[str | None] = mapped_column(String(160))
    emergency_contact_mobile: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    medical_record_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reconciled_into_patient_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("patients.patient_id", ondelete="SET NULL"),
        nullable=True,
    )
    verified_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("staff_users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class AppointmentSlot(Base):
    __tablename__ = "appointment_slots"
    __table_args__ = (
        UniqueConstraint("hospital_id", "slot_id", name="uq_appointment_slots_hospital_slot"),
        UniqueConstraint(
            "hospital_id",
            "doctor_id",
            "slot_id",
            name="uq_appointment_slots_hospital_doctor_slot",
        ),
        UniqueConstraint(
            "hospital_id",
            "doctor_id",
            "starts_at",
            name="uq_appointment_slots_doctor_start",
        ),
        CheckConstraint("starts_at < ends_at", name="ck_appointment_slots_valid_range"),
        CheckConstraint(
            "status IN ('available', 'booked', 'unavailable')",
            name="ck_appointment_slots_status",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="RESTRICT",
        ),
        Index(
            "ix_appointment_slots_hospital_start_status",
            "hospital_id",
            "starts_at",
            "status",
        ),
    )

    slot_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="available")
    is_demo_schedule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'cancelled', 'completed', 'no_show')",
            name="ck_appointments_status",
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
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id", "slot_id"],
            [
                "appointment_slots.hospital_id",
                "appointment_slots.doctor_id",
                "appointment_slots.slot_id",
            ],
            ondelete="RESTRICT",
        ),
        Index(
            "uq_appointments_active_slot",
            "slot_id",
            unique=True,
            sqlite_where=text("status IN ('scheduled', 'confirmed')"),
            postgresql_where=text("status IN ('scheduled', 'confirmed')"),
        ),
        Index(
            "ix_appointments_hospital_patient_created",
            "hospital_id",
            "patient_id",
            "created_at",
        ),
        Index(
            "ix_appointments_hospital_start_status",
            "hospital_id",
            "starts_at",
            "status",
        ),
    )

    appointment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    slot_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled")
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("staff_users.user_id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class BookingIdempotencyKey(Base):
    __tablename__ = "booking_idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "hospital_id",
            "scope",
            "idempotency_key",
            name="uq_booking_idempotency_key",
        ),
        CheckConstraint("scope IN ('staff', 'voice')", name="ck_booking_idempotency_scope"),
        ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.hospital_id"],
            ondelete="CASCADE",
        ),
    )

    idempotency_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    voice_session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(
        ForeignKey("appointments.appointment_id", ondelete="CASCADE"),
        nullable=False,
    )
    token_number: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
