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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class QueueEntry(Base):
    __tablename__ = "queue_entries"
    __table_args__ = (
        UniqueConstraint(
            "hospital_id",
            "queue_date",
            "token_sequence",
            name="uq_queue_entries_hospital_date_seq",
        ),
        UniqueConstraint(
            "hospital_id",
            "queue_date",
            "token_number",
            name="uq_queue_entries_hospital_date_token",
        ),
        UniqueConstraint(
            "appointment_id",
            name="uq_queue_entries_appointment",
        ),
        CheckConstraint(
            "status IN ('scheduled', 'checked_in', 'waiting', 'called', 'serving', 'completed', 'cancelled', 'no_show', 'skipped', 'rescheduled')",
            name="ck_queue_entries_status",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.patient_id"],
            ondelete="RESTRICT",
        ),
        Index(
            "ix_queue_entries_hospital_date_status",
            "hospital_id",
            "queue_date",
            "status",
            "token_sequence",
        ),
        Index(
            "ix_queue_entries_hospital_doctor_date_status",
            "hospital_id",
            "doctor_id",
            "queue_date",
            "status",
            "token_sequence",
        ),
    )

    queue_entry_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    appointment_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("appointments.appointment_id", ondelete="CASCADE"),
        nullable=True,
    )
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    queue_date: Mapped[date] = mapped_column(Date, nullable=False)
    token_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    token_number: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="waiting")
    clinic_session_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    queue_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    serving_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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


class QueueControlState(Base):
    __tablename__ = "queue_control_states"
    __table_args__ = (
        UniqueConstraint(
            "hospital_id",
            "doctor_id",
            "queue_date",
            name="uq_queue_control_hospital_doctor_date",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "doctor_id"],
            ["doctors.hospital_id", "doctors.doctor_id"],
            ondelete="CASCADE",
        ),
    )

    control_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    queue_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pause_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    default_consult_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
