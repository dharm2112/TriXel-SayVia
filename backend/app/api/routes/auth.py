import hmac
from datetime import datetime, timezone

import httpx
from authlib.integrations.starlette_client.apps import StarletteOAuth2App
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    AuthenticatedStaff,
    get_authenticated_staff,
)
from app.auth.sessions import (
    CSRF_COOKIE_NAME,
    DEVELOPMENT_ISSUER,
    DEVELOPMENT_SUBJECT,
    SESSION_COOKIE_NAME,
    create_session,
)
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Hospital, HospitalMembership, StaffUser
from app.schemas import MembershipSummary, StaffIdentityResponse
from app.services.audit import record_audit_event

router = APIRouter(prefix="/auth", tags=["staff authentication"])


def _oidc_client(settings: Settings) -> StarletteOAuth2App:
    oauth = OAuth()
    oauth.register(
        name="voicecare",
        server_metadata_url=settings.oidc_discovery_url,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret,
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth.voicecare


def _set_session_cookies(
    response: Response,
    settings: Settings,
    session_token: str,
    csrf_token: str,
) -> None:
    max_age = settings.session_ttl_minutes * 60
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/api/v1",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )


def _staff_identity(db: Session, user: StaffUser) -> StaffIdentityResponse:
    memberships = db.execute(
        select(HospitalMembership, Hospital.name)
        .join(Hospital, Hospital.hospital_id == HospitalMembership.hospital_id)
        .where(
            HospitalMembership.user_id == user.user_id,
            HospitalMembership.is_active.is_(True),
            Hospital.is_active.is_(True),
        )
        .order_by(Hospital.name)
    ).all()
    return StaffIdentityResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        email=user.email,
        memberships=[
            MembershipSummary(
                membership_id=membership.membership_id,
                hospital_id=membership.hospital_id,
                hospital_name=hospital_name,
                role=membership.role,
                is_active=membership.is_active,
            )
            for membership, hospital_name in memberships
        ],
    )


@router.get("/oidc/login")
async def oidc_login(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if settings.auth_mode != "oidc":
        raise HTTPException(
            status_code=404,
            detail={"code": "OIDC_NOT_ENABLED", "message": "OIDC login is not enabled."},
        )
    try:
        return await _oidc_client(settings).authorize_redirect(
            request,
            redirect_uri=settings.oidc_redirect_uri,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "IDENTITY_PROVIDER_UNAVAILABLE",
                "message": "Staff sign-in is temporarily unavailable.",
            },
        ) from exc


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if settings.auth_mode != "oidc":
        raise HTTPException(
            status_code=404,
            detail={"code": "OIDC_NOT_ENABLED", "message": "OIDC login is not enabled."},
        )

    try:
        token = await _oidc_client(settings).authorize_access_token(request)
    except (OAuthError, JoseError) as exc:
        record_audit_event(
            db,
            "login.failed",
            "failure",
            reason_code="OIDC_PROVIDER_REJECTED",
        )
        raise HTTPException(
            status_code=401,
            detail={"code": "LOGIN_FAILED", "message": "Staff sign-in could not be completed."},
        ) from exc
    except httpx.HTTPError as exc:
        record_audit_event(
            db,
            "login.failed",
            "failure",
            reason_code="OIDC_PROVIDER_UNAVAILABLE",
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "IDENTITY_PROVIDER_UNAVAILABLE",
                "message": "Staff sign-in is temporarily unavailable.",
            },
        ) from exc

    claims = token.get("userinfo")
    subject = claims.get("sub") if claims is not None else None
    if not isinstance(subject, str) or not subject:
        record_audit_event(
            db,
            "login.failed",
            "failure",
            reason_code="OIDC_SUBJECT_MISSING",
        )
        raise HTTPException(
            status_code=401,
            detail={"code": "LOGIN_FAILED", "message": "Staff sign-in could not be completed."},
        )

    user = db.scalar(
        select(StaffUser).where(
            StaffUser.oidc_issuer == settings.oidc_issuer,
            StaffUser.oidc_subject == subject,
        )
    )
    if user is None or not user.is_active:
        record_audit_event(
            db,
            "login.failed",
            "failure",
            actor_user_id=user.user_id if user is not None else None,
            reason_code="STAFF_ACCOUNT_UNAVAILABLE",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "STAFF_ACCOUNT_UNAVAILABLE", "message": "Staff account is unavailable."},
        )

    request.session.clear()
    session, session_token, csrf_token = create_session(settings, user.user_id)
    db.add(session)
    record_audit_event(
        db,
        "login.succeeded",
        "success",
        actor_user_id=user.user_id,
    )
    response = RedirectResponse(settings.staff_frontend_url, status_code=303)
    _set_session_cookies(response, settings, session_token, csrf_token)
    return response


@router.post("/dev-login", response_model=StaffIdentityResponse)
def development_login(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StaffIdentityResponse:
    if settings.app_environment != "development" or settings.auth_mode != "development":
        raise HTTPException(
            status_code=404,
            detail={"code": "DEVELOPMENT_AUTH_DISABLED", "message": "Development sign-in is disabled."},
        )

    hospital = db.scalar(
        select(Hospital).where(
            Hospital.hospital_id == settings.hospital_id,
            Hospital.is_active.is_(True),
        )
    )
    if hospital is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "HOSPITAL_NOT_CONFIGURED", "message": "Demo hospital is not configured."},
        )

    user = db.scalar(
        select(StaffUser).where(
            StaffUser.oidc_issuer == DEVELOPMENT_ISSUER,
            StaffUser.oidc_subject == DEVELOPMENT_SUBJECT,
        )
    )
    if user is None:
        user = StaffUser(
            oidc_issuer=DEVELOPMENT_ISSUER,
            oidc_subject=DEVELOPMENT_SUBJECT,
            email="developer@example.invalid",
            display_name="VoiceCare Local Developer",
        )
        db.add(user)
        db.flush()
        membership = HospitalMembership(
            hospital_id=hospital.hospital_id,
            user_id=user.user_id,
            role="hospital_admin",
        )
        db.add(membership)
    elif not user.is_active:
        record_audit_event(
            db,
            "login.failed",
            "failure",
            hospital_id=hospital.hospital_id,
            actor_user_id=user.user_id,
            reason_code="STAFF_ACCOUNT_INACTIVE",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "STAFF_ACCOUNT_UNAVAILABLE", "message": "Staff account is unavailable."},
        )
    else:
        membership = db.scalar(
            select(HospitalMembership).where(
                HospitalMembership.user_id == user.user_id,
                HospitalMembership.hospital_id == hospital.hospital_id,
            )
        )
    if membership is None:
        db.add(
            HospitalMembership(
                hospital_id=hospital.hospital_id,
                user_id=user.user_id,
                role="hospital_admin",
            )
        )

    session, session_token, csrf_token = create_session(settings, user.user_id)
    db.add(session)
    record_audit_event(
        db,
        "login.succeeded",
        "success",
        hospital_id=hospital.hospital_id,
        actor_user_id=user.user_id,
    )
    _set_session_cookies(response, settings, session_token, csrf_token)
    return _staff_identity(db, user)


@router.get("/me", response_model=StaffIdentityResponse)
def get_current_identity(
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
    db: Session = Depends(get_db),
) -> StaffIdentityResponse:
    return _staff_identity(db, authenticated.user)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_header = request.headers.get("X-CSRF-Token")
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(
        csrf_cookie, csrf_header
    ):
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            actor_user_id=authenticated.user.user_id,
            reason_code="CSRF_VALIDATION_FAILED",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "CSRF_VALIDATION_FAILED", "message": "Request could not be verified."},
        )

    authenticated.session.revoked_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "logout",
        "success",
        actor_user_id=authenticated.user.user_id,
    )
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="strict",
        path="/api/v1",
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )
    response.status_code = 204
    return response
