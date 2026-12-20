import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models import VoiceConversationSession
from app.schemas import AssistantLanguage

IDLE_TTL = timedelta(minutes=15)
ABSOLUTE_TTL = timedelta(minutes=60)
MAX_SESSION_TURNS = 10
MAX_TURN_TEXT_CHARS = 500


class VoiceSessionError(Exception):
    pass


class VoiceSessionConsentRequired(VoiceSessionError):
    pass


class VoiceSessionExpiredOrInvalid(VoiceSessionError):
    pass


def hash_capability_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_voice_session(
    db: Session,
    *,
    hospital_id: UUID,
    locale: AssistantLanguage,
    consent_acknowledged: bool,
    staff_user_id: UUID | None = None,
    now: datetime | None = None,
) -> tuple[VoiceConversationSession, str]:
    if not consent_acknowledged:
        raise VoiceSessionConsentRequired("Recording or assistant consent is required.")

    current_time = now or datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    session = VoiceConversationSession(
        hospital_id=hospital_id,
        staff_user_id=staff_user_id,
        token_hash=hash_capability_token(token),
        locale=locale.value,
        consent_acknowledged=True,
        turns=[],
        created_at=current_time,
        last_used_at=current_time,
        expires_at=current_time + ABSOLUTE_TTL,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session, token


def get_active_voice_session(
    db: Session,
    *,
    token: str,
    hospital_id: UUID,
    staff_user_id: UUID | None = None,
    now: datetime | None = None,
) -> VoiceConversationSession:
    stripped = token.strip()
    if not stripped:
        raise VoiceSessionExpiredOrInvalid("Voice session token is missing.")

    token_hash = hash_capability_token(stripped)
    session = db.scalar(
        select(VoiceConversationSession).where(
            VoiceConversationSession.token_hash == token_hash,
            VoiceConversationSession.hospital_id == hospital_id,
        )
    )
    if session is None or session.cleared_at is not None:
        raise VoiceSessionExpiredOrInvalid("Voice session is invalid or has been cleared.")

    if session.staff_user_id is not None and session.staff_user_id != staff_user_id:
        raise VoiceSessionExpiredOrInvalid("Voice session does not belong to this user.")

    current_time = now or datetime.now(timezone.utc)
    if current_time >= _as_utc(session.expires_at):
        raise VoiceSessionExpiredOrInvalid("Voice session has expired.")
    if current_time >= _as_utc(session.last_used_at) + IDLE_TTL:
        raise VoiceSessionExpiredOrInvalid("Voice session has timed out due to inactivity.")

    return session


def record_voice_turn(
    db: Session,
    *,
    session: VoiceConversationSession,
    text: str,
    locale: AssistantLanguage,
    role: Literal["user", "assistant"] = "user",
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(timezone.utc)
    turns = list(session.turns or [])
    turns.append(
        {
            "role": role,
            "text": text.strip()[:MAX_TURN_TEXT_CHARS],
            "locale": locale.value,
        }
    )
    if len(turns) > MAX_SESSION_TURNS:
        turns = turns[-MAX_SESSION_TURNS:]
    session.turns = turns
    session.locale = locale.value
    session.last_used_at = current_time
    db.add(session)
    db.commit()


_SENSITIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\bSV-\d{4}-[A-Z0-9]{4,10}\b"), "[REDACTED_REF]"),
    (re.compile(r"\b\d{6}\b"), "[REDACTED_CODE]"),
    (re.compile(r"\b[A-Za-z0-9_-]{28,}\b"), "[REDACTED_TOKEN]"),
]


def redact_sensitive_voice_text(raw: str) -> str:
    cleaned = raw.strip()[:MAX_TURN_TEXT_CHARS]
    for pat, repl in _SENSITIVE_PATTERNS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned


def record_voice_exchange(
    db: Session,
    *,
    session: VoiceConversationSession,
    user_text: str,
    assistant_text: str,
    locale: AssistantLanguage,
    booking_state: dict[str, object] | None = None,
    now: datetime | None = None,
) -> None:
    current_time = now or datetime.now(timezone.utc)
    turns = list(session.turns or [])
    for role, raw_text in (("user", user_text), ("assistant", assistant_text)):
        cleaned = redact_sensitive_voice_text(raw_text)
        if cleaned:
            turns.append({"role": role, "text": cleaned, "locale": locale.value})
    if len(turns) > MAX_SESSION_TURNS:
        turns = turns[-MAX_SESSION_TURNS:]
    session.turns = turns
    if booking_state is not None:
        sanitized_state = {
            k: v
            for k, v in booking_state.items()
            if k not in {"tracking_secret", "pending_email", "masked_email", "email_otp", "recovery_secret"}
        }
        session.booking_state = sanitized_state
    session.locale = locale.value
    session.last_used_at = current_time
    db.add(session)
    db.commit()


def clear_voice_session(
    db: Session,
    *,
    token: str,
    hospital_id: UUID,
    staff_user_id: UUID | None = None,
    now: datetime | None = None,
) -> None:
    session = get_active_voice_session(
        db,
        token=token,
        hospital_id=hospital_id,
        staff_user_id=staff_user_id,
        now=now,
    )
    current_time = now or datetime.now(timezone.utc)
    session.turns = []
    session.booking_state = {}
    session.cleared_at = current_time
    db.add(session)
    db.commit()


def cleanup_expired_voice_sessions(
    db: Session,
    *,
    hospital_id: UUID | None = None,
    now: datetime | None = None,
) -> int:
    current_time = now or datetime.now(timezone.utc)
    idle_cutoff = current_time - IDLE_TTL
    stmt = delete(VoiceConversationSession).where(
        or_(
            VoiceConversationSession.cleared_at.is_not(None),
            VoiceConversationSession.expires_at <= current_time,
            VoiceConversationSession.last_used_at <= idle_cutoff,
        )
    )
    if hospital_id is not None:
        stmt = stmt.where(VoiceConversationSession.hospital_id == hospital_id)
    result = db.execute(stmt.execution_options(synchronize_session=False))
    db.commit()
    return int(result.rowcount or 0)
