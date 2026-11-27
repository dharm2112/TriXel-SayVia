import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.config import Settings
from app.models import StaffSession


SESSION_COOKIE_NAME = "voicecare_session"
CSRF_COOKIE_NAME = "voicecare_csrf"
DEVELOPMENT_ISSUER = "urn:voicecare:development"
DEVELOPMENT_SUBJECT = "local-developer"


def create_session(settings: Settings, user_id: UUID) -> tuple[StaffSession, str, str]:
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    session = StaffSession(
        user_id=user_id,
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        expires_at=datetime.now(timezone.utc)
        + timedelta(minutes=settings.session_ttl_minutes),
    )
    return session, token, csrf_token
