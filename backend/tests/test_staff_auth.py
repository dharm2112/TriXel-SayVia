import hashlib
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.sessions import CSRF_COOKIE_NAME, DEVELOPMENT_ISSUER, SESSION_COOKIE_NAME
from app.config import Settings, get_settings
from app.main import app
import app.api.routes.auth as auth_routes
from app.models import (
    AuditEvent,
    Hospital,
    HospitalMembership,
    StaffSession,
    StaffUser,
)


def _session_cookies(response) -> dict[str, str]:
    return {
        SESSION_COOKIE_NAME: response.cookies[SESSION_COOKIE_NAME],
        CSRF_COOKIE_NAME: response.cookies[CSRF_COOKIE_NAME],
    }


def _staff_cookies(
    db_session: Session,
    user: StaffUser,
) -> dict[str, str]:
    token = f"test-session-{uuid4()}"
    csrf_token = f"test-csrf-{uuid4()}"
    db_session.add(
        StaffSession(
            user_id=user.user_id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()
    return {SESSION_COOKIE_NAME: token, CSRF_COOKIE_NAME: csrf_token}


def _hospital_headers(hospital_id: UUID, csrf_token: str | None = None) -> dict[str, str]:
    headers = {"X-Hospital-ID": str(hospital_id)}
    if csrf_token:
        headers["X-CSRF-Token"] = csrf_token
    return headers


def test_development_login_me_and_logout_are_audited(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    login = client.post("/api/v1/auth/dev-login")

    assert login.status_code == 200
    assert login.json()["memberships"][0]["role"] == "hospital_admin"
    cookies = _session_cookies(login)
    identity = client.get("/api/v1/auth/me", cookies=cookies)
    assert identity.status_code == 200
    assert identity.json()["display_name"] == "VoiceCare Local Developer"

    logout = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": cookies[CSRF_COOKIE_NAME]},
        cookies=cookies,
    )

    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me", cookies=cookies).status_code == 401
    actions = db_session.scalars(select(AuditEvent.action).order_by(AuditEvent.action)).all()
    assert "login.succeeded" in actions
    assert "logout" in actions


def test_inactive_staff_account_cannot_use_an_existing_session(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    login = client.post("/api/v1/auth/dev-login")
    cookies = _session_cookies(login)
    user = db_session.scalar(
        select(StaffUser).where(StaffUser.oidc_issuer == DEVELOPMENT_ISSUER)
    )
    assert user is not None
    user.is_active = False
    db_session.commit()

    response = client.get("/api/v1/auth/me", cookies=cookies)

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_SESSION"


def test_cross_hospital_and_disabled_membership_requests_are_denied_and_audited(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    login = client.post("/api/v1/auth/dev-login")
    cookies = _session_cookies(login)
    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    other_hospital = Hospital(
        hospital_id=other_hospital_id,
        name="Other Fictional Hospital",
        address="Other Demo Campus",
        phone="+91-00000-00001",
        opening_hours="Demo only",
        timezone="Asia/Kolkata",
    )
    db_session.add(other_hospital)
    db_session.commit()

    cross_hospital = client.get(
        "/api/v1/staff/dashboard",
        headers=_hospital_headers(other_hospital_id),
        cookies=cookies,
    )
    membership = db_session.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == seeded_hospital.hospital_id
        )
    )
    assert membership is not None
    membership.is_active = False
    db_session.commit()
    disabled_membership = client.get(
        "/api/v1/staff/dashboard",
        headers=_hospital_headers(seeded_hospital.hospital_id),
        cookies=cookies,
    )

    assert cross_hospital.status_code == 403
    assert disabled_membership.status_code == 403
    reasons = db_session.scalars(
        select(AuditEvent.reason_code).where(AuditEvent.action == "authorization.denied")
    ).all()
    assert "HOSPITAL_MEMBERSHIP_REQUIRED" in reasons


def test_receptionist_cannot_read_or_change_staff_memberships(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    user = StaffUser(
        oidc_issuer=DEVELOPMENT_ISSUER,
        oidc_subject="receptionist-test",
        email="receptionist@example.invalid",
        display_name="Fictional Receptionist",
    )
    db_session.add(user)
    db_session.flush()
    membership = HospitalMembership(
        hospital_id=seeded_hospital.hospital_id,
        user_id=user.user_id,
        role="receptionist",
    )
    db_session.add(membership)
    db_session.commit()
    cookies = _staff_cookies(db_session, user)
    headers = _hospital_headers(seeded_hospital.hospital_id, cookies[CSRF_COOKIE_NAME])

    listing = client.get(
        "/api/v1/staff/memberships",
        headers=headers,
        cookies=cookies,
    )
    change = client.patch(
        f"/api/v1/staff/memberships/{membership.membership_id}",
        json={"role": "hospital_admin"},
        headers=headers,
        cookies=cookies,
    )

    assert listing.status_code == 403
    assert change.status_code == 403
    assert db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "authorization.denied",
            AuditEvent.reason_code == "PERMISSION_REQUIRED",
        )
    )


def test_admin_can_provision_membership_change_role_and_audit(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    login = client.post("/api/v1/auth/dev-login")
    cookies = _session_cookies(login)
    headers = _hospital_headers(
        seeded_hospital.hospital_id,
        cookies[CSRF_COOKIE_NAME],
    )

    body = {
        "oidc_issuer": DEVELOPMENT_ISSUER,
        "oidc_subject": "new-staff-identity",
        "email": "newstaff@example.com",
        "display_name": "Fictional Laboratory Staff",
        "role": "laboratory_staff",
    }
    without_csrf = client.post(
        "/api/v1/staff/memberships",
        json=body,
        headers={"X-Hospital-ID": str(seeded_hospital.hospital_id)},
        cookies=cookies,
    )
    created = client.post(
        "/api/v1/staff/memberships",
        json=body,
        headers=headers,
        cookies=cookies,
    )
    assert without_csrf.status_code == 403
    assert created.status_code == 201
    membership_id = created.json()["membership_id"]
    updated = client.patch(
        f"/api/v1/staff/memberships/{membership_id}",
        json={"role": "pharmacist", "is_active": False},
        headers=headers,
        cookies=cookies,
    )

    assert updated.status_code == 200
    assert updated.json()["role"] == "pharmacist"
    assert updated.json()["is_active"] is False
    actions = db_session.scalars(select(AuditEvent.action)).all()
    assert "staff.created" in actions
    assert "staff.membership.created" in actions
    assert "staff.role.changed" in actions
    assert "staff.membership.changed" in actions
    assert db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "staff.role.changed",
            AuditEvent.details == {"old_role": "laboratory_staff", "new_role": "pharmacist"},
        )
    )


def test_administrator_cannot_deactivate_own_membership(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    login = client.post("/api/v1/auth/dev-login")
    cookies = _session_cookies(login)
    membership = db_session.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == seeded_hospital.hospital_id
        )
    )
    assert membership is not None

    response = client.patch(
        f"/api/v1/staff/memberships/{membership.membership_id}",
        json={"is_active": False},
        headers=_hospital_headers(seeded_hospital.hospital_id, cookies[CSRF_COOKIE_NAME]),
        cookies=cookies,
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "SELF_MODIFICATION_NOT_ALLOWED"


def test_admin_can_disable_and_reenable_a_single_hospital_staff_account(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    admin_login = client.post("/api/v1/auth/dev-login")
    admin_cookies = _session_cookies(admin_login)
    admin_headers = _hospital_headers(
        seeded_hospital.hospital_id,
        admin_cookies[CSRF_COOKIE_NAME],
    )
    created = client.post(
        "/api/v1/staff/memberships",
        json={
            "oidc_issuer": DEVELOPMENT_ISSUER,
            "oidc_subject": "single-hospital-staff",
            "email": "staff@example.com",
            "display_name": "Fictional Staff Member",
            "role": "receptionist",
        },
        headers=admin_headers,
        cookies=admin_cookies,
    )
    assert created.status_code == 201
    user_id = UUID(created.json()["user_id"])
    user = db_session.get(StaffUser, user_id)
    assert user is not None
    staff_cookies = _staff_cookies(db_session, user)

    deactivated = client.patch(
        f"/api/v1/staff/users/{user_id}/status",
        json={"is_active": False},
        headers=admin_headers,
        cookies=admin_cookies,
    )
    reactivated = client.patch(
        f"/api/v1/staff/users/{user_id}/status",
        json={"is_active": True},
        headers=admin_headers,
        cookies=admin_cookies,
    )

    assert deactivated.status_code == 200
    assert deactivated.json() == {"is_active": False}
    assert reactivated.status_code == 200
    assert reactivated.json() == {"is_active": True}
    assert client.get("/api/v1/auth/me", cookies=staff_cookies).status_code == 401
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "staff.account.deactivated")
    )
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "staff.account.activated")
    )


def test_hospital_admin_cannot_change_shared_account_across_hospitals(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    admin_login = client.post("/api/v1/auth/dev-login")
    admin_cookies = _session_cookies(admin_login)
    headers = _hospital_headers(
        seeded_hospital.hospital_id,
        admin_cookies[CSRF_COOKIE_NAME],
    )
    created = client.post(
        "/api/v1/staff/memberships",
        json={
            "oidc_issuer": DEVELOPMENT_ISSUER,
            "oidc_subject": "multi-hospital-staff",
            "email": "multisite@example.com",
            "display_name": "Fictional Multi-hospital Staff",
            "role": "doctor",
        },
        headers=headers,
        cookies=admin_cookies,
    )
    user_id = UUID(created.json()["user_id"])
    second_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    db_session.add(
        Hospital(
            hospital_id=second_hospital_id,
            name="Second Fictional Hospital",
            address="Second Demo Campus",
            phone="+91-00000-00002",
            opening_hours="Demo only",
            timezone="Asia/Kolkata",
        )
    )
    db_session.add(
        HospitalMembership(
            hospital_id=second_hospital_id,
            user_id=user_id,
            role="doctor",
        )
    )
    db_session.commit()

    response = client.patch(
        f"/api/v1/staff/users/{user_id}/status",
        json={"is_active": False},
        headers=headers,
        cookies=admin_cookies,
    )
    user = db_session.get(StaffUser, user_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "MULTI_HOSPITAL_ACCOUNT"
    assert user is not None and user.is_active


def test_development_auth_is_rejected_outside_development() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_environment="production",
            auth_mode="development",
            session_secret="sufficiently-long-session-secret-value",
        )


def test_oidc_login_failure_is_audited(
    client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RejectedOIDC:
        async def authorize_access_token(self, request):
            raise auth_routes.OAuthError("access_denied")

    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_environment="development",
        auth_mode="oidc",
        oidc_issuer="https://issuer.example.com",
        oidc_discovery_url="https://issuer.example.com/.well-known/openid-configuration",
        oidc_client_id="test-client",
        oidc_client_secret="test-secret",
        oidc_redirect_uri="http://localhost:8000/api/v1/auth/oidc/callback",
        session_secret="oidc-test-session-secret-not-for-production",
        session_cookie_secure=False,
    )
    monkeypatch.setattr(auth_routes, "_oidc_client", lambda _settings: RejectedOIDC())
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        response = client.get("/api/v1/auth/oidc/callback?error=access_denied")
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 401
    event = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "login.failed",
            AuditEvent.reason_code == "OIDC_PROVIDER_REJECTED",
        )
    )
    assert event is not None


def test_oidc_callback_uses_preprovisioned_issuer_and_subject(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issuer = "https://issuer.example.com"
    subject = "preprovisioned-subject"
    user = StaffUser(
        oidc_issuer=issuer,
        oidc_subject=subject,
        email="doctor@example.com",
        display_name="Fictional OIDC Doctor",
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(
        HospitalMembership(
            hospital_id=seeded_hospital.hospital_id,
            user_id=user.user_id,
            role="doctor",
        )
    )
    db_session.commit()

    class SuccessfulOIDC:
        async def authorize_access_token(self, request):
            return {"userinfo": {"sub": subject}}

    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        app_environment="development",
        auth_mode="oidc",
        oidc_issuer=issuer,
        oidc_discovery_url=f"{issuer}/.well-known/openid-configuration",
        oidc_client_id="test-client",
        oidc_client_secret="test-secret",
        oidc_redirect_uri="http://localhost:8000/api/v1/auth/oidc/callback",
        session_secret="oidc-test-session-secret-not-for-production",
        session_cookie_secure=False,
    )
    monkeypatch.setattr(auth_routes, "_oidc_client", lambda _settings: SuccessfulOIDC())
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        response = client.get("/api/v1/auth/oidc/callback?code=mock-code&state=mock-state")
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 303
    assert response.headers["location"] == settings.staff_frontend_url
    identity_response = client.get(
        "/api/v1/auth/me",
        cookies=_session_cookies(response),
    )
    assert identity_response.status_code == 200
    assert identity_response.json()["user_id"] == str(user.user_id)
    assert db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "login.succeeded",
            AuditEvent.actor_user_id == user.user_id,
        )
    )
