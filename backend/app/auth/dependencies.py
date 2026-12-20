import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.db import get_db
from app.models import Department, Doctor, DoctorStaffAssignment, Hospital, HospitalMembership, StaffSession, StaffUser
from app.services.audit import record_audit_event


@dataclass(frozen=True)
class AuthenticatedStaff:
    user: StaffUser
    session: StaffSession


@dataclass(frozen=True)
class StaffContext:
    user: StaffUser
    session: StaffSession
    membership: HospitalMembership
    hospital: Hospital


def get_authenticated_staff(
    request: Request,
    db: Session = Depends(get_db),
) -> AuthenticatedStaff:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=401,
            detail={"code": "AUTHENTICATION_REQUIRED", "message": "Staff sign-in is required."},
        )

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = db.scalar(
        select(StaffSession).where(
            StaffSession.token_hash == token_hash,
            StaffSession.revoked_at.is_(None),
            StaffSession.expires_at > datetime.now(timezone.utc),
        )
    )
    if session is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_SESSION", "message": "Staff session is invalid or expired."},
        )

    user = db.get(StaffUser, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_SESSION", "message": "Staff session is invalid or expired."},
        )

    return AuthenticatedStaff(user=user, session=session)


def get_staff_context(
    authenticated: AuthenticatedStaff = Depends(get_authenticated_staff),
    db: Session = Depends(get_db),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
) -> StaffContext:
    if hospital_id is None:
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            actor_user_id=authenticated.user.user_id,
            reason_code="HOSPITAL_CONTEXT_REQUIRED",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "HOSPITAL_ACCESS_DENIED", "message": "Access is not permitted."},
        )

    hospital = db.get(Hospital, hospital_id)
    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.user_id == authenticated.user.user_id,
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.is_active.is_(True),
        )
    )
    if (
        hospital is None
        or not hospital.is_active
        or membership is None
    ):
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            hospital_id=hospital_id if hospital is not None else None,
            actor_user_id=authenticated.user.user_id,
            reason_code="HOSPITAL_MEMBERSHIP_REQUIRED",
        )
        raise HTTPException(
            status_code=403,
            detail={"code": "HOSPITAL_ACCESS_DENIED", "message": "Access is not permitted."},
        )

    return StaffContext(
        user=authenticated.user,
        session=authenticated.session,
        membership=membership,
        hospital=hospital,
    )


def require_permission(permission: str) -> Callable[..., StaffContext]:
    def permission_dependency(
        request: Request,
        context: StaffContext = Depends(get_staff_context),
        db: Session = Depends(get_db),
    ) -> StaffContext:
        try:
            role = StaffRole(context.membership.role)
        except ValueError as exc:
            record_audit_event(
                db,
                "authorization.denied",
                "failure",
                hospital_id=context.hospital.hospital_id,
                actor_user_id=context.user.user_id,
                reason_code="INVALID_ROLE",
            )
            raise HTTPException(
                status_code=403,
                detail={"code": "PERMISSION_DENIED", "message": "This action is not permitted."},
            ) from exc

        if permission not in ROLE_PERMISSIONS[role]:
            record_audit_event(
                db,
                "authorization.denied",
                "failure",
                hospital_id=context.hospital.hospital_id,
                actor_user_id=context.user.user_id,
                reason_code="PERMISSION_REQUIRED",
            )
            raise HTTPException(
                status_code=403,
                detail={"code": "PERMISSION_DENIED", "message": "This action is not permitted."},
            )

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
            csrf_header = request.headers.get("X-CSRF-Token")
            if not csrf_cookie or not csrf_header or not hmac.compare_digest(
                csrf_cookie, csrf_header
            ):
                record_audit_event(
                    db,
                    "authorization.denied",
                    "failure",
                    hospital_id=context.hospital.hospital_id,
                    actor_user_id=context.user.user_id,
                    reason_code="CSRF_VALIDATION_FAILED",
                )
                raise HTTPException(
                    status_code=403,
                    detail={"code": "CSRF_VALIDATION_FAILED", "message": "Request could not be verified."},
                )

        return context

    return permission_dependency


@dataclass(frozen=True)
class DoctorContext:
    staff: StaffContext
    doctor: Doctor
    department: Department
    assignment: DoctorStaffAssignment


def require_doctor_context(permission: str = "clinical:read") -> Callable[..., DoctorContext]:
    """Resolve authenticated doctor identity server-side via active hospital DoctorStaffAssignment."""

    def doctor_dependency(
        context: StaffContext = Depends(require_permission(permission)),
        db: Session = Depends(get_db),
    ) -> DoctorContext:
        if context.membership.role != StaffRole.DOCTOR.value:
            record_audit_event(
                db,
                "authorization.denied",
                "failure",
                hospital_id=context.hospital.hospital_id,
                actor_user_id=context.user.user_id,
                reason_code="DOCTOR_ROLE_REQUIRED",
            )
            raise HTTPException(
                status_code=403,
                detail={"code": "DOCTOR_ACCESS_REQUIRED", "message": "Doctor clinical role is required."},
            )

        assignment = db.scalar(
            select(DoctorStaffAssignment).where(
                DoctorStaffAssignment.hospital_id == context.hospital.hospital_id,
                DoctorStaffAssignment.user_id == context.user.user_id,
                DoctorStaffAssignment.is_active.is_(True),
            )
        )
        if assignment is None:
            record_audit_event(
                db,
                "authorization.denied",
                "failure",
                hospital_id=context.hospital.hospital_id,
                actor_user_id=context.user.user_id,
                reason_code="DOCTOR_MAPPING_MISSING",
            )
            raise HTTPException(
                status_code=403,
                detail={"code": "DOCTOR_MAPPING_REQUIRED", "message": "Your staff account is not linked to an active doctor directory profile in this hospital."},
            )

        doctor = db.scalar(
            select(Doctor).where(
                Doctor.hospital_id == context.hospital.hospital_id,
                Doctor.doctor_id == assignment.doctor_id,
                Doctor.is_active.is_(True),
            )
        )
        if doctor is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "DOCTOR_INACTIVE", "message": "Doctor directory profile is inactive."},
            )

        department = db.scalar(
            select(Department).where(
                Department.hospital_id == context.hospital.hospital_id,
                Department.department_id == doctor.department_id,
                Department.is_active.is_(True),
            )
        )
        if department is None:
            raise HTTPException(
                status_code=403,
                detail={"code": "DEPARTMENT_INACTIVE", "message": "Assigned department is inactive."},
            )

        return DoctorContext(
            staff=context,
            doctor=doctor,
            department=department,
            assignment=assignment,
        )

    return doctor_dependency
