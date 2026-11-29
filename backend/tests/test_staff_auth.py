import hashlib
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.api.routes.auth as auth_routes
from app.auth.bootstrap import BootstrapAlreadyCompletedError, bootstrap_initial_admin
from app.auth.passwords import hash_password, verify_password
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.config import Settings
from app.models import (
    AuditEvent,
    Hospital,
    HospitalMembership,
    StaffSession,
    StaffUser,
)


@pytest.fixture(autouse=True)
def _reset_login_limiter() -> None:
    auth_routes.reset_login_rate_limiter_for_tests(max_requests=5, window_seconds=300)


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


def _seed_admin(
    db_session: Session,
    hospital: Hospital,
    *,
    email: str = "admin@example.com",
    password: str = "StrongAdminPass123!",
) -> StaffUser:
    user = bootstrap_initial_admin(
        db_session,
        hospital_id=hospital.hospital_id,
        email=email,
        display_name="Fictional Hospital Admin",
        password=password,
    )
    db_session.commit()
    return user


def test_argon2id_password_hashing_and_verification() -> None:
    raw = "ClinicSecurePass2026!"
    hashed = hash_password(raw)

    assert hashed.startswith("$argon2id$")
    assert raw not in hashed
    assert verify_password(hashed, raw) is True
    assert verify_password(hashed, "WrongPassword2026!") is False
    assert verify_password(None, raw) is False


def test_login_me_and_logout_are_audited(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    _seed_admin(db_session, seeded_hospital)

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "ADMIN@EXAMPLE.COM", "password": "StrongAdminPass123!"},
    )

    assert login.status_code == 200
    assert login.json()["memberships"][0]["role"] == "hospital_admin"
    assert "password_hash" not in login.json()
    cookies = _session_cookies(login)

    identity = client.get("/api/v1/auth/me", cookies=cookies)
    assert identity.status_code == 200
    assert identity.json()["display_name"] == "Fictional Hospital Admin"

    logout_without_csrf = client.post("/api/v1/auth/logout", cookies=cookies)
    assert logout_without_csrf.status_code == 403

    logout = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": cookies[CSRF_COOKIE_NAME]},
        cookies=cookies,
    )
    assert logout.status_code == 200
    assert client.get("/api/v1/auth/me", cookies=cookies).status_code == 401

    actions = db_session.scalars(select(AuditEvent.action)).all()
    assert "auth.login.succeeded" in actions
    assert "auth.logout" in actions


def test_invalid_credentials_disabled_account_and_missing_membership_return_generic_401(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    admin = _seed_admin(db_session, seeded_hospital, email="active@example.com")

    disabled_user = StaffUser(
        email="disabled@example.com",
        password_hash=hash_password("DisabledPass123!"),
        display_name="Disabled Staff",
        is_active=False,
    )
    no_membership_user = StaffUser(
        email="nomember@example.com",
        password_hash=hash_password("NoMemberPass123!"),
        display_name="No Membership Staff",
        is_active=True,
    )
    db_session.add_all([disabled_user, no_membership_user])
    db_session.commit()

    unknown_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "AnyPassword123!"},
    )
    wrong_pw_resp = client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": "WrongPassword123!"},
    )
    disabled_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "disabled@example.com", "password": "DisabledPass123!"},
    )
    no_membership_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "nomember@example.com", "password": "NoMemberPass123!"},
    )

    for resp in (unknown_resp, wrong_pw_resp, disabled_resp, no_membership_resp):
        assert resp.status_code == 401
        assert resp.json()["detail"] == {
            "code": "INVALID_CREDENTIALS",
            "message": "Invalid email or password.",
        }


def test_login_rate_limiting_blocks_excessive_attempts(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    _seed_admin(db_session, seeded_hospital, email="ratelimit@example.com")
    auth_routes.reset_login_rate_limiter_for_tests(max_requests=3, window_seconds=300)

    for _ in range(3):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@example.com", "password": "WrongPassword123!"},
        )
        assert resp.status_code == 401

    throttled = client.post(
        "/api/v1/auth/login",
        json={"email": "ratelimit@example.com", "password": "StrongAdminPass123!"},
    )
    assert throttled.status_code == 429
    assert throttled.json()["detail"]["code"] == "RATE_LIMIT_EXCEEDED"


def test_password_change_requires_csrf_and_revokes_other_active_sessions(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    user = _seed_admin(db_session, seeded_hospital, email="rotate@example.com")
    other_cookies = _staff_cookies(db_session, user)

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "rotate@example.com", "password": "StrongAdminPass123!"},
    )
    assert login.status_code == 200
    current_cookies = _session_cookies(login)

    no_csrf = client.post(
        "/api/v1/auth/password/change",
        json={
            "current_password": "StrongAdminPass123!",
            "new_password": "RotatedAdminPass456!",
        },
        cookies=current_cookies,
    )
    assert no_csrf.status_code == 403

    changed = client.post(
        "/api/v1/auth/password/change",
        json={
            "current_password": "StrongAdminPass123!",
            "new_password": "RotatedAdminPass456!",
        },
        headers={"X-CSRF-Token": current_cookies[CSRF_COOKIE_NAME]},
        cookies=current_cookies,
    )
    assert changed.status_code == 200

    # Current session remains valid; other active session is revoked.
    assert client.get("/api/v1/auth/me", cookies=current_cookies).status_code == 200
    assert client.get("/api/v1/auth/me", cookies=other_cookies).status_code == 401

    # Old password no longer works; new password works.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "rotate@example.com", "password": "StrongAdminPass123!"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "rotate@example.com", "password": "RotatedAdminPass456!"},
        ).status_code
        == 200
    )


def test_bootstrap_initial_admin_is_one_time_and_cannot_be_repeated(
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    first = bootstrap_initial_admin(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        email="first-admin@example.com",
        display_name="First Admin",
        password="BootstrapPass123!",
    )
    db_session.commit()
    assert first.password_hash is not None

    with pytest.raises(BootstrapAlreadyCompletedError):
        bootstrap_initial_admin(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            email="second-admin@example.com",
            display_name="Second Admin",
            password="BootstrapPass456!",
        )


def test_inactive_staff_account_cannot_use_an_existing_session(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    user = _seed_admin(db_session, seeded_hospital)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
    cookies = _session_cookies(login)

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
    _seed_admin(db_session, seeded_hospital)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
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
        email="receptionist@example.invalid",
        password_hash=hash_password("ReceptionistPass123!"),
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
    _seed_admin(db_session, seeded_hospital)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
    cookies = _session_cookies(login)
    headers = _hospital_headers(
        seeded_hospital.hospital_id,
        cookies[CSRF_COOKIE_NAME],
    )

    body = {
        "email": "newstaff@example.com",
        "display_name": "Fictional Laboratory Staff",
        "role": "laboratory_staff",
        "password": "LabStaffPass123!",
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
    _seed_admin(db_session, seeded_hospital)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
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
    _seed_admin(db_session, seeded_hospital)
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
    admin_cookies = _session_cookies(admin_login)
    admin_headers = _hospital_headers(
        seeded_hospital.hospital_id,
        admin_cookies[CSRF_COOKIE_NAME],
    )
    created = client.post(
        "/api/v1/staff/memberships",
        json={
            "email": "staff@example.com",
            "display_name": "Fictional Staff Member",
            "role": "receptionist",
            "password": "ReceptionPass123!",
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
    _seed_admin(db_session, seeded_hospital)
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "StrongAdminPass123!"},
    )
    admin_cookies = _session_cookies(admin_login)
    headers = _hospital_headers(
        seeded_hospital.hospital_id,
        admin_cookies[CSRF_COOKIE_NAME],
    )
    created = client.post(
        "/api/v1/staff/memberships",
        json={
            "email": "multisite@example.com",
            "display_name": "Fictional Multi-hospital Staff",
            "role": "doctor",
            "password": "DoctorMultiPass123!",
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


def test_production_settings_require_https_and_long_session_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_environment="production",
            session_secret="short",
        )
    with pytest.raises(ValidationError):
        Settings(
            database_url="sqlite+pysqlite:///:memory:",
            app_environment="production",
            session_secret="sufficiently-long-session-secret-value",
            frontend_origin="http://insecure.example.com",
        )
