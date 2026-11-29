"""One-time initial hospital administrator bootstrap utility."""

import argparse
import getpass
import os
import sys
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.permissions import StaffRole
from app.auth.passwords import hash_password, validate_password_strength
from app.config import get_settings
from app.db import SessionLocal
from app.models import Hospital, HospitalMembership, StaffUser
from app.services.audit import record_audit_event


class BootstrapError(Exception):
    """Raised when one-time administrator bootstrap cannot proceed."""


class BootstrapAlreadyCompletedError(BootstrapError):
    """Raised when the target hospital already has a password-enabled admin."""


def bootstrap_initial_admin(
    db: Session,
    *,
    hospital_id: UUID,
    email: str,
    display_name: str,
    password: str,
) -> StaffUser:
    """Create or provision the initial password-enabled hospital_admin once per hospital."""
    hospital = db.get(Hospital, hospital_id)
    if hospital is None or not hospital.is_active:
        raise BootstrapError("Target hospital does not exist or is inactive.")

    existing_admin = db.scalar(
        select(HospitalMembership)
        .join(StaffUser, StaffUser.user_id == HospitalMembership.user_id)
        .where(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.role == StaffRole.HOSPITAL_ADMIN.value,
            HospitalMembership.is_active.is_(True),
            StaffUser.is_active.is_(True),
            StaffUser.password_hash.is_not(None),
        )
    )
    if existing_admin is not None:
        raise BootstrapAlreadyCompletedError(
            "Initial hospital administrator bootstrap has already been completed for this hospital."
        )

    normalized_email = email.strip().lower()
    normalized_name = display_name.strip()
    if not normalized_email or "@" not in normalized_email:
        raise BootstrapError("A valid administrator email address is required.")
    if not normalized_name:
        raise BootstrapError("Administrator display name is required.")

    validate_password_strength(password)
    password_hash = hash_password(password)

    user = db.scalar(
        select(StaffUser)
        .where(func.lower(StaffUser.email) == normalized_email)
        .with_for_update()
    )
    if user is None:
        user = StaffUser(
            email=normalized_email,
            display_name=normalized_name,
            password_hash=password_hash,
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        if not user.is_active:
            raise BootstrapError("Target staff user is inactive.")
        if user.password_hash is not None:
            raise BootstrapError("Target staff user already has a password configured.")
        user.password_hash = password_hash
        user.display_name = normalized_name

    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == user.user_id,
        )
    )
    if membership is None:
        membership = HospitalMembership(
            hospital_id=hospital_id,
            user_id=user.user_id,
            role=StaffRole.HOSPITAL_ADMIN.value,
            is_active=True,
        )
        db.add(membership)
    else:
        membership.role = StaffRole.HOSPITAL_ADMIN.value
        membership.is_active = True

    record_audit_event(
        db,
        "auth.admin.bootstrapped",
        "success",
        hospital_id=hospital.hospital_id,
        actor_user_id=user.user_id,
        reason_code="INITIAL_ADMIN_BOOTSTRAP",
    )
    return user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="One-time initial hospital administrator bootstrap (reads password from env or interactive prompt)."
    )
    parser.add_argument("--email", default=os.getenv("VOICECARE_BOOTSTRAP_ADMIN_EMAIL"))
    parser.add_argument("--name", default=os.getenv("VOICECARE_BOOTSTRAP_ADMIN_NAME"))
    parser.add_argument("--hospital-id", default=None)
    args = parser.parse_args(argv)

    settings = get_settings()
    hospital_id = UUID(args.hospital_id) if args.hospital_id else settings.hospital_id
    email = args.email or input("Initial admin email: ").strip()
    display_name = args.name or input("Initial admin display name: ").strip()
    password = os.getenv("VOICECARE_BOOTSTRAP_ADMIN_PASSWORD") or getpass.getpass(
        "Initial admin password (min 12 chars): "
    )

    with SessionLocal() as db:
        try:
            user = bootstrap_initial_admin(
                db,
                hospital_id=hospital_id,
                email=email,
                display_name=display_name,
                password=password,
            )
            db.commit()
        except (BootstrapError, ValueError) as exc:
            db.rollback()
            print(f"Bootstrap failed: {exc}", file=sys.stderr)
            return 1

    print(f"Bootstrap completed for user_id={user.user_id} in hospital_id={hospital_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
