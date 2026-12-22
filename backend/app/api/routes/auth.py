import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.dependencies import AuthenticatedStaff, get_authenticated_staff
from app.auth.passwords import (
    hash_password,
    needs_rehash,
    validate_password_strength,
    verify_password,
)
from app.auth.permissions import StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, create_session
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Hospital, HospitalMembership, StaffSession, StaffUser
from app.schemas import (
    AuthLoginRequest,
    AuthPasswordChangeRequest,
    MembershipSummary,
    StaffIdentityResponse,
)
from app.services.audit import record_audit_event
from app.services.rate_limit import InMemoryRateLimiter

router = APIRouter(prefix="/auth", tags=["authentication"])

# Note: InMemoryRateLimiter is process-local. Multi-instance deployments behind a
# load balancer should back login throttling with a shared store (e.g., Redis) or
# edge WAF rate limiting in addition to this per-worker limiter.
_login_rate_limiter = InMemoryRateLimiter(
    max_requests=get_settings().login_rate_limit_max_attempts,
    window_seconds=get_settings().login_rate_limit_window_seconds,
)


def reset_login_rate_limiter_for_tests(
    *,
    max_requests: int = 5,
    window_seconds: int = 300,
) -> None:
    """Reset the in-memory login rate limiter for deterministic test runs."""
    global _login_rate_limiter
    _login_rate_limiter = InMemoryRateLimiter(
        max_requests=max_requests,
        window_seconds=window_seconds,
    )


def _client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if forwarded_for:
        return forwarded_for
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _set_session_cookies(
    response: Response,
    settings: Settings,
    token: str,
    csrf_token: str,
) -> None:
    max_age = settings.session_ttl_minutes * 60
    samesite = "none" if settings.session_cookie_secure else "lax"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite=samesite,
        path="/api/v1",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.session_cookie_secure,
        samesite=samesite,
        path="/",
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    samesite = "none" if settings.session_cookie_secure else "lax"
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/api/v1",
        secure=settings.session_cookie_secure,
        samesite=samesite,
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        secure=settings.session_cookie_secure,
        samesite=samesite,
    )


def _require_csrf_header(request: Request, db: Session, user_id) -> None:
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_header = request.headers.get("X-CSRF-Token")
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            actor_user_id=user_id,
            reason_code="CSRF_VALIDATION_FAILED",
        )
        db.commit()
        raise HTTPException(
            status_code=403,
            detail={"code": "CSRF_VALIDATION_FAILED", "message": "Request could not be verified."},
        )


def _active_memberships_for_user(db: Session, user_id) -> list[MembershipSummary]:
    rows = db.execute(
        select(HospitalMembership, Hospital)
        .join(Hospital, Hospital.hospital_id == HospitalMembership.hospital_id)
        .where(
            HospitalMembership.user_id == user_id,
            HospitalMembership.is_active.is_(True),
            Hospital.is_active.is_(True),
        )
        .order_by(Hospital.name)
    ).all()
    return [
        MembershipSummary(
            membership_id=membership.membership_id,
            hospital_id=hospital.hospital_id,
            hospital_name=hospital.name,
            role=StaffRole(membership.role),
            is_active=membership.is_active,
        )
        for membership, hospital in rows
    ]


@router.post("/login", response_model=StaffIdentityResponse)
def login(
    body: AuthLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StaffIdentityResponse:
    normalized_email = str(body.email).strip().lower()
    ip_key = f"ip:{_client_ip(request)}"
    email_key = f"email:{normalized_email}"

    if not _login_rate_limiter.check(ip_key) or not _login_rate_limiter.check(email_key):
        record_audit_event(
            db,
            "auth.login.rate_limited",
            "failure",
            reason_code="LOGIN_RATE_LIMITED",
        )
        db.commit()
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMIT_EXCEEDED",
                "message": "Too many sign-in attempts. Please wait and try again.",
            },
        )

    user = db.scalar(
        select(StaffUser).where(func.lower(StaffUser.email) == normalized_email)
    )
    password_ok = verify_password(user.password_hash if user is not None else None, body.password)
    memberships = (
        _active_memberships_for_user(db, user.user_id)
        if user is not None and user.is_active and password_ok
        else []
    )

    if user is None or not user.is_active or not password_ok or not memberships:
        record_audit_event(
            db,
            "auth.login.failed",
            "failure",
            actor_user_id=user.user_id if user is not None else None,
            reason_code="INVALID_CREDENTIALS",
        )
        db.commit()
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Invalid email or password.",
            },
        )

    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    session, token, csrf_token = create_session(settings, user.user_id)
    db.add(session)
    record_audit_event(
        db,
        "auth.login.succeeded",
        "success",
        hospital_id=memberships[0].hospital_id,
        actor_user_id=user.user_id,
    )
    db.commit()

    _set_session_cookies(response, settings, token, csrf_token)
    return StaffIdentityResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        email=user.email,
        memberships=memberships,
    )


@router.get("/me", response_model=StaffIdentityResponse)
def get_current_identity(
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
    db: Session = Depends(get_db),
) -> StaffIdentityResponse:
    memberships = _active_memberships_for_user(db, authenticated.user.user_id)
    return StaffIdentityResponse(
        user_id=authenticated.user.user_id,
        display_name=authenticated.user.display_name,
        email=authenticated.user.email,
        memberships=memberships,
    )


@router.post("/password/change")
def change_password(
    body: AuthPasswordChangeRequest,
    request: Request,
    db: Session = Depends(get_db),
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
) -> dict[str, str]:
    _require_csrf_header(request, db, authenticated.user.user_id)

    if not verify_password(authenticated.user.password_hash, body.current_password):
        record_audit_event(
            db,
            "auth.password.change_failed",
            "failure",
            actor_user_id=authenticated.user.user_id,
            reason_code="INVALID_CURRENT_PASSWORD",
        )
        db.commit()
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_CREDENTIALS",
                "message": "Current password is incorrect.",
            },
        )

    try:
        validate_password_strength(body.new_password)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "WEAK_PASSWORD", "message": str(exc)},
        ) from exc

    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "PASSWORD_UNCHANGED",
                "message": "New password must differ from your current password.",
            },
        )

    now = datetime.now(timezone.utc)
    authenticated.user.password_hash = hash_password(body.new_password)
    db.execute(
        update(StaffSession)
        .where(
            StaffSession.user_id == authenticated.user.user_id,
            StaffSession.session_id != authenticated.session.session_id,
            StaffSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    record_audit_event(
        db,
        "auth.password.changed",
        "success",
        actor_user_id=authenticated.user.user_id,
    )
    db.commit()
    return {"status": "password_updated"}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    _require_csrf_header(request, db, authenticated.user.user_id)

    authenticated.session.revoked_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "auth.logout",
        "success",
        actor_user_id=authenticated.user.user_id,
    )
    db.commit()
    _clear_session_cookies(response, settings)
    return {"status": "signed_out"}
