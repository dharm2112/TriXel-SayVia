"""Private patient visit tracking, OTP email verification, WS tickets, rescheduling, and recovery routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Appointment
from app.schemas import AssistantLanguage
from app.services.booking import (
    BookingConflictError,
    BookingNotFoundError,
    get_eligible_available_slots,
    reschedule_appointment_atomic,
)
from app.services.notifications import (
    EmailProvider,
    build_email_provider,
    request_email_verification,
    update_notification_consent,
    verify_email_otp,
)
from app.services.queue import check_in_queue_entry, get_public_queue_snapshot
from app.services.rate_limit import voice_rate_limiter
from app.services.tracking import (
    cancel_appointment_via_tracking,
    exchange_tracking_credential,
    get_tracking_view_by_session,
    request_tracking_recovery_by_email,
    resolve_active_tracking_session,
    revoke_tracking_session,
    update_pharmacy_notification_consent,
    verify_tracking_recovery,
)
from app.services.ws_queue import issue_db_ws_ticket, queue_ws_manager

router = APIRouter(prefix="/tracking", tags=["tracking"])


def get_email_provider(settings: Settings = Depends(get_settings)) -> EmailProvider:
    return build_email_provider(settings)


def _enforce_tracking_rate_limit(request: Request, bucket: str) -> None:
    host = request.client.host if request.client else "unknown"
    if not voice_rate_limiter.check(f"tracking:{bucket}:{host}"):
        raise HTTPException(
            status_code=429,
            detail={"code": "TRACKING_RATE_LIMITED", "message": "Too many tracking requests. Please wait a moment."},
        )


class TrackingExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tracking_reference: str = Field(min_length=4, max_length=32)
    tracking_secret: str = Field(min_length=16, max_length=256)


class TrackingCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool


class TrackingRescheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: UUID
    confirm: bool


class TrackingRecoverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    token_hint: str | None = Field(default=None, max_length=16)


class TrackingRecoverVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    code: str = Field(min_length=4, max_length=12)


class NotificationEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    consent_enabled: bool = True
    locale: AssistantLanguage = AssistantLanguage.ENGLISH_INDIA


class NotificationVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=4, max_length=12)


class NotificationConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent_enabled: bool


@router.post("/exchange")
def exchange_credential(
    body: TrackingExchangeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_tracking_rate_limit(request, "exchange")
    session_token, view = exchange_tracking_credential(
        db,
        hospital_id=settings.hospital_id,
        tracking_reference=body.tracking_reference,
        tracking_secret=body.tracking_secret,
    )
    return {"session_token": session_token, "tracking": view}


@router.get("/me")
def get_my_tracking(
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."},
        )
    return get_tracking_view_by_session(
        db,
        hospital_id=settings.hospital_id,
        session_token=x_tracking_session,
    )


@router.delete("/me", status_code=204)
def clear_my_tracking_session(
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    if not x_tracking_session:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."},
        )
    revoke_tracking_session(
        db,
        hospital_id=settings.hospital_id,
        session_token=x_tracking_session,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/me/ws-ticket")
def issue_tracking_ws_ticket(
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    appt = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == settings.hospital_id,
            Appointment.appointment_id == t_session.appointment_id,
        )
    )
    ticket = issue_db_ws_ticket(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        doctor_id=appt.doctor_id if appt else None,
    )
    return {"ws_ticket": ticket, "expires_in_seconds": 60}


@router.post("/me/check-in")
async def self_check_in(
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    entry = check_in_queue_entry(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        window_minutes=settings.queue_checkin_window_minutes,
        late_grace_minutes=settings.queue_checkin_late_grace_minutes,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=settings.hospital_id, queue_date=entry.queue_date, doctor_id=entry.doctor_id)
    await queue_ws_manager.broadcast(settings.hospital_id, snapshot, doctor_id=entry.doctor_id, appointment_id=t_session.appointment_id)
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)


@router.post("/me/cancel")
async def cancel_via_tracking(
    body: TrackingCancelRequest,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not body.confirm:
        raise HTTPException(status_code=422, detail={"code": "CONFIRMATION_REQUIRED", "message": "Explicit confirmation is required to cancel."})
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    view = cancel_appointment_via_tracking(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    snapshot = get_public_queue_snapshot(db, hospital_id=settings.hospital_id)
    await queue_ws_manager.broadcast(settings.hospital_id, snapshot)
    return view


@router.get("/me/slots")
def list_tracking_reschedule_slots(
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    appt = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == settings.hospital_id,
            Appointment.appointment_id == t_session.appointment_id,
        )
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."})
    rows = get_eligible_available_slots(
        db,
        hospital_id=settings.hospital_id,
        doctor_id=appt.doctor_id,
        patient_id=appt.patient_id,
        limit=12,
    )
    return [
        {
            "slot_id": str(slot.slot_id),
            "doctor_id": str(doc.doctor_id),
            "doctor_name": doc.display_name,
            "department_name": dept_name,
            "starts_at": slot.starts_at.isoformat(),
            "ends_at": slot.ends_at.isoformat(),
        }
        for slot, doc, dept_name in rows
    ]


@router.post("/me/reschedule")
async def reschedule_via_tracking(
    body: TrackingRescheduleRequest,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not body.confirm:
        raise HTTPException(status_code=422, detail={"code": "CONFIRMATION_REQUIRED", "message": "Explicit confirmation is required to reschedule."})
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    try:
        await reschedule_appointment_atomic(
            db,
            hospital_id=settings.hospital_id,
            appointment_id=t_session.appointment_id,
            new_slot_id=body.slot_id,
            idempotency_key=idempotency_key,
            audit_action="appointment.tracking_rescheduled",
        )
    except BookingNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message}) from exc
    except BookingConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)


@router.post("/recover")
async def recover_tracking_access(
    body: TrackingRecoverRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_provider: EmailProvider = Depends(get_email_provider),
) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_tracking_rate_limit(request, "recover")
    await request_tracking_recovery_by_email(
        db,
        hospital_id=settings.hospital_id,
        raw_email=body.email,
        email_provider=email_provider,
        token_hint=body.token_hint,
    )
    return {
        "message": "If a verified appointment email matches, a recovery verification code has been sent."
    }


@router.post("/recover/verify")
def verify_recover_tracking_access(
    body: TrackingRecoverVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_tracking_rate_limit(request, "recover-verify")
    session_token, view = verify_tracking_recovery(
        db,
        hospital_id=settings.hospital_id,
        raw_email=body.email,
        code=body.code,
    )
    return {"session_token": session_token, "tracking": view}


@router.post("/me/notifications/email")
async def enroll_notification_email(
    body: NotificationEmailRequest,
    request: Request,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_provider: EmailProvider = Depends(get_email_provider),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_tracking_rate_limit(request, "otp-send")
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    await request_email_verification(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        raw_email=body.email,
        consent_enabled=body.consent_enabled,
        locale=body.locale.value,
        email_provider=email_provider,
    )
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)


@router.post("/me/notifications/verify")
def verify_notification_email(
    body: NotificationVerifyRequest,
    request: Request,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_tracking_rate_limit(request, "otp-verify")
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    verify_email_otp(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        code=body.code,
    )
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)


@router.patch("/me/notifications/consent")
def patch_notification_consent(
    body: NotificationConsentRequest,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(status_code=401, detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."})
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    update_notification_consent(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        consent_enabled=body.consent_enabled,
    )
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)


@router.post("/me/notifications/pharmacy")
def update_pharmacy_notification_preference(
    body: NotificationConsentRequest,
    response: Response,
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    if not x_tracking_session:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TRACKING_SESSION", "message": "Tracking session is missing or expired."},
        )
    t_session, _cred = resolve_active_tracking_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
    update_pharmacy_notification_consent(
        db,
        hospital_id=settings.hospital_id,
        appointment_id=t_session.appointment_id,
        consent_enabled=body.consent_enabled,
    )
    return get_tracking_view_by_session(db, hospital_id=settings.hospital_id, session_token=x_tracking_session)
