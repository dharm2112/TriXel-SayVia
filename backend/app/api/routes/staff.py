from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.auth.sessions import DEVELOPMENT_ISSUER
from app.config import Settings, get_settings
from app.db import get_db
from app.models import Hospital, HospitalMembership, StaffSession, StaffUser
from app.schemas import (
    StaffDashboardResponse,
    StaffMembershipCreate,
    StaffMembershipResponse,
    StaffMembershipUpdate,
    StaffUserStatusUpdate,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/staff", tags=["staff"])


def _membership_response(
    membership: HospitalMembership,
    user: StaffUser,
) -> StaffMembershipResponse:
    return StaffMembershipResponse(
        membership_id=membership.membership_id,
        hospital_id=membership.hospital_id,
        user_id=user.user_id,
        display_name=user.display_name,
        email=user.email,
        role=membership.role,
        is_active=membership.is_active,
        account_active=user.is_active,
    )


def _lock_hospital(db: Session, hospital_id: UUID) -> None:
    db.scalar(
        select(Hospital.hospital_id)
        .where(Hospital.hospital_id == hospital_id)
        .with_for_update()
    )


@router.get("/dashboard", response_model=StaffDashboardResponse)
def get_dashboard(
    context: StaffContext = Depends(require_permission("staff:access")),
) -> StaffDashboardResponse:
    role = StaffRole(context.membership.role)
    return StaffDashboardResponse(
        user_id=context.user.user_id,
        display_name=context.user.display_name,
        hospital_id=context.hospital.hospital_id,
        hospital_name=context.hospital.name,
        role=role,
        permissions=sorted(ROLE_PERMISSIONS[role]),
    )


@router.get("/memberships", response_model=list[StaffMembershipResponse])
def list_memberships(
    context: StaffContext = Depends(require_permission("staff:read")),
    db: Session = Depends(get_db),
) -> list[StaffMembershipResponse]:
    memberships = db.execute(
        select(HospitalMembership, StaffUser)
        .join(StaffUser, StaffUser.user_id == HospitalMembership.user_id)
        .where(HospitalMembership.hospital_id == context.hospital.hospital_id)
        .order_by(StaffUser.display_name)
    ).all()
    return [
        _membership_response(membership, user)
        for membership, user in memberships
    ]


@router.post("/memberships", response_model=StaffMembershipResponse, status_code=201)
def create_membership(
    body: StaffMembershipCreate,
    context: StaffContext = Depends(require_permission("staff:manage")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StaffMembershipResponse:
    expected_issuer = (
        settings.oidc_issuer if settings.auth_mode == "oidc" else DEVELOPMENT_ISSUER
    )
    if body.oidc_issuer != expected_issuer:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_IDENTITY_ISSUER", "message": "Identity issuer is not configured."},
        )

    user = db.scalar(
        select(StaffUser).where(
            StaffUser.oidc_issuer == body.oidc_issuer,
            StaffUser.oidc_subject == body.oidc_subject,
        ).with_for_update()
    )
    user_created = user is None
    if user is None:
        user = StaffUser(
            oidc_issuer=body.oidc_issuer,
            oidc_subject=body.oidc_subject,
            email=str(body.email),
            display_name=body.display_name.strip(),
        )
        db.add(user)
        db.flush()
    elif not user.is_active:
        raise HTTPException(
            status_code=409,
            detail={"code": "STAFF_ACCOUNT_INACTIVE", "message": "Activate the staff account first."},
        )

    existing_membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == context.hospital.hospital_id,
            HospitalMembership.user_id == user.user_id,
        )
    )
    if existing_membership is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "MEMBERSHIP_ALREADY_EXISTS", "message": "Staff membership already exists."},
        )

    membership = HospitalMembership(
        hospital_id=context.hospital.hospital_id,
        user_id=user.user_id,
        role=body.role.value,
    )
    db.add(membership)
    db.flush()
    if user_created:
        record_audit_event(
            db,
            "staff.created",
            "success",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="staff_user",
            target_id=user.user_id,
            commit=False,
        )
    record_audit_event(
        db,
        "staff.membership.created",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="hospital_membership",
        target_id=membership.membership_id,
        details={"role": body.role.value},
        commit=False,
    )
    db.commit()
    return _membership_response(membership, user)


@router.patch("/memberships/{membership_id}", response_model=StaffMembershipResponse)
def update_membership(
    membership_id: UUID,
    body: StaffMembershipUpdate,
    context: StaffContext = Depends(require_permission("staff:manage")),
    db: Session = Depends(get_db),
) -> StaffMembershipResponse:
    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.membership_id == membership_id,
            HospitalMembership.hospital_id == context.hospital.hospital_id,
        )
    )
    if membership is None:
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            reason_code="MEMBERSHIP_NOT_FOUND_IN_HOSPITAL",
        )
        raise HTTPException(
            status_code=404,
            detail={"code": "MEMBERSHIP_NOT_FOUND", "message": "Staff membership was not found."},
        )

    _lock_hospital(db, context.hospital.hospital_id)
    db.refresh(membership)
    old_role = membership.role
    old_active = membership.is_active
    new_role = body.role.value if body.role is not None else old_role
    new_active = body.is_active if body.is_active is not None else old_active

    if membership.user_id == context.user.user_id:
        record_audit_event(
            db,
            "staff.membership.change_denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="hospital_membership",
            target_id=membership.membership_id,
            reason_code="SELF_MODIFICATION",
        )
        raise HTTPException(
            status_code=409,
            detail={"code": "SELF_MODIFICATION_NOT_ALLOWED", "message": "Administrators cannot modify their own membership."},
        )

    removes_active_admin = (
        membership.role == StaffRole.HOSPITAL_ADMIN.value
        and membership.is_active
        and (new_role != StaffRole.HOSPITAL_ADMIN.value or not new_active)
    )
    if removes_active_admin:
        active_admins = db.scalar(
            select(func.count())
            .select_from(HospitalMembership)
            .where(
                HospitalMembership.hospital_id == context.hospital.hospital_id,
                HospitalMembership.role == StaffRole.HOSPITAL_ADMIN.value,
                HospitalMembership.is_active.is_(True),
            )
        )
        if active_admins is not None and active_admins <= 1:
            record_audit_event(
                db,
                "staff.membership.change_denied",
                "failure",
                hospital_id=context.hospital.hospital_id,
                actor_user_id=context.user.user_id,
                target_type="hospital_membership",
                target_id=membership.membership_id,
                details={
                    "old_role": old_role,
                    "new_role": new_role,
                    "old_active": str(old_active).lower(),
                    "new_active": str(new_active).lower(),
                },
                reason_code="LAST_ACTIVE_ADMIN",
            )
            raise HTTPException(
                status_code=409,
                detail={"code": "LAST_ACTIVE_ADMIN", "message": "The hospital must retain an active administrator."},
            )

    membership.role = new_role
    membership.is_active = new_active
    user = db.get(StaffUser, membership.user_id)
    if user is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "STAFF_ACCOUNT_UNAVAILABLE", "message": "Staff account is unavailable."},
        )

    if old_role != new_role:
        record_audit_event(
            db,
            "staff.role.changed",
            "success",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="hospital_membership",
            target_id=membership.membership_id,
            details={"old_role": old_role, "new_role": new_role},
            commit=False,
        )
    if old_active != new_active:
        record_audit_event(
            db,
            "staff.membership.changed",
            "success",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="hospital_membership",
            target_id=membership.membership_id,
            details={"old_active": str(old_active).lower(), "new_active": str(new_active).lower()},
            commit=False,
        )
    if old_role == new_role and old_active == new_active:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_MEMBERSHIP_CHANGE", "message": "No membership change was requested."},
        )

    db.commit()
    return _membership_response(membership, user)


@router.patch("/users/{user_id}/status", response_model=dict[str, bool])
def update_user_status(
    user_id: UUID,
    body: StaffUserStatusUpdate,
    context: StaffContext = Depends(require_permission("staff:manage")),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    user = db.scalar(
        select(StaffUser)
        .join(HospitalMembership, HospitalMembership.user_id == StaffUser.user_id)
        .where(
            StaffUser.user_id == user_id,
            HospitalMembership.hospital_id == context.hospital.hospital_id,
        )
        .with_for_update()
    )
    if user is None:
        record_audit_event(
            db,
            "authorization.denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            reason_code="STAFF_ACCOUNT_NOT_IN_HOSPITAL",
        )
        raise HTTPException(
            status_code=404,
            detail={"code": "STAFF_ACCOUNT_UNAVAILABLE", "message": "Staff account is unavailable."},
        )
    if user.user_id == context.user.user_id:
        record_audit_event(
            db,
            "staff.account.change_denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="staff_user",
            target_id=user.user_id,
            reason_code="SELF_MODIFICATION",
        )
        raise HTTPException(
            status_code=409,
            detail={"code": "SELF_MODIFICATION_NOT_ALLOWED", "message": "Administrators cannot modify their own account."},
        )
    if user.is_active == body.is_active:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_ACCOUNT_CHANGE", "message": "No account change was requested."},
        )

    _lock_hospital(db, context.hospital.hospital_id)
    old_account_active = user.is_active
    hospital_ids = db.scalars(
        select(HospitalMembership.hospital_id).where(HospitalMembership.user_id == user_id)
    ).all()
    if any(hospital_id != context.hospital.hospital_id for hospital_id in hospital_ids):
        record_audit_event(
            db,
            "staff.account.change_denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="staff_user",
            target_id=user.user_id,
            reason_code="MULTI_HOSPITAL_ACCOUNT",
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "MULTI_HOSPITAL_ACCOUNT",
                "message": "Manage this person's hospital membership instead of changing the shared account.",
            },
        )

    active_admins = db.scalar(
        select(func.count())
        .select_from(HospitalMembership)
        .where(
            HospitalMembership.hospital_id == context.hospital.hospital_id,
            HospitalMembership.role == StaffRole.HOSPITAL_ADMIN.value,
            HospitalMembership.is_active.is_(True),
            HospitalMembership.user_id != user_id,
        )
    )
    target_is_admin = db.scalar(
        select(func.count())
        .select_from(HospitalMembership)
        .where(
            HospitalMembership.hospital_id == context.hospital.hospital_id,
            HospitalMembership.role == StaffRole.HOSPITAL_ADMIN.value,
            HospitalMembership.is_active.is_(True),
            HospitalMembership.user_id == user_id,
        )
    )
    if not body.is_active and target_is_admin and not active_admins:
        record_audit_event(
            db,
            "staff.account.change_denied",
            "failure",
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            target_type="staff_user",
            target_id=user.user_id,
            details={"old_active": str(old_account_active).lower(), "new_active": "false"},
            reason_code="LAST_ACTIVE_ADMIN",
        )
        raise HTTPException(
            status_code=409,
            detail={"code": "LAST_ACTIVE_ADMIN", "message": "The hospital must retain an active administrator."},
        )

    user.is_active = body.is_active
    if not body.is_active:
        db.execute(
            update(StaffSession)
            .where(
                StaffSession.user_id == user_id,
                StaffSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(timezone.utc))
        )
    record_audit_event(
        db,
        "staff.account.activated" if body.is_active else "staff.account.deactivated",
        "success",
        hospital_id=context.hospital.hospital_id,
        actor_user_id=context.user.user_id,
        target_type="staff_user",
        target_id=user.user_id,
        details={
            "old_active": str(old_account_active).lower(),
            "new_active": str(body.is_active).lower(),
        },
    )
    return {"is_active": user.is_active}
