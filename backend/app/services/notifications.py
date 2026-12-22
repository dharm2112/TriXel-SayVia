"""Optional email collection, OTP verification, SayVia HTML templates, and transactional outbox worker."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import logging
import random
import re
import secrets
from typing import Protocol
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException
import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    Appointment,
    AppointmentNotificationPreference,
    AppointmentTrackingCredential,
    EmailVerificationChallenge,
    Hospital,
    NotificationOutbox,
    Patient,
    PharmacyOrder,
    QueueEntry,
)
from app.schemas import AssistantLanguage
from app.services.queue import (
    ELIGIBLE_WAITING_STATUSES,
    count_patients_ahead_for_entry,
    get_queue_control,
)

logger = logging.getLogger(__name__)
OTP_TTL = timedelta(minutes=15)
OTP_RESEND_COOLDOWN = timedelta(seconds=30)
MAX_OTP_ATTEMPTS = 5


class EmailDeliveryError(Exception):
    def __init__(self, message: str, *, transient: bool = True) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass(frozen=True)
class CapturedEmail:
    recipient: str
    subject: str
    html_body: str
    text_body: str
    idempotency_key: str


class EmailProvider(Protocol):
    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        html_body: str,
        text_body: str,
        idempotency_key: str,
    ) -> str: ...


class LocalMemoryEmailProvider:
    """In-memory email capture provider for local development and automated testing."""

    def __init__(self) -> None:
        self.sent: list[CapturedEmail] = []

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        html_body: str,
        text_body: str,
        idempotency_key: str,
    ) -> str:
        self.sent.append(
            CapturedEmail(
                recipient=recipient,
                subject=subject,
                html_body=html_body,
                text_body=text_body,
                idempotency_key=idempotency_key,
            )
        )
        return f"local-{len(self.sent)}"


class ResendEmailProvider:
    """Production Resend transactional email provider with Idempotency-Key support."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.client = client

    async def send(
        self,
        *,
        recipient: str,
        subject: str,
        html_body: str,
        text_body: str,
        idempotency_key: str,
    ) -> str:
        api_key = (
            self.settings.resend_api_key.get_secret_value().strip()
            if self.settings.resend_api_key
            else ""
        )
        if not api_key:
            raise EmailDeliveryError("Resend API key is not configured.", transient=False)

        url = f"{self.settings.resend_base_url.rstrip('/')}/emails"
        payload = {
            "from": self.settings.email_from_address,
            "to": [recipient],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        }
        try:
            if self.client is not None:
                resp = await self.client.post(url, json=payload, headers=headers, timeout=10.0)
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise EmailDeliveryError("Email provider could not be reached.", transient=True) from exc

        if resp.status_code in {429, 500, 502, 503, 504}:
            raise EmailDeliveryError(f"Transient email provider error ({resp.status_code}).", transient=True)
        if resp.status_code not in {200, 201}:
            raise EmailDeliveryError(f"Permanent email provider error ({resp.status_code}).", transient=False)

        data = resp.json()
        return str(data.get("id") or f"resend-{idempotency_key}")


_LOCAL_EMAIL_CAPTURE = LocalMemoryEmailProvider()


def get_local_email_capture() -> LocalMemoryEmailProvider:
    return _LOCAL_EMAIL_CAPTURE


def build_email_provider(settings: Settings) -> EmailProvider:
    if settings.email_provider == "resend":
        return ResendEmailProvider(settings)
    return _LOCAL_EMAIL_CAPTURE


def normalize_spoken_email(raw: str) -> str:
    """Normalize spoken email phrases ('at', 'dot', 'underscore', 'dash') and validate."""
    text = raw.strip().lower()
    text = re.sub(r"\s+at\s+the\s+rate\s+", "@", text)
    text = re.sub(r"\s+at\s+", "@", text)
    text = re.sub(r"\s+dot\s+", ".", text)
    text = re.sub(r"\s+underscore\s+", "_", text)
    text = re.sub(r"\s+(?:dash|hyphen)\s+", "-", text)
    text = re.sub(r"\s+", "", text)
    try:
        info = validate_email(text, check_deliverability=False)
        return info.normalized
    except EmailNotValidError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_EMAIL", "message": "Please provide a valid email address."},
        ) from exc


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def render_verification_email(
    *,
    hospital_name: str,
    code: str,
    locale: str,
) -> tuple[str, str, str]:
    safe_hospital = html.escape(hospital_name)
    if locale == AssistantLanguage.HINDI.value:
        subject = "अपना ईमेल सत्यापित करें | SayVia"
        text_body = f"{hospital_name}\n\nआपका SayVia कतार सूचना सत्यापन कोड है: {code}\nयह कोड 15 मिनट के लिए मान्य है।\n\nधन्यवाद,\nSayVia"
        heading = "ईमेल सत्यापन"
        lead = f"<strong>{safe_hospital}</strong> की कतार सूचनाएँ सक्षम करने के लिए यह कोड दर्ज करें:"
    elif locale == AssistantLanguage.GUJARATI.value:
        subject = "તમારો ઈમેલ ચકાસો | SayVia"
        text_body = f"{hospital_name}\n\nતમારો SayVia કતાર સૂચના ચકાસણી કોડ છે: {code}\nઆ કોડ 15 મિનિટ માટે માન્ય છે.\n\nઆભાર,\nSayVia"
        heading = "ઈમેલ ચકાસણી"
        lead = f"<strong>{safe_hospital}</strong> ની કતાર સૂચનાઓ શરૂ કરવા આ કોડ દાખલ કરો:"
    else:
        subject = "Verify your email for queue alerts | SayVia"
        text_body = f"{hospital_name}\n\nYour SayVia queue alert verification code is: {code}\nThis code expires in 15 minutes.\n\nThank you,\nSayVia"
        heading = "Email verification"
        lead = f"Enter this one-time code to enable queue alerts from <strong>{safe_hospital}</strong>:"

    html_body = f"""<!doctype html>
<html><body style="font-family:Inter,Arial,sans-serif;background:#f8fafc;color:#0f172a;padding:24px;">
  <div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:16px;padding:28px;">
    <div style="font-size:20px;font-weight:700;color:#0e5888;margin-bottom:8px;">SayVia</div>
    <h1 style="font-size:18px;margin:0 0 12px 0;">{heading}</h1>
    <p style="font-size:14px;line-height:1.6;margin:0 0 16px 0;">{lead}</p>
    <div style="font-size:28px;font-weight:700;letter-spacing:6px;color:#0e5888;background:#eff6ff;padding:14px 20px;border-radius:10px;text-align:center;">{html.escape(code)}</div>
    <p style="font-size:12px;color:#64748b;margin-top:18px;">If you did not request queue alerts, you can ignore this email.</p>
  </div>
</body></html>"""
    return subject, html_body, text_body


def render_medicine_ready_email(
    *,
    hospital_name: str,
    tracking_url: str,
    locale: str = "en-IN",
) -> tuple[str, str, str]:
    safe_hospital = escape(hospital_name)
    safe_url = escape(tracking_url)
    if locale == "hi-IN":
        subject = "आपका फार्मेसी ऑर्डर तैयार है | SayVia"
        heading = "आपका फार्मेसी ऑर्डर तैयार है"
        body_line = "आपकी दवाइयाँ अस्पताल की फार्मेसी में लेने के लिए तैयार हैं। ताज़ा स्थिति के लिए अपना प्राइवेट ट्रैकर देखें।"
        btn_label = "मेरा स्टेटस देखें"
    elif locale == "gu-IN":
        subject = "તમારો ફાર્મસી ઓર્ડર તૈયાર છે | SayVia"
        heading = "તમારો ફાર્મસી ઓર્ડર તૈયાર છે"
        body_line = "તમારી દવાઓ હોસ્પિટલની ફાર્મસી પરથી લેવા માટે તૈયાર છે. નવીનતમ સ્થિતિ માટે તમારું પ્રાઈવેટ ટ્રેકર જુઓ."
        btn_label = "મારું સ્ટેટસ જુઓ"
    else:
        subject = "Your pharmacy order is ready | SayVia"
        heading = "Your pharmacy order is ready"
        body_line = "Your order is ready for collection at the hospital pharmacy. Please check your private tracker for the latest status."
        btn_label = "Track my visit"

    html = (
        "<div style='font-family:Inter,Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;'>"
        f"<div style='font-size:13px;font-weight:700;color:#0E5888;margin-bottom:8px;'>SayVia · {safe_hospital}</div>"
        f"<h2 style='margin:0 0 12px;color:#0f172a;font-size:20px;'>{heading}</h2>"
        f"<p style='color:#334155;font-size:15px;line-height:1.5;'>{body_line}</p>"
        f"<p style='margin:20px 0;'><a href='{safe_url}' style='display:inline-block;background:#0E5888;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600;'>{btn_label}</a></p>"
        "<p style='color:#64748b;font-size:12px;'>For your privacy, no medication names or clinical details are included in this email.</p>"
        "</div>"
    )
    text = f"{heading}\n\n{body_line}\n\n{btn_label}: {tracking_url}"
    return subject, html, text


def queue_medicine_ready_notification(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID | None,
    pharmacy_order_id: UUID,
    prescription_version_id: UUID,
) -> bool:
    if appointment_id is None:
        return False
    order = db.scalar(
        select(PharmacyOrder).where(
            PharmacyOrder.hospital_id == hospital_id,
            PharmacyOrder.pharmacy_order_id == pharmacy_order_id,
        )
    )
    if (
        order is None
        or not order.medicine_ready_notify_consent
        or order.fulfillment_status != "ready_for_collection"
        or order.pharmacy_choice == "external_pharmacy"
    ):
        return False
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment_id,
        )
    )
    if pref is None or not pref.email or not pref.email_verified or pref.opted_out_at is not None:
        return False

    event_key = f"med_ready:{pharmacy_order_id}:{prescription_version_id}"
    exists = db.scalar(
        select(NotificationOutbox.outbox_id).where(
            NotificationOutbox.hospital_id == hospital_id,
            NotificationOutbox.event_key == event_key,
        )
    )
    if exists is not None:
        return False

    db.add(
        NotificationOutbox(
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            event_key=event_key,
            notification_cycle=pref.notification_cycle,
            recipient_email=pref.email,
            locale=pref.locale or "en-IN",
            status="pending",
        )
    )
    db.flush()
    return True


def render_near_turn_email(
    *,
    hospital_name: str,
    patients_ahead: int,
    tracking_url: str,
    locale: str,
) -> tuple[str, str, str]:
    safe_hospital = html.escape(hospital_name)
    safe_url = html.escape(tracking_url)
    if locale == AssistantLanguage.HINDI.value:
        subject = "आपकी बारी आने वाली है | SayVia"
        if patients_ahead <= 0:
            msg = "अब आपकी बारी है। कृपया प्रतीक्षा क्षेत्र के पास रहें।"
        elif patients_ahead == 1:
            msg = "आपसे आगे 1 मरीज़ प्रतीक्षा कर रहा है।"
        else:
            msg = f"आपसे आगे {patients_ahead} मरीज़ प्रतीक्षा कर रहे हैं।"
        cta = "अपनी बारी ट्रैक करें"
        note = "कृपया प्रतीक्षा क्षेत्र के पास रहें ताकि टोकन पुकारे जाने पर आप तैयार रहें।"
        heading = "आपकी बारी आने वाली है"
    elif locale == AssistantLanguage.GUJARATI.value:
        subject = "તમારો વારો આવવાની તૈયારીમાં છે | SayVia"
        if patients_ahead <= 0:
            msg = "હવે તમારો વારો છે. કૃપા કરીને પ્રતીક્ષા વિસ્તાર નજીક રહો."
        elif patients_ahead == 1:
            msg = "તમારી આગળ 1 દર્દી રાહ જોઈ રહ્યા છે."
        else:
            msg = f"તમારી આગળ {patients_ahead} દર્દીઓ રાહ જોઈ રહ્યા છે."
        cta = "તમારો વારો ટ્રૅક કરો"
        note = "ટોકન બોલાવવામાં આવે ત્યારે તમે તૈયાર રહો તે માટે પ્રતીક્ષા વિસ્તાર નજીક રહો."
        heading = "તમારો વારો નજીક છે"
    else:
        subject = "Your turn is approaching | SayVia"
        if patients_ahead <= 0:
            msg = "You're next. Please stay near the waiting area."
        elif patients_ahead == 1:
            msg = "One patient is waiting ahead of you."
        else:
            msg = f"{patients_ahead} patients are waiting ahead of you." if patients_ahead != 2 else "Two patients are waiting ahead of you."
        cta = "Track my turn"
        note = "Please stay near the waiting area so you are ready when your token is called."
        heading = "Your turn is approaching"

    text_body = f"{hospital_name}\n\nHello,\n\n{msg}\n{note}\n\nTrack your turn: {tracking_url}\n\nThank you,\nSayVia"
    html_body = f"""<!doctype html>
<html><body style="font-family:Inter,Arial,sans-serif;background:#f8fafc;color:#0f172a;padding:24px;">
  <div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:16px;padding:28px;">
    <div style="font-size:20px;font-weight:700;color:#0e5888;margin-bottom:4px;">SayVia</div>
    <div style="font-size:12px;color:#64748b;margin-bottom:16px;">{safe_hospital}</div>
    <h1 style="font-size:18px;margin:0 0 12px 0;">{heading}</h1>
    <p style="font-size:15px;font-weight:600;color:#0f172a;margin:0 0 8px 0;">{html.escape(msg)}</p>
    <p style="font-size:14px;line-height:1.6;color:#334155;margin:0 0 20px 0;">{html.escape(note)}</p>
    <a href="{safe_url}" style="display:inline-block;background:#0e5888;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 20px;border-radius:10px;">{cta}</a>
    <p style="font-size:12px;color:#64748b;margin-top:20px;">You can manage or stop alerts anytime from your tracking page.</p>
  </div>
</body></html>"""
    return subject, html_body, text_body


async def request_email_verification(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    raw_email: str,
    consent_enabled: bool,
    locale: str,
    email_provider: EmailProvider,
    now: datetime | None = None,
) -> AppointmentNotificationPreference:
    """Save/update optional email, enforce cooldown, issue OTP challenge, and send verification email."""
    current_time = now or datetime.now(timezone.utc)
    normalized_email = normalize_spoken_email(raw_email)

    appt = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.appointment_id == appointment_id,
        )
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."})

    # Cooldown check on most recent active challenge
    latest = db.scalar(
        select(EmailVerificationChallenge)
        .where(
            EmailVerificationChallenge.hospital_id == hospital_id,
            EmailVerificationChallenge.appointment_id == appointment_id,
            EmailVerificationChallenge.invalidated_at.is_(None),
            EmailVerificationChallenge.verified_at.is_(None),
        )
        .order_by(EmailVerificationChallenge.created_at.desc())
        .limit(1)
    )
    if latest is not None:
        created_utc = latest.created_at if latest.created_at.tzinfo else latest.created_at.replace(tzinfo=timezone.utc)
        if (current_time - created_utc) < OTP_RESEND_COOLDOWN:
            raise HTTPException(
                status_code=429,
                detail={"code": "OTP_RESEND_COOLDOWN", "message": "Please wait 30 seconds before requesting another code."},
            )
        latest.invalidated_at = current_time

    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment_id,
        )
    )
    if pref is None:
        pref = AppointmentNotificationPreference(
            preference_id=uuid4(),
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            patient_id=appt.patient_id,
            email=normalized_email,
            email_verified=False,
            consent_enabled=consent_enabled,
            locale=locale,
        )
        db.add(pref)
    else:
        if pref.email != normalized_email:
            pref.email = normalized_email
            pref.email_verified = False
        pref.consent_enabled = consent_enabled
        pref.locale = locale
        if consent_enabled:
            pref.opted_out_at = None

    patient = db.scalar(select(Patient).where(Patient.hospital_id == hospital_id, Patient.patient_id == appt.patient_id))
    if patient is not None and not patient.email:
        patient.email = normalized_email

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    challenge = EmailVerificationChallenge(
        challenge_id=uuid4(),
        hospital_id=hospital_id,
        appointment_id=appointment_id,
        email=normalized_email,
        code_hash=_hash_code(otp_code),
        attempts=0,
        max_attempts=MAX_OTP_ATTEMPTS,
        expires_at=current_time + OTP_TTL,
    )
    db.add(challenge)
    db.commit()

    hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
    hospital_name = hospital.name if hospital else "SayVia Hospital"
    subject, html_body, text_body = render_verification_email(
        hospital_name=hospital_name,
        code=otp_code,
        locale=locale,
    )
    try:
        await email_provider.send(
            recipient=normalized_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            idempotency_key=f"verify-{challenge.challenge_id}",
        )
    except EmailDeliveryError:
        logger.warning("Verification email delivery failed for appointment %s", appointment_id)
    return pref


def verify_email_otp(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    code: str,
    now: datetime | None = None,
) -> AppointmentNotificationPreference:
    current_time = now or datetime.now(timezone.utc)
    challenge = db.scalar(
        select(EmailVerificationChallenge)
        .where(
            EmailVerificationChallenge.hospital_id == hospital_id,
            EmailVerificationChallenge.appointment_id == appointment_id,
            EmailVerificationChallenge.invalidated_at.is_(None),
            EmailVerificationChallenge.verified_at.is_(None),
        )
        .order_by(EmailVerificationChallenge.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if challenge is None:
        raise HTTPException(status_code=400, detail={"code": "OTP_INVALID", "message": "Verification code is invalid or expired."})

    exp_utc = challenge.expires_at if challenge.expires_at.tzinfo else challenge.expires_at.replace(tzinfo=timezone.utc)
    if exp_utc <= current_time:
        raise HTTPException(status_code=400, detail={"code": "OTP_EXPIRED", "message": "Verification code has expired. Request a new code."})
    if challenge.attempts >= challenge.max_attempts:
        raise HTTPException(status_code=429, detail={"code": "OTP_MAX_ATTEMPTS", "message": "Too many failed attempts. Request a new code."})

    if _hash_code(code) != challenge.code_hash:
        challenge.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail={"code": "OTP_INVALID", "message": "Verification code is incorrect."})

    challenge.verified_at = current_time
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment_id,
        )
    )
    if pref is None:
        raise HTTPException(status_code=404, detail={"code": "PREFERENCE_NOT_FOUND", "message": "Notification preference was not found."})

    pref.email_verified = True
    db.flush()

    # If the patient's queue entry is already within the near-turn threshold, enqueue immediately!
    entry = db.scalar(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.appointment_id == appointment_id,
        )
    )
    if entry is not None:
        evaluate_near_turn_notifications_for_queue(
            db,
            hospital_id=hospital_id,
            doctor_id=entry.doctor_id,
            queue_date=entry.queue_date,
        )
    db.commit()
    return pref


def update_notification_consent(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    consent_enabled: bool,
    now: datetime | None = None,
) -> AppointmentNotificationPreference:
    current_time = now or datetime.now(timezone.utc)
    pref = db.scalar(
        select(AppointmentNotificationPreference).where(
            AppointmentNotificationPreference.hospital_id == hospital_id,
            AppointmentNotificationPreference.appointment_id == appointment_id,
        )
    )
    if pref is None:
        appt = db.scalar(
            select(Appointment).where(
                Appointment.hospital_id == hospital_id,
                Appointment.appointment_id == appointment_id,
            )
        )
        if appt is None:
            raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment was not found."})
        pref = AppointmentNotificationPreference(
            preference_id=uuid4(),
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            patient_id=appt.patient_id,
            consent_enabled=consent_enabled,
        )
        db.add(pref)
    else:
        pref.consent_enabled = consent_enabled
        if not consent_enabled:
            pref.opted_out_at = current_time
            db.execute(
                update(NotificationOutbox)
                .where(
                    NotificationOutbox.hospital_id == hospital_id,
                    NotificationOutbox.appointment_id == appointment_id,
                    NotificationOutbox.status == "pending",
                )
                .values(status="suppressed", last_error="opted_out")
            )
        else:
            pref.opted_out_at = None
    db.commit()
    return pref


def evaluate_near_turn_notifications_for_queue(
    db: Session,
    *,
    hospital_id: UUID,
    doctor_id: UUID,
    queue_date: date,
    threshold: int = 2,
) -> int:
    """Enqueue transactional outbox jobs for eligible waiting patients with <= `threshold` ahead."""
    ctrl = get_queue_control(db, hospital_id=hospital_id, doctor_id=doctor_id, queue_date=queue_date)
    if ctrl is not None and ctrl.is_paused:
        return 0

    waiting_entries = db.scalars(
        select(QueueEntry)
        .where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.doctor_id == doctor_id,
            QueueEntry.queue_date == queue_date,
            QueueEntry.status.in_(ELIGIBLE_WAITING_STATUSES),
        )
        .order_by(QueueEntry.queue_order.asc(), QueueEntry.token_sequence.asc())
    ).all()

    enqueued = 0
    now = datetime.now(timezone.utc)
    for idx, entry in enumerate(waiting_entries):
        if idx > threshold or entry.appointment_id is None:
            continue
        pref = db.scalar(
            select(AppointmentNotificationPreference).where(
                AppointmentNotificationPreference.hospital_id == hospital_id,
                AppointmentNotificationPreference.appointment_id == entry.appointment_id,
            )
        )
        if (
            pref is None
            or not pref.email
            or not pref.email_verified
            or not pref.consent_enabled
            or pref.opted_out_at is not None
            or pref.near_turn_sent_at is not None
        ):
            continue

        event_key = f"near_turn:{entry.appointment_id}:c{pref.notification_cycle}"
        existing_job = db.scalar(
            select(NotificationOutbox).where(NotificationOutbox.event_key == event_key)
        )
        if existing_job is not None:
            if existing_job.status == "suppressed" and existing_job.last_error == "temporarily_ineligible":
                existing_job.status = "pending"
                existing_job.recipient_email = pref.email
                existing_job.locale = pref.locale
                existing_job.patients_ahead_at_enqueue = idx
                existing_job.attempts = 0
                existing_job.last_error = None
                existing_job.next_attempt_at = now
                pref.near_turn_sent_at = now
                enqueued += 1
            continue

        job = NotificationOutbox(
            outbox_id=uuid4(),
            hospital_id=hospital_id,
            appointment_id=entry.appointment_id,
            event_key=event_key,
            channel="email",
            recipient_email=pref.email,
            locale=pref.locale,
            notification_cycle=pref.notification_cycle,
            patients_ahead_at_enqueue=idx,
            status="pending",
            next_attempt_at=now,
        )
        try:
            with db.begin_nested():
                db.add(job)
                db.flush()
            pref.near_turn_sent_at = now
            enqueued += 1
        except IntegrityError:
            continue
    return enqueued


def recover_abandoned_outbox_jobs(db: Session, *, stale_after_seconds: int = 120) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    res = db.execute(
        update(NotificationOutbox)
        .where(
            NotificationOutbox.status == "processing",
            NotificationOutbox.locked_at < cutoff,
        )
        .values(status="pending", locked_at=None, locked_by=None)
    )
    db.commit()
    return int(res.rowcount or 0)


async def process_pending_outbox_batch(
    db: Session,
    *,
    email_provider: EmailProvider,
    settings: Settings,
    worker_id: str = "worker-1",
    batch_size: int = 20,
) -> dict[str, int]:
    """Claim pending outbox jobs with SKIP LOCKED, release DB locks before HTTP send, and record results."""
    now = datetime.now(timezone.utc)
    jobs = db.scalars(
        select(NotificationOutbox)
        .where(
            NotificationOutbox.status == "pending",
            NotificationOutbox.next_attempt_at <= now,
        )
        .order_by(NotificationOutbox.next_attempt_at.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()

    if not jobs:
        return {"claimed": 0, "sent": 0, "suppressed": 0, "retried": 0, "failed": 0}

    claimed_ids: list[UUID] = []
    for job in jobs:
        job.status = "processing"
        job.locked_at = now
        job.locked_by = worker_id
        claimed_ids.append(job.outbox_id)
    db.commit()

    stats = {"claimed": len(claimed_ids), "sent": 0, "suppressed": 0, "retried": 0, "failed": 0}
    for oid in claimed_ids:
        job = db.get(NotificationOutbox, oid)
        if job is None:
            continue

        # Revalidate live eligibility before external send (never send stale emails!)
        appt = db.scalar(
            select(Appointment).where(
                Appointment.hospital_id == job.hospital_id,
                Appointment.appointment_id == job.appointment_id,
            )
        )
        entry = db.scalar(
            select(QueueEntry).where(
                QueueEntry.hospital_id == job.hospital_id,
                QueueEntry.appointment_id == job.appointment_id,
            )
        )
        pref = db.scalar(
            select(AppointmentNotificationPreference).where(
                AppointmentNotificationPreference.hospital_id == job.hospital_id,
                AppointmentNotificationPreference.appointment_id == job.appointment_id,
            )
        )
        ctrl = (
            get_queue_control(db, hospital_id=job.hospital_id, doctor_id=entry.doctor_id, queue_date=entry.queue_date)
            if entry is not None
            else None
        )
        if (job.event_key or "").startswith("med_ready:"):
            po = db.scalar(
                select(PharmacyOrder)
                .where(
                    PharmacyOrder.hospital_id == job.hospital_id,
                    PharmacyOrder.appointment_id == job.appointment_id,
                    PharmacyOrder.fulfillment_status == "ready_for_collection",
                )
                .order_by(PharmacyOrder.created_at.desc())
                .limit(1)
            )
            if (
                po is None
                or not po.medicine_ready_notify_consent
                or po.pharmacy_choice == "external_pharmacy"
                or pref is None
                or not pref.email_verified
                or pref.email != job.recipient_email
                or pref.opted_out_at is not None
            ):
                job.status = "suppressed"
                job.last_error = "medicine_ready_ineligible"
                job.locked_at = None
                job.locked_by = None
                db.commit()
                stats["suppressed"] += 1
                continue
            hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == job.hospital_id))
            cred = db.scalar(
                select(AppointmentTrackingCredential).where(
                    AppointmentTrackingCredential.hospital_id == job.hospital_id,
                    AppointmentTrackingCredential.appointment_id == job.appointment_id,
                )
            )
            tracking_url = settings.tracking_base_url
            if cred is not None:
                tracking_url = f"{settings.tracking_base_url.rstrip('/')}?ref={cred.tracking_reference}"
            subject, html_body, text_body = render_medicine_ready_email(
                hospital_name=hospital.name if hospital else "SayVia Hospital",
                tracking_url=tracking_url,
                locale=job.locale,
            )
        else:
            if (
                appt is None
                or appt.status not in {"scheduled", "confirmed"}
                or entry is None
                or entry.status not in ELIGIBLE_WAITING_STATUSES
                or pref is None
                or pref.notification_cycle != job.notification_cycle
                or not pref.consent_enabled
                or not pref.email_verified
                or pref.email != job.recipient_email
                or pref.opted_out_at is not None
            ):
                job.status = "suppressed"
                job.last_error = "ineligible_at_send_time"
                job.locked_at = None
                job.locked_by = None
                db.commit()
                stats["suppressed"] += 1
                continue

            ahead = count_patients_ahead_for_entry(db, entry)
            if (ctrl is not None and ctrl.is_paused) or ahead > settings.near_turn_threshold:
                job.status = "suppressed"
                job.last_error = "temporarily_ineligible"
                job.locked_at = None
                job.locked_by = None
                pref.near_turn_sent_at = None
                db.commit()
                stats["suppressed"] += 1
                continue
            hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == job.hospital_id))
            cred = db.scalar(
                select(AppointmentTrackingCredential).where(
                    AppointmentTrackingCredential.hospital_id == job.hospital_id,
                    AppointmentTrackingCredential.appointment_id == job.appointment_id,
                )
            )
            tracking_url = settings.tracking_base_url
            if cred is not None:
                tracking_url = f"{settings.tracking_base_url.rstrip('/')}?ref={cred.tracking_reference}"

            subject, html_body, text_body = render_near_turn_email(
                hospital_name=hospital.name if hospital else "SayVia Hospital",
                patients_ahead=ahead,
                tracking_url=tracking_url,
                locale=job.locale,
            )

        # External HTTP send happens with NO database lock held
        try:
            msg_id = await email_provider.send(
                recipient=job.recipient_email,
                subject=subject,
                html_body=html_body,
                text_body=text_body,
                idempotency_key=job.event_key,
            )
            job.status = "sent"
            job.provider_message_id = msg_id[:128]
            job.sent_at = datetime.now(timezone.utc)
            job.locked_at = None
            job.locked_by = None
            db.commit()
            stats["sent"] += 1
        except EmailDeliveryError as exc:
            job.attempts += 1
            job.locked_at = None
            job.locked_by = None
            job.last_error = str(exc)[:240]
            if exc.transient and job.attempts < job.max_attempts:
                backoff = min(300, (2 ** job.attempts) + random.randint(1, 5))
                job.status = "pending"
                job.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=backoff)
                stats["retried"] += 1
            else:
                job.status = "failed"
                stats["failed"] += 1
            db.commit()

    return stats
