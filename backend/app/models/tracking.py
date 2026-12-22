"""Phase 2 models for private tracking credentials, sessions, email verification, and outbox."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AppointmentTrackingCredential(Base):
    __tablename__ = "appointment_tracking_credentials"
    __table_args__ = (
        UniqueConstraint("appointment_id", name="uq_tracking_cred_appointment"),
        UniqueConstraint("hospital_id", "tracking_reference", name="uq_tracking_cred_hospital_ref"),
        UniqueConstraint("token_hash", name="uq_tracking_cred_token_hash"),
        Index("ix_tracking_cred_hospital_ref", "hospital_id", "tracking_reference"),
    )

    credential_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    tracking_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class TrackingSession(Base):
    __tablename__ = "tracking_sessions"
    __table_args__ = (
        UniqueConstraint("session_token_hash", name="uq_tracking_session_hash"),
        Index("ix_tracking_session_appt", "hospital_id", "appointment_id"),
    )

    tracking_session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    session_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AppointmentNotificationPreference(Base):
    __tablename__ = "appointment_notification_preferences"
    __table_args__ = (
        UniqueConstraint("appointment_id", name="uq_notif_pref_appointment"),
        Index("ix_notif_pref_hospital_patient", "hospital_id", "patient_id"),
    )

    preference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    consent_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locale: Mapped[str] = mapped_column(String(16), nullable=False, default="en-IN")
    notification_cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    near_turn_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class EmailVerificationChallenge(Base):
    __tablename__ = "email_verification_challenges"
    __table_args__ = (
        Index("ix_email_verif_appt_created", "hospital_id", "appointment_id", "created_at"),
    )

    challenge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("event_key", name="uq_notification_outbox_event_key"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'sent', 'suppressed', 'failed')",
            name="ck_notification_outbox_status",
        ),
        Index("ix_notification_outbox_pending", "status", "next_attempt_at"),
        Index("ix_notification_outbox_hospital_appt", "hospital_id", "appointment_id"),
    )

    outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="email")
    recipient_email: Mapped[str] = mapped_column(String(320), nullable=False)
    locale: Mapped[str] = mapped_column(String(16), nullable=False, default="en-IN")
    notification_cycle: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    patients_ahead_at_enqueue: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(240), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TrackingRecoveryChallenge(Base):
    __tablename__ = "tracking_recovery_challenges"
    __table_args__ = (
        Index("ix_tracking_recovery_hospital_email", "hospital_id", "email", "created_at"),
    )

    challenge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class WebSocketTicket(Base):
    __tablename__ = "ws_tickets"
    __table_args__ = (
        UniqueConstraint("ticket_hash", name="uq_ws_tickets_hash"),
        Index("ix_ws_tickets_expires", "expires_at"),
    )

    ticket_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"), nullable=True)
    doctor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    audience: Mapped[str] = mapped_column(String(32), nullable=False, default="patient")
    staff_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="CASCADE"), nullable=True)
    staff_session_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_sessions.session_id", ondelete="CASCADE"), nullable=True)
    role: Mapped[str | None] = mapped_column(String(48), nullable=True)
    ticket_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
