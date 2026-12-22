from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class VoiceConversationSession(Base):
    __tablename__ = "voice_conversation_sessions"
    __table_args__ = (
        CheckConstraint(
            "locale IN ('gu-IN', 'hi-IN', 'en-IN')",
            name="ck_voice_sessions_locale",
        ),
        Index("ix_voice_sessions_hospital_expires", "hospital_id", "expires_at"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    staff_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("staff_users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    locale: Mapped[str] = mapped_column(String(16), nullable=False)
    consent_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    turns: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    booking_state: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VoicePendingEmail(Base):
    """Durable, single-use, hospital/session-scoped pending email reference for voice enrollment."""

    __tablename__ = "voice_pending_emails"
    __table_args__ = (
        Index("ix_voice_pending_emails_expires", "expires_at"),
        Index("ix_voice_pending_emails_session", "hospital_id", "voice_session_id"),
    )

    pending_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
    )
    voice_session_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("voice_conversation_sessions.session_id", ondelete="CASCADE"),
        nullable=True,
    )
    appointment_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("appointments.appointment_id", ondelete="CASCADE"),
        nullable=True,
    )
    ref_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    email_value: Mapped[str] = mapped_column(String(320), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
