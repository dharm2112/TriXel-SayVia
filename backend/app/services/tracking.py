"""Private visit tracking credentials, session exchange, timeline derivation, and authorized actions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentNotificationPreference,
    AppointmentTrackingCredential,
    Department,
    Doctor,
    Hospital,
    PharmacyOrder,
    QueueEntry,
    TrackingRecoveryChallenge,
    TrackingSession,
)
from app.config import get_settings
from app.services.audit import record_audit_event
from app.services.queue import (
    count_patients_ahead_for_entry,
    estimate_wait_for_entry,
    evaluate_checkin_eligibility,
    get_queue_control,
    update_queue_entry_status,
)

_REF_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
TRACKING_CREDENTIAL_TTL = timedelta(days=7)
TRACKING_SESSION_TTL = timedelta(hours=12)


def hash_tracking_secret(raw_secret: str) -> str:
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_tracking_reference(year: int) -> str:
    code = "".join(secrets.choice(_REF_ALPHABET) for _ in range(6))
    return f"SV-{year}-{code}"


def _mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    local, domain = email.split("@", 1)
    masked_local = f"{local[0]}***{local[-1]}" if len(local) > 2 else f"{local[0]}*"
    dom_parts = domain.split(".", 1)
    dom_name = dom_parts[0]
    masked_dom = f"{dom_name[0]}***{dom_name[-1]}" if len(dom_name) > 2 else f"{dom_name[0]}*"
    return f"{masked_local}@{masked_dom}" + (f".{dom_parts[1]}" if len(dom_parts) > 1 else "")


def issue_tracking_credential(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    appointment_starts_at: datetime,
    now: datetime | None = None,
) -> tuple[str, str]:
    """Create and persist a private tracking credential inside the booking transaction."""
    current_time = now or datetime.now(timezone.utc)
    raw_secret = secrets.token_urlsafe(32)
    year = _as_utc(appointment_starts_at).year
    ref = _generate_tracking_reference(year)
    expires_at = max(current_time, _as_utc(appointment_starts_at)) + TRACKING_CREDENTIAL_TTL

    cred = AppointmentTrackingCredential(
        credential_id=uuid4(),
        hospital_id=hospital_id,
        appointment_id=appointment_id,
        tracking_reference=ref,
        token_hash=hash_tracking_secret(raw_secret),
        expires_at=expires_at,
    )
    db.add(cred)
    db.flush()
    return ref, raw_secret


def _build_timeline(
    *,
    appointment: Appointment,
    queue_entry: QueueEntry | None,
) -> list[dict[str, object]]:
    q_status = queue_entry.status if queue_entry is not None else "scheduled"
    is_cancelled = appointment.status == "cancelled" or q_status in {"cancelled", "rescheduled"}
    is_no_show = appointment.status == "no_show" or q_status == "no_show"

    checked_in = queue_entry is not None and (
        queue_entry.checked_in_at is not None or q_status in {"checked_in", "waiting", "called", "serving", "completed"}
    )
    waiting = queue_entry is not None and q_status in {"waiting", "called", "serving", "completed"}
    in_consult = queue_entry is not None and q_status in {"called", "serving", "completed"}
    completed = appointment.status == "completed" or q_status == "completed"

    steps = [
        {
            "step": "booked",
            "label": "Appointment booked",
            "completed": True,
            "current": not checked_in and not is_cancelled and not is_no_show,
            "timestamp": _as_utc(appointment.created_at).isoformat(),
        },
        {
            "step": "checked_in",
            "label": "Checked in",
            "completed": checked_in,
            "current": checked_in and not waiting and not is_cancelled,
            "timestamp": _as_utc(queue_entry.checked_in_at).isoformat() if (queue_entry and queue_entry.checked_in_at) else None,
        },
        {
            "step": "waiting",
            "label": "Waiting in queue",
            "completed": in_consult or completed,
            "current": q_status == "waiting",
            "timestamp": None,
        },
        {
            "step": "consultation",
            "label": "Called / In consultation",
            "completed": completed,
            "current": q_status in {"called", "serving"},
            "timestamp": _as_utc(queue_entry.serving_started_at or queue_entry.called_at).isoformat()
            if (queue_entry and (queue_entry.serving_started_at or queue_entry.called_at))
            else None,
        },
        {
            "step": "completed",
            "label": "Consultation completed",
            "completed": completed,
            "current": completed,
            "timestamp": _as_utc(queue_entry.completed_at).isoformat() if (queue_entry and queue_entry.completed_at and completed) else None,
        },
    ]
    if is_cancelled:
        steps.append(
            {
                "step": "cancelled",
                "label": "Cancelled",
                "completed": True,
                "current": True,
                "timestamp": _as_utc(appointment.updated_at).isoformat(),
            }
        )
    elif is_no_show:
        steps.append(
            {
                "step": "no_show",
                "label": "Missed turn (No-show)",
                "completed": True,
                "current": True,
                "timestamp": _as_utc(appointment.updated_at).isoformat(),
            }
        )
    return steps


def _build_tracking_view(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    tracking_reference: str,
) -> dict[str, object]:
    row = db.execute(
        select(
            Appointment,
            Hospital.name,
            Doctor.display_name,
            Doctor.specialty,
            Department.name,
        )
        .join(Hospital, Hospital.hospital_id == Appointment.hospital_id)
        .join(
            Doctor,
            (Doctor.hospital_id == Appointment.hospital_id) & (Doctor.doctor_id == Appointment.doctor_id),
        )
        .join(
            Department,
            (Department.hospital_id == Doctor.hospital_id) & (Department.department_id == Doctor.department_id),
        )
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "TRACKING_NOT_FOUND", "message": "Tracking record was not found."})

    appointment, hospital_name, doctor_name, doctor_specialty, department_name = row
    queue_entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment_id,
        )
    )
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment_id,
        )
    )

    current_serving = None
    ahead = 0
    est_mins = 0
    est_range = "—"
    is_paused = False
    pause_reason = None
    delay_minutes = 0
    check_in_available = False
    check_in_opens_at = None
    check_in_unavailable_reason = None
    settings = get_settings()
    if queue_entry is not None:
        current_serving = db.scalar(
            select(QueueEntry.token_number)
            .where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.doctor_id == queue_entry.doctor_id,
                QueueEntry.queue_date == queue_entry.queue_date,
                QueueEntry.status.in_(("serving", "called")),
            )
            .order_by(QueueEntry.called_at.desc(), QueueEntry.token_sequence.desc())
            .limit(1)
        )
        ahead = count_patients_ahead_for_entry(db, queue_entry)
        ctrl = get_queue_control(
            db,
            hospital_id=hospital_id,
            doctor_id=queue_entry.doctor_id,
            queue_date=queue_entry.queue_date,
        )
        est_mins, est_range, is_paused, delay_minutes = estimate_wait_for_entry(
            db,
            entry=queue_entry,
            ahead=ahead,
            control=ctrl,
        )
        if ctrl and is_paused:
            pause_reason = ctrl.pause_reason
        if queue_entry.status == "scheduled":
            elig = evaluate_checkin_eligibility(
                db,
                entry=queue_entry,
                appointment=appointment,
                window_minutes=settings.queue_checkin_window_minutes,
                late_grace_minutes=settings.queue_checkin_late_grace_minutes,
            )
            check_in_available = bool(elig["allowed"])
            check_in_opens_at = elig["opens_at"]
            check_in_unavailable_reason = elig["message"]

    pharmacy_orders = db.scalars(
        select(PharmacyOrder)
        .where(
            PharmacyOrder.hospital_id == appointment.hospital_id,
            PharmacyOrder.appointment_id == appointment.appointment_id,
            PharmacyOrder.fulfillment_status != "superseded",
        )
        .order_by(PharmacyOrder.created_at.desc())
    ).all()
    pharmacy_order = pharmacy_orders[0] if pharmacy_orders else None
    timeline = _build_timeline(appointment=appointment, queue_entry=queue_entry)
    if pharmacy_orders:
        statuses = {po.fulfillment_status for po in pharmacy_orders}
        if "partially_dispensed" in statuses:
            agg_status = "partially_dispensed"
        elif "clarification_required" in statuses:
            agg_status = "clarification_required"
        elif "ready_for_collection" in statuses:
            agg_status = "ready_for_collection"
        elif "preparing" in statuses or "under_review" in statuses:
            agg_status = "preparing"
        elif "pending" in statuses or "awaiting_patient_verification" in statuses:
            agg_status = "pending"
        elif "closed_external" in statuses and statuses == {"closed_external"}:
            agg_status = "closed_external"
        elif "cancelled" in statuses and statuses == {"cancelled"}:
            agg_status = "cancelled"
        else:
            agg_status = "dispensed" if "dispensed" in statuses else pharmacy_orders[0].fulfillment_status

        timeline.append(
            {
                "step": "prescription_available",
                "label": "Prescription available",
                "completed": True,
            }
        )
        if agg_status == "closed_external":
            timeline.append(
                {
                    "step": "pharmacy_external",
                    "label": "External pharmacy selected",
                    "completed": True,
                }
            )
        elif agg_status == "cancelled":
            timeline.append(
                {
                    "step": "pharmacy_cancelled",
                    "label": "Prescription cancelled",
                    "completed": False,
                }
            )
        elif agg_status == "clarification_required":
            timeline.append(
                {
                    "step": "pharmacy_clarification",
                    "label": "Clarification in progress",
                    "completed": False,
                }
            )
        else:
            timeline.append(
                {
                    "step": "pharmacy_preparing",
                    "label": "Awaiting pharmacy review" if agg_status == "pending" else "Pharmacy preparing",
                    "completed": agg_status in {"ready_for_collection", "partially_dispensed", "dispensed"},
                }
            )
            if agg_status == "ready_for_collection":
                timeline.append(
                    {
                        "step": "pharmacy_ready",
                        "label": "Ready for collection",
                        "completed": False,
                    }
                )
            elif agg_status == "partially_dispensed":
                timeline.append(
                    {
                        "step": "pharmacy_partial",
                        "label": "Partially collected — remaining medicines pending",
                        "completed": False,
                    }
                )
            elif agg_status == "dispensed":
                timeline.append(
                    {
                        "step": "pharmacy_dispensed",
                        "label": "Medicines collected",
                        "completed": True,
                    }
                )

    return {
        "tracking_reference": tracking_reference,
        "hospital_name": hospital_name,
        "appointment_status": appointment.status,
        "doctor_id": str(appointment.doctor_id),
        "doctor_name": doctor_name,
        "doctor_specialty": doctor_specialty,
        "department_name": department_name,
        "starts_at": _as_utc(appointment.starts_at).isoformat(),
        "ends_at": _as_utc(appointment.ends_at).isoformat(),
        "token_number": queue_entry.token_number if queue_entry else None,
        "queue_status": queue_entry.status if queue_entry else appointment.status,
        "queue_date": queue_entry.queue_date.isoformat() if queue_entry else None,
        "current_serving_token": current_serving,
        "patients_ahead": ahead,
        "estimated_wait_minutes": est_mins,
        "estimated_wait_range": est_range,
        "queue_paused": is_paused,
        "pause_reason": pause_reason,
        "delay_minutes": delay_minutes,
        "check_in_available": check_in_available,
        "check_in_opens_at": check_in_opens_at,
        "check_in_unavailable_reason": check_in_unavailable_reason,
        "timeline": timeline,
        "pharmacy": (
            {
                "pharmacy_reference": pharmacy_order.pharmacy_reference,
                "fulfillment_status": agg_status,
                "pharmacy_choice": pharmacy_order.pharmacy_choice,
                "medicine_ready_notify_consent": any(
                    bool(po.medicine_ready_notify_consent) for po in pharmacy_orders
                ),
            }
            if pharmacy_order is not None
            else None
        ),
        "notifications": {
            "has_email": bool(pref and pref.email),
            "masked_email": _mask_email(pref.email) if pref else None,
            "email_verified": bool(pref and pref.email_verified),
            "consent_enabled": bool(pref and pref.consent_enabled),
        },
    }


def update_pharmacy_notification_consent(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    consent_enabled: bool,
) -> None:
    orders = db.scalars(
        select(PharmacyOrder).where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.appointment_id == appointment_id,
            PharmacyOrder.fulfillment_status != "superseded",
        )
    ).all()
    if not orders:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "PHARMACY_ORDER_NOT_FOUND",
                "message": "No active pharmacy order was found for this appointment.",
            },
        )
    for po in orders:
        po.medicine_ready_notify_consent = bool(consent_enabled)
    db.commit()


def exchange_tracking_credential(
    db: Session,
    *,
    hospital_id: UUID,
    tracking_reference: str,
    tracking_secret: str,
    now: datetime | None = None,
) -> tuple[str, dict[str, object]]:
    """Exchange a valid private tracking credential for a short-lived tracking session token."""
    current_time = now or datetime.now(timezone.utc)
    ref_norm = tracking_reference.strip().upper()
    sec_norm = tracking_secret.strip()
    if not ref_norm or not sec_norm:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_CREDENTIAL", "message": "Tracking reference or credential is invalid or expired."},
        )

    cred = db.scalar(
        select(AppointmentTrackingCredential).where(
            AppointmentTrackingCredential.hospital_id == hospital_id,
            AppointmentTrackingCredential.tracking_reference == ref_norm,
            AppointmentTrackingCredential.token_hash == hash_tracking_secret(sec_norm),
        )
    )
    if cred is None or cred.revoked_at is not None or _as_utc(cred.expires_at) <= current_time:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_CREDENTIAL", "message": "Tracking reference or credential is invalid or expired."},
        )

    session_token = secrets.token_urlsafe(32)
    t_session = TrackingSession(
        tracking_session_id=uuid4(),
        hospital_id=hospital_id,
        appointment_id=cred.appointment_id,
        session_token_hash=hash_tracking_secret(session_token),
        expires_at=min(_as_utc(cred.expires_at), current_time + TRACKING_SESSION_TTL),
    )
    db.add(t_session)
    db.commit()

    view = _build_tracking_view(
        db,
        hospital_id=hospital_id,
        appointment_id=cred.appointment_id,
        tracking_reference=cred.tracking_reference,
    )
    return session_token, view


def resolve_active_tracking_session(
    db: Session,
    *,
    hospital_id: UUID,
    session_token: str,
    now: datetime | None = None,
) -> tuple[TrackingSession, AppointmentTrackingCredential]:
    current_time = now or datetime.now(timezone.utc)
    cleaned = session_token.strip()
    if not cleaned:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."},
        )
    t_session = db.scalar(
        select(TrackingSession).where(
            TrackingSession.hospital_id == hospital_id,
            TrackingSession.session_token_hash == hash_tracking_secret(cleaned),
        )
    )
    if t_session is None or t_session.revoked_at is not None or _as_utc(t_session.expires_at) <= current_time:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is invalid or expired."},
        )
    cred = db.scalar(
        select(AppointmentTrackingCredential).where(
            AppointmentTrackingCredential.hospital_id == hospital_id,
            AppointmentTrackingCredential.appointment_id == t_session.appointment_id,
        )
    )
    if cred is None or cred.revoked_at is not None:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking credential has been revoked."},
        )
    return t_session, cred


def get_tracking_view_by_session(
    db: Session,
    *,
    hospital_id: UUID,
    session_token: str,
) -> dict[str, object]:
    t_session, cred = resolve_active_tracking_session(
        db,
        hospital_id=hospital_id,
        session_token=session_token,
    )
    return _build_tracking_view(
        db,
        hospital_id=hospital_id,
        appointment_id=t_session.appointment_id,
        tracking_reference=cred.tracking_reference,
    )


def revoke_tracking_session(
    db: Session,
    *,
    hospital_id: UUID,
    session_token: str,
) -> None:
    t_session, _ = resolve_active_tracking_session(
        db,
        hospital_id=hospital_id,
        session_token=session_token,
    )
    t_session.revoked_at = datetime.now(timezone.utc)
    db.commit()


def cancel_appointment_via_tracking(
    db: Session,
    *,
    hospital_id: UUID,
    session_token: str,
) -> dict[str, object]:
    t_session, cred = resolve_active_tracking_session(
        db,
        hospital_id=hospital_id,
        session_token=session_token,
    )
    entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == t_session.appointment_id,
        )
    )
    if entry is None:
        raise HTTPException(status_code=404, detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Appointment queue entry was not found."})

    update_queue_entry_status(
        db,
        hospital_id=hospital_id,
        queue_entry_id=entry.queue_entry_id,
        new_status="cancelled",
    )
    record_audit_event(
        db,
        "appointment.tracking_cancelled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=None,
        target_type="appointment",
        target_id=t_session.appointment_id,
        details={"tracking_reference": cred.tracking_reference},
        commit=False,
    )
    db.commit()
    return _build_tracking_view(
        db,
        hospital_id=hospital_id,
        appointment_id=t_session.appointment_id,
        tracking_reference=cred.tracking_reference,
    )


def rotate_tracking_credential(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID | None = None,
    reason: str = "reissued",
    now: datetime | None = None,
) -> tuple[str, str]:
    """Revoke existing tracking credentials/sessions for an appointment and issue a fresh pair."""
    current_time = now or datetime.now(timezone.utc)
    appt = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."})

    # Revoke active sessions and delete/revoke previous credential
    active_sessions = db.scalars(
        select(TrackingSession).where(
            TrackingSession.hospital_id == hospital_id,
            TrackingSession.appointment_id == appointment_id,
            TrackingSession.revoked_at.is_(None),
        )
    ).all()
    for sess in active_sessions:
        sess.revoked_at = current_time

    existing_cred = db.scalar(
        select(AppointmentTrackingCredential).where(
            AppointmentTrackingCredential.hospital_id == hospital_id,
            AppointmentTrackingCredential.appointment_id == appointment_id,
        )
    )
    raw_secret = secrets.token_urlsafe(32)
    year = _as_utc(appt.starts_at).year
    ref = _generate_tracking_reference(year)
    expires_at = max(current_time, _as_utc(appt.starts_at)) + TRACKING_CREDENTIAL_TTL

    if existing_cred is not None:
        existing_cred.tracking_reference = ref
        existing_cred.token_hash = hash_tracking_secret(raw_secret)
        existing_cred.expires_at = expires_at
        existing_cred.revoked_at = None
    else:
        db.add(
            AppointmentTrackingCredential(
                credential_id=uuid4(),
                hospital_id=hospital_id,
                appointment_id=appointment_id,
                tracking_reference=ref,
                token_hash=hash_tracking_secret(raw_secret),
                expires_at=expires_at,
            )
        )

    record_audit_event(
        db,
        "tracking.credential_rotated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="appointment",
        target_id=appointment_id,
        details={"reason": reason, "tracking_reference": ref},
        commit=False,
    )
    db.commit()
    return ref, raw_secret


RECOVERY_OTP_TTL = timedelta(minutes=15)
MAX_RECOVERY_ATTEMPTS = 5


async def request_tracking_recovery_by_email(
    db: Session,
    *,
    hospital_id: UUID,
    raw_email: str,
    email_provider,
    token_hint: str | None = None,
    now: datetime | None = None,
) -> None:
    """Issue a short-lived recovery OTP without rotating active credentials until verified."""
    from app.services.notifications import normalize_spoken_email

    current_time = now or datetime.now(timezone.utc)
    try:
        normalized = normalize_spoken_email(raw_email)
    except HTTPException:
        return

    stmt = (
        select(AppointmentNotificationPreference, QueueEntry.token_number)
        .join(Appointment, Appointment.appointment_id == AppointmentNotificationPreference.appointment_id)
        .outerjoin(QueueEntry, QueueEntry.appointment_id == Appointment.appointment_id)
        .where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.email == normalized,
            AppointmentNotificationPreference.email_verified.is_(True),
            Appointment.status.in_(("scheduled", "confirmed")),
        )
        .order_by(Appointment.starts_at.desc())
    )
    rows = db.execute(stmt).all()
    if not rows:
        return

    if token_hint and token_hint.strip():
        norm_tok = token_hint.strip().upper()
        rows = [(p, t) for p, t in rows if (t or "").upper() == norm_tok]
    if len(rows) != 1:
        # Shared family email with multiple active appointments requires token disambiguation;
        # never guess or disclose unrelated appointments.
        return

    pref, _token_num = rows[0]

    # Invalidate older unverified recovery challenges for this appointment
    old_challenges = db.scalars(
        select(TrackingRecoveryChallenge).where(
            TrackingRecoveryChallenge.hospital_id == hospital_id,
            TrackingRecoveryChallenge.appointment_id == pref.appointment_id,
            TrackingRecoveryChallenge.verified_at.is_(None),
            TrackingRecoveryChallenge.invalidated_at.is_(None),
        )
    ).all()
    for ch in old_challenges:
        ch.invalidated_at = current_time

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    challenge = TrackingRecoveryChallenge(
        challenge_id=uuid4(),
        hospital_id=hospital_id,
        appointment_id=pref.appointment_id,
        email=normalized,
        code_hash=hash_tracking_secret(otp_code),
        attempts=0,
        max_attempts=MAX_RECOVERY_ATTEMPTS,
        expires_at=current_time + RECOVERY_OTP_TTL,
    )
    db.add(challenge)
    record_audit_event(
        db,
        "tracking.recovery_requested",
        "success",
        hospital_id=hospital_id,
        target_type="appointment",
        target_id=pref.appointment_id,
        commit=False,
    )
    db.commit()

    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
    hosp_name = hospital.name if hospital else "SayVia Hospital"
    subject = "SayVia tracking recovery verification code"
    text_body = (
        f"{hosp_name}\n\n"
        f"Your tracking recovery verification code is: {otp_code}\n"
        "This code expires in 15 minutes. Your existing tracking access remains active until you verify.\n\n"
        "For your privacy, no medical details are included in this email."
    )
    html_body = (
        f"<p><strong>{hosp_name}</strong></p>"
        f"<p>Your tracking recovery verification code is:</p>"
        f"<p style='font-size:24px;font-weight:bold;letter-spacing:4px;'>{otp_code}</p>"
        "<p>This code expires in 15 minutes.</p>"
    )
    try:
        await email_provider.send(
            recipient=normalized,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            idempotency_key=f"recover-otp-{challenge.challenge_id}",
        )
    except Exception:
        # Failed delivery must never lock a patient out of existing active credentials
        pass


def verify_tracking_recovery(
    db: Session,
    *,
    hospital_id: UUID,
    raw_email: str,
    code: str,
    now: datetime | None = None,
) -> tuple[str, dict[str, object]]:
    """Verify recovery OTP, then atomically rotate tracking credential and open a new session."""
    from app.services.notifications import normalize_spoken_email

    current_time = now or datetime.now(timezone.utc)
    try:
        normalized = normalize_spoken_email(raw_email)
    except HTTPException as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "RECOVERY_INVALID", "message": "Recovery code is invalid or expired."},
        ) from exc

    challenge = db.scalar(
        select(TrackingRecoveryChallenge)
        .where(
            TrackingRecoveryChallenge.hospital_id == hospital_id,
            TrackingRecoveryChallenge.email == normalized,
            TrackingRecoveryChallenge.verified_at.is_(None),
            TrackingRecoveryChallenge.invalidated_at.is_(None),
        )
        .order_by(TrackingRecoveryChallenge.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if challenge is None or _as_utc(challenge.expires_at) <= current_time:
        raise HTTPException(
            status_code=400,
            detail={"code": "RECOVERY_INVALID", "message": "Recovery code is invalid or expired."},
        )
    if challenge.attempts >= challenge.max_attempts:
        raise HTTPException(
            status_code=429,
            detail={"code": "RECOVERY_MAX_ATTEMPTS", "message": "Too many failed recovery attempts. Request a new code."},
        )

    if hash_tracking_secret(code.strip()) != challenge.code_hash:
        challenge.attempts += 1
        db.commit()
        raise HTTPException(
            status_code=400,
            detail={"code": "RECOVERY_INVALID", "message": "Recovery code is invalid or expired."},
        )

    challenge.verified_at = current_time
    ref, raw_secret = rotate_tracking_credential(
        db,
        hospital_id=hospital_id,
        appointment_id=challenge.appointment_id,
        reason="verified_email_recovery",
        now=current_time,
    )
    return exchange_tracking_credential(
        db,
        hospital_id=hospital_id,
        tracking_reference=ref,
        tracking_secret=raw_secret,
        now=current_time,
    )

