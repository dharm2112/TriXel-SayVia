"""Phase 2 comprehensive tests: doctor queues, private tracking, email OTP, outbox worker, and 20-step E2E."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import AppointmentSlot, Doctor, Hospital, NotificationOutbox, Patient, QueueEntry
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic
from app.services.notifications import (
    EmailDeliveryError,
    get_local_email_capture,
    normalize_spoken_email,
    process_pending_outbox_batch,
    recover_abandoned_outbox_jobs,
)
from app.services.rate_limit import voice_rate_limiter


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    voice_rate_limiter.reset()
    get_local_email_capture().sent.clear()


def _create_doctor_and_slots(db: Session, *, hospital_id: UUID, dept_id: UUID, name: str, count: int) -> tuple[Doctor, list[AppointmentSlot]]:
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept_id,
        display_name=name,
        specialty="General Physician",
        profile_summary=f"{name} profile",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    local_tz = ZoneInfo("Asia/Kolkata")
    now_local = datetime.now(timezone.utc).astimezone(local_tz)
    candidate_base = now_local + timedelta(minutes=30)
    if (candidate_base + timedelta(minutes=30 * count)).date() != candidate_base.date():
        candidate_base = datetime.combine(now_local.date() + timedelta(days=1), time(10, 0), tzinfo=local_tz)
    base = candidate_base.astimezone(timezone.utc)
    slots: list[AppointmentSlot] = []
    for i in range(count):
        sl = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=hospital_id,
            doctor_id=doc.doctor_id,
            starts_at=base + timedelta(minutes=30 * i),
            ends_at=base + timedelta(minutes=30 * (i + 1)),
            status="available",
            is_demo_schedule=True,
        )
        db.add(sl)
        slots.append(sl)
    db.flush()
    return doc, slots


def _create_patient(db: Session, *, hospital_id: UUID, idx: int) -> Patient:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=f"E2E Patient {idx}",
        full_name_key=f"e2e patient {idx}",
        date_of_birth=date(1990, 1, 1) + timedelta(days=idx),
        identity_verification_status="verified",
        gender="prefer_not_to_say",
        mobile_number=f"+91987651{idx:04d}",
        status="active",
    )
    db.add(p)
    db.flush()
    return p


def test_phase2_end_to_end_20_step_two_doctors_tracking_and_outbox(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    hospital_id = UUID("11111111-1111-4111-8111-111111111111")
    dept_id = UUID(client.get("/api/v1/departments").json()[0]["department_id"])

    dr_shah, shah_slots = _create_doctor_and_slots(db_session, hospital_id=hospital_id, dept_id=dept_id, name="Dr. Shah E2E", count=4)
    dr_patel, patel_slots = _create_doctor_and_slots(db_session, hospital_id=hospital_id, dept_id=dept_id, name="Dr. Patel E2E", count=3)
    shah_patients = [_create_patient(db_session, hospital_id=hospital_id, idx=i) for i in range(4)]
    patel_patients = [_create_patient(db_session, hospital_id=hospital_id, idx=10 + i) for i in range(3)]
    db_session.commit()

    # 1 & 2 & 3. Book 4 patients with Dr. Shah and 3 with Dr. Patel
    shah_bookings = [
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=hospital_id,
                patient_id=shah_patients[i].patient_id,
                department_id=dept_id,
                doctor_id=dr_shah.doctor_id,
                slot_id=shah_slots[i].slot_id,
                scope="staff",
            )
        )
        for i in range(4)
    ]
    patel_bookings = [
        asyncio.run(
            book_appointment_atomic(
                db_session,
                hospital_id=hospital_id,
                patient_id=patel_patients[i].patient_id,
                department_id=dept_id,
                doctor_id=dr_patel.doctor_id,
                slot_id=patel_slots[i].slot_id,
                scope="staff",
            )
        )
        for i in range(3)
    ]
    assert len({b.tracking_reference for b in shah_bookings + patel_bookings}) == 7

    # 4 & 5. Patient 4 exchanges tracking credential, enrolls spoken email, and verifies OTP
    b4 = shah_bookings[3]
    exch = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": b4.tracking_reference, "tracking_secret": b4.tracking_secret},
    )
    assert exch.status_code == 200, exch.text
    t_sess = exch.json()["session_token"]
    t_headers = {"X-Tracking-Session": t_sess}
    assert exch.json()["tracking"]["queue_status"] == "scheduled"
    assert exch.json()["tracking"]["patients_ahead"] == 0

    # Check in all 4 Dr. Shah patients and 3 Dr. Patel patients
    for b in shah_bookings + patel_bookings:
        ci = client.post(
            f"/api/v1/staff/queue/check-in/{b.appointment.appointment_id}",
            headers=headers,
            cookies=cookies,
            json={"allow_override": True, "override_reason": "E2E check-in"},
        )
        assert ci.status_code == 200, ci.text

    me_after_ci = client.get("/api/v1/tracking/me", headers=t_headers)
    assert me_after_ci.status_code == 200
    assert me_after_ci.json()["patients_ahead"] == 3  # 3 ahead in Dr. Shah's queue (Dr. Patel isolated!)

    # Enroll email using spoken normalization
    normalized = normalize_spoken_email("asha dot four at example dot com")
    assert normalized == "asha.four@example.com"
    enroll = client.post(
        "/api/v1/tracking/me/notifications/email",
        headers=t_headers,
        json={"email": "asha dot four at example dot com", "consent_enabled": True, "locale": "en-IN"},
    )
    assert enroll.status_code == 200
    assert enroll.json()["notifications"]["email_verified"] is False

    captured = get_local_email_capture().sent
    assert len(captured) == 1
    otp_match = re.search(r"\b(\d{6})\b", captured[0].text_body)
    assert otp_match is not None
    otp_code = otp_match.group(1)

    verified = client.post(
        "/api/v1/tracking/me/notifications/verify",
        headers=t_headers,
        json={"code": otp_code},
    )
    assert verified.status_code == 200
    assert verified.json()["notifications"]["email_verified"] is True

    # Verify Dr. Patel's 3rd patient sees 2 ahead (unaffected by Dr. Shah's 4 patients)
    patel_3_exch = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": patel_bookings[2].tracking_reference, "tracking_secret": patel_bookings[2].tracking_secret},
    ).json()
    assert patel_3_exch["tracking"]["patients_ahead"] == 2

    # 8, 9, 10. Receptionist calls next for Dr. Shah -> Patient 1 called, Patient 4 now has 2 ahead -> 1 outbox job!
    q_date = shah_bookings[0].queue_date.isoformat()
    call_1 = client.post(
        "/api/v1/staff/queue/call-next",
        headers=headers,
        cookies=cookies,
        json={"queue_date": q_date, "doctor_id": str(dr_shah.doctor_id)},
    )
    assert call_1.status_code == 200
    assert call_1.json()["token_number"] == shah_bookings[0].token_number

    outbox_rows = db_session.scalars(select(NotificationOutbox)).all()
    assert len(outbox_rows) == 1
    assert outbox_rows[0].appointment_id == b4.appointment.appointment_id

    # 11. Durable worker sends the near-turn email
    db_session.expire_all()
    stats = asyncio.run(
        process_pending_outbox_batch(
            db_session,
            email_provider=get_local_email_capture(),
            settings=get_settings(),
        )
    )
    assert stats["sent"] == 1
    assert len(get_local_email_capture().sent) == 2
    alert_email = get_local_email_capture().sent[1]
    assert "Two patients are waiting ahead of you" in alert_email.text_body
    assert "E2E Patient" not in alert_email.text_body  # No patient name in email!

    # 12 & 13. Tracking page reflects 2 ahead; Dr. Patel's queue unaffected
    t4_view = client.get("/api/v1/tracking/me", headers=t_headers).json()
    assert t4_view["patients_ahead"] == 2
    assert t4_view["current_serving_token"] == shah_bookings[0].token_number

    # 14, 15, 16. Patient 2 cancels -> Patient 4 now has 1 ahead; NO duplicate near-turn email!
    cancel_2 = client.patch(
        f"/api/v1/staff/queue/{shah_bookings[1].queue_entry.queue_entry_id}",
        headers=headers,
        cookies=cookies,
        json={"status": "cancelled"},
    )
    assert cancel_2.status_code == 200
    t4_after_cancel = client.get("/api/v1/tracking/me", headers=t_headers).json()
    assert t4_after_cancel["patients_ahead"] == 1
    assert db_session.scalar(select(func.count()).select_from(NotificationOutbox)) == 1

    # 17, 18, 19. Complete Patient 1 first, then Patient 4 called -> serving -> completed -> timeline reflects completed!
    comp_1 = client.patch(
        f"/api/v1/staff/queue/{shah_bookings[0].queue_entry.queue_entry_id}",
        headers=headers,
        cookies=cookies,
        json={"status": "completed"},
    )
    assert comp_1.status_code == 200
    for st in ("called", "serving", "completed"):
        upd = client.patch(
            f"/api/v1/staff/queue/{b4.queue_entry.queue_entry_id}",
            headers=headers,
            cookies=cookies,
            json={"status": st},
        )
        assert upd.status_code == 200

    # Completed cannot return to waiting
    illegal = client.patch(
        f"/api/v1/staff/queue/{b4.queue_entry.queue_entry_id}",
        headers=headers,
        cookies=cookies,
        json={"status": "waiting"},
    )
    assert illegal.status_code == 409
    assert illegal.json()["detail"]["code"] == "INVALID_QUEUE_TRANSITION"

    final_view = client.get("/api/v1/tracking/me", headers=t_headers).json()
    assert final_view["queue_status"] == "completed"
    assert final_view["timeline"][-1]["step"] == "completed"
    assert final_view["timeline"][-1]["completed"] is True

    # 20. Public queue status by token never leaks appointment_id or patient details
    pub = client.get(f"/api/v1/queue/status?token_number={b4.token_number}&queue_date={q_date}")
    assert pub.status_code == 200
    assert pub.json()["appointment_id"] is None
    assert "patient_name" not in pub.json()


def test_tracking_security_pause_and_outbox_retry_suppression(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    hospital_id = UUID("11111111-1111-4111-8111-111111111111")
    dept_id = UUID(client.get("/api/v1/departments").json()[0]["department_id"])
    doc, slots = _create_doctor_and_slots(db_session, hospital_id=hospital_id, dept_id=dept_id, name="Dr. Pause Test", count=2)
    p1 = _create_patient(db_session, hospital_id=hospital_id, idx=50)
    db_session.commit()

    b1 = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hospital_id,
            patient_id=p1.patient_id,
            department_id=dept_id,
            doctor_id=doc.doctor_id,
            slot_id=slots[0].slot_id,
            scope="staff",
        )
    )

    # Invalid tracking credential rejected
    bad = client.post("/api/v1/tracking/exchange", json={"tracking_reference": b1.tracking_reference, "tracking_secret": "wrong-secret-0000000000"})
    assert bad.status_code == 401

    # Valid exchange + shared kiosk clear revokes session
    good = client.post("/api/v1/tracking/exchange", json={"tracking_reference": b1.tracking_reference, "tracking_secret": b1.tracking_secret})
    assert good.status_code == 200
    t_tok = good.json()["session_token"]
    assert client.delete("/api/v1/tracking/me", headers={"X-Tracking-Session": t_tok}).status_code == 204
    assert client.get("/api/v1/tracking/me", headers={"X-Tracking-Session": t_tok}).status_code == 401

    # Pause blocks call-next
    q_date = b1.queue_date.isoformat()
    paused = client.post(
        "/api/v1/staff/queue/pause",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": str(doc.doctor_id), "queue_date": q_date, "pause_reason": "Emergency round"},
    )
    assert paused.status_code == 200
    blocked_call = client.post(
        "/api/v1/staff/queue/call-next",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": str(doc.doctor_id), "queue_date": q_date},
    )
    assert blocked_call.status_code == 409
    assert blocked_call.json()["detail"]["code"] == "QUEUE_PAUSED"

    # Resume allows call-next
    resumed = client.post(
        "/api/v1/staff/queue/resume",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": str(doc.doctor_id), "queue_date": q_date},
    )
    assert resumed.status_code == 200

    # Outbox transient failure -> retry, and abandoned job recovery
    job = NotificationOutbox(
        outbox_id=uuid4(),
        hospital_id=hospital_id,
        appointment_id=b1.appointment.appointment_id,
        event_key=f"near_turn:{b1.appointment.appointment_id}",
        recipient_email="test@example.com",
        locale="en-IN",
        patients_ahead_at_enqueue=0,
        status="processing",
        locked_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        locked_by="crashed-worker",
        next_attempt_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db_session.add(job)
    db_session.commit()
    assert recover_abandoned_outbox_jobs(db_session, stale_after_seconds=60) == 1

    class FailingEmailProvider:
        async def send(self, **_kwargs):
            raise EmailDeliveryError("rate limit 429", transient=True)

    # First check in p1 and ensure pref is verified & consented so it attempts send
    from app.models import AppointmentNotificationPreference
    from app.services.queue import check_in_queue_entry

    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    db_session.add(
        AppointmentNotificationPreference(
            preference_id=uuid4(),
            hospital_id=hospital_id,
            appointment_id=b1.appointment.appointment_id,
            patient_id=p1.patient_id,
            email="test@example.com",
            email_verified=True,
            consent_enabled=True,
        )
    )
    db_session.commit()

    retry_stats = asyncio.run(
        process_pending_outbox_batch(
            db_session,
            email_provider=FailingEmailProvider(),
            settings=get_settings(),
        )
    )
    assert retry_stats["retried"] == 1
