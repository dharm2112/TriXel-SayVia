"""Phase 2.5 hardening tests: scheduled check-in window, 20-way PG call-next, credential isolation, WS tickets, PG LISTEN/NOTIFY, rescheduling, and recovery."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import os
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.providers import parse_decision_text
from app.auth.permissions import StaffRole
from app.config import get_settings
from app.main import app
from app.models import (
    Appointment,
    AppointmentSlot,
    AppointmentTrackingCredential,
    Department,
    Doctor,
    Hospital,
    NotificationOutbox,
    Patient,
    QueueEntry,
    VoiceConversationSession,
)
from app.seed import seed_demo_data
from app.services.booking import book_appointment_atomic, reschedule_appointment_atomic
from app.services.notifications import (
    get_local_email_capture,
    normalize_spoken_email,
    process_pending_outbox_batch,
    request_email_verification,
    verify_email_otp,
)
from app.services.queue import call_next_patient, check_in_queue_entry, get_hospital_local_date
from app.services.ws_queue import QueueConnectionManager, ws_ticket_store


def _seed_doctor_and_slots(
    db: Session,
    *,
    hospital_id: UUID,
    doc_name: str,
    start_times: list[datetime],
) -> tuple[UUID, Doctor, list[AppointmentSlot]]:
    dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id).limit(1))
    if dept is None:
        dept = Department(department_id=uuid4(), hospital_id=hospital_id, name="Cardiology", is_active=True)
        db.add(dept)
        db.flush()
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hospital_id,
        department_id=dept.department_id,
        display_name=doc_name,
        specialty="Cardiology",
        profile_summary=f"{doc_name} profile",
        is_active=True,
    )
    db.add(doc)
    db.flush()
    slots: list[AppointmentSlot] = []
    for st in start_times:
        sl = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=hospital_id,
            doctor_id=doc.doctor_id,
            starts_at=st,
            ends_at=st + timedelta(minutes=20),
            status="available",
        )
        db.add(sl)
        slots.append(sl)
    db.flush()
    return dept.department_id, doc, slots


def _create_patient(db: Session, *, hospital_id: UUID, idx: int) -> Patient:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=f"Hardening Patient {idx}",
        full_name_key=f"hardening patient {idx}",
        date_of_birth=date(1992, 1, 1) + timedelta(days=idx),
        identity_verification_status="verified",
        gender="prefer_not_to_say",
        mobile_number=f"+91987652{idx:04d}",
        status="active",
    )
    db.add(p)
    db.flush()
    return p


def test_checkin_window_enforcement_timezone_and_staff_override(
    client: TestClient,
    db_session: Session,
    create_staff_context,
) -> None:
    get_local_email_capture().sent.clear()
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    cookies, headers = create_staff_context(StaffRole.RECEPTIONIST.value)

    now = datetime.now(timezone.utc)
    early_start = now + timedelta(hours=4)
    open_start = now + timedelta(minutes=45)
    dept_id, doc, slots = _seed_doctor_and_slots(
        db_session,
        hospital_id=hospital_id,
        doc_name="Dr. Window Test",
        start_times=[early_start, open_start],
    )
    p1 = _create_patient(db_session, hospital_id=hospital_id, idx=1)
    p2 = _create_patient(db_session, hospital_id=hospital_id, idx=2)
    db_session.commit()

    b_early = asyncio.run(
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
    b_open = asyncio.run(
        book_appointment_atomic(
            db_session,
            hospital_id=hospital_id,
            patient_id=p2.patient_id,
            department_id=dept_id,
            doctor_id=doc.doctor_id,
            slot_id=slots[1].slot_id,
            scope="staff",
        )
    )

    # Scheduled patients must NOT be in waiting count
    assert b_early.queue_entry is not None and b_early.queue_entry.status == "scheduled"

    # Exchange early appointment tracking credential
    ex_early = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": b_early.tracking_reference, "tracking_secret": b_early.tracking_secret},
    ).json()
    assert ex_early["tracking"]["check_in_available"] is False

    # Self check-in too early (>120 min before) must be rejected 409
    ci_early = client.post(
        "/api/v1/tracking/me/check-in",
        headers={"X-Tracking-Session": ex_early["session_token"]},
    )
    assert ci_early.status_code == 409
    assert ci_early.json()["detail"]["code"] in {"CHECKIN_TOO_EARLY", "CHECKIN_FUTURE_DATE"}

    # Generic PATCH /staff/queue/{id} cannot bypass check-in window either
    bypass = client.patch(
        f"/api/v1/staff/queue/{b_early.queue_entry.queue_entry_id}",
        headers=headers,
        cookies=cookies,
        json={"status": "waiting"},
    )
    assert bypass.status_code == 409

    # Staff override requires override_reason and succeeds when provided
    no_reason = client.post(
        f"/api/v1/staff/queue/check-in/{b_early.appointment.appointment_id}",
        headers=headers,
        cookies=cookies,
        json={"allow_override": True},
    )
    assert no_reason.status_code == 422

    override_ok = client.post(
        f"/api/v1/staff/queue/check-in/{b_early.appointment.appointment_id}",
        headers=headers,
        cookies=cookies,
        json={"allow_override": True, "override_reason": "Elderly patient arrived early"},
    )
    assert override_ok.status_code == 200
    assert override_ok.json()["status"] == "waiting"

    # Open window patient can self check-in idempotently
    ex_open = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": b_open.tracking_reference, "tracking_secret": b_open.tracking_secret},
    ).json()
    assert ex_open["tracking"]["check_in_available"] is True
    ci1 = client.post("/api/v1/tracking/me/check-in", headers={"X-Tracking-Session": ex_open["session_token"]})
    ci2 = client.post("/api/v1/tracking/me/check-in", headers={"X-Tracking-Session": ex_open["session_token"]})
    assert ci1.status_code == 200 and ci2.status_code == 200
    assert ci1.json()["queue_status"] == "waiting"


def test_tracking_credential_never_persisted_in_voice_session_and_ws_ticket_security(
    client: TestClient, db_session: Session
) -> None:
    get_local_email_capture().sent.clear()
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    now = datetime.now(timezone.utc)
    dept_id, doc, slots = _seed_doctor_and_slots(
        db_session,
        hospital_id=hospital_id,
        doc_name="Dr. Voice Sec",
        start_times=[now + timedelta(minutes=30)],
    )
    db_session.commit()

    # Create voice session and complete a voice booking
    sess_resp = client.post("/api/v1/voice/sessions", json={"language": "en-IN", "consent_acknowledged": True})
    assert sess_resp.status_code == 201
    v_tok = sess_resp.json()["session_token"]
    v_hdr = {"X-Voice-Session": v_tok}

    for phrase in [
        "I want to book an appointment",
        "I have fever and cough",
        "Kiran Patel",
        "40",
        "9876543219",
        "1",
        "1",
        "Yes confirm",
    ]:
        r = client.post("/api/v1/voice/turns", headers=v_hdr, json={"text": phrase, "language": "en-IN"})
        assert r.status_code == 200, (phrase, r.text)

    confirm_meta = r.json()["booking_metadata"]
    assert confirm_meta["tracking_reference"].startswith("SV-")
    raw_secret = confirm_meta["tracking_secret"]
    assert raw_secret

    # Verify persisted voice_sessions.booking_state NEVER stores raw tracking_secret!
    db_session.expire_all()
    vs = db_session.scalar(select(VoiceConversationSession).limit(1))
    assert vs is not None
    assert "tracking_secret" not in (vs.booking_state or {})

    # Public queue token alone CANNOT disclose private details in voice assistant
    pub_q = client.post(
        "/api/v1/voice/turns",
        headers=v_hdr,
        json={"text": "What is status of token A-999?", "language": "en-IN"},
    )
    assert pub_q.status_code == 200
    assert "privacy" in pub_q.json()["decision"]["response_text"].lower()

    # Exchange tracking credential -> issue single-use WS ticket -> replay rejected
    exch = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": confirm_meta["tracking_reference"], "tracking_secret": raw_secret},
    )
    assert exch.status_code == 200
    t_sess = exch.json()["session_token"]

    ticket_resp = client.post("/api/v1/tracking/me/ws-ticket", headers={"X-Tracking-Session": t_sess})
    assert ticket_resp.status_code == 200
    ticket = ticket_resp.json()["ws_ticket"]

    # Reusable tracking_session in WS query param MUST be rejected
    with TestClient(app) as ws_client:
        with pytest.raises(Exception):
            with ws_client.websocket_connect(f"/api/v1/ws/queue?tracking_session={t_sess}"):
                pass

        # Single-use ticket connects cleanly and cannot be replayed
        with ws_client.websocket_connect(f"/api/v1/ws/queue?ws_ticket={ticket}") as ws:
            snap = ws.receive_json()
            assert snap["event"] == "queue.updated"
    assert ws_ticket_store.consume(ticket) is None


def test_reschedule_recovery_temporary_ineligibility_and_groq_think_strip(
    client: TestClient, db_session: Session
) -> None:
    get_local_email_capture().sent.clear()
    seed_demo_data(db_session)
    hospital_id = get_settings().hospital_id
    now = datetime.now(timezone.utc)
    dept_id, doc, slots = _seed_doctor_and_slots(
        db_session,
        hospital_id=hospital_id,
        doc_name="Dr. Resched",
        start_times=[now + timedelta(minutes=30), now + timedelta(minutes=60), now + timedelta(hours=3)],
    )
    p1 = _create_patient(db_session, hospital_id=hospital_id, idx=10)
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
    check_in_queue_entry(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, allow_override=True)
    asyncio.run(
        request_email_verification(
            db_session,
            hospital_id=hospital_id,
            appointment_id=b1.appointment.appointment_id,
            raw_email="resched@example.com",
            consent_enabled=True,
            locale="en-IN",
            email_provider=get_local_email_capture(),
        )
    )
    import re

    otp = re.search(r"\b(\d{6})\b", get_local_email_capture().sent[0].text_body).group(1)
    verify_email_otp(db_session, hospital_id=hospital_id, appointment_id=b1.appointment.appointment_id, code=otp)
    assert db_session.scalar(select(func.count()).select_from(NotificationOutbox)) == 1

    # Reschedule via tracking API -> old slot released, new slot booked, outbox job suppressed
    exch = client.post(
        "/api/v1/tracking/exchange",
        json={"tracking_reference": b1.tracking_reference, "tracking_secret": b1.tracking_secret},
    ).json()
    resch = client.post(
        "/api/v1/tracking/me/reschedule",
        headers={"X-Tracking-Session": exch["session_token"]},
        json={"slot_id": str(slots[2].slot_id), "confirm": True},
    )
    assert resch.status_code == 200
    assert resch.json()["queue_status"] == "scheduled"
    db_session.expire_all()
    assert db_session.get(AppointmentSlot, slots[0].slot_id).status == "available"
    assert db_session.get(AppointmentSlot, slots[2].slot_id).status == "booked"
    outbox = db_session.scalar(select(NotificationOutbox).limit(1))
    assert outbox.status == "suppressed" and outbox.last_error == "rescheduled"

    # Anti-enumeration tracking recovery
    rec_ok = client.post("/api/v1/tracking/recover", json={"email": "resched@example.com"})
    rec_unknown = client.post("/api/v1/tracking/recover", json={"email": "nobody@example.com"})
    assert rec_ok.status_code == 200 and rec_unknown.status_code == 200
    assert rec_ok.json()["message"] == rec_unknown.json()["message"]

    # Groq <think>...</think> stripping in parse_decision_text
    raw_qwen = (
        "<think>User wants hospital hours.</think>\n```json\n"
        '{"detected_language":"en-IN","intent":"hospital_info","action_class":"read_only",'
        '"retrieval":{"required":false,"query":""},'
        '"database_lookup":{"required":false},'
        '"proposed_action":{"name":"none","parameters":{}},'
        '"missing_information":[],"clarification_required":false,"confirmation_required":false,'
        '"response_text":"Our OPD hours are 9 AM to 6 PM.","safety_flags":[],"human_escalation_required":false}\n```'
    )
    parsed = parse_decision_text(raw_qwen, "Groq LLM")
    assert parsed.intent.value == "hospital_info"


def test_postgres_20_simultaneous_call_next_and_cross_instance_ws_sync() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL is not set.")

    from alembic import command
    from alembic.config import Config as AlembicConfig

    prev_db_url = os.environ.get("DATABASE_URL")
    prev_unpooled = os.environ.get("DATABASE_URL_UNPOOLED")
    os.environ["DATABASE_URL"] = pg_url
    os.environ["DATABASE_URL_UNPOOLED"] = pg_url
    get_settings.cache_clear()
    try:
        alembic_cfg = AlembicConfig("alembic.ini")
        command.upgrade(alembic_cfg, "head")
    finally:
        if prev_db_url is not None:
            os.environ["DATABASE_URL"] = prev_db_url
        else:
            os.environ.pop("DATABASE_URL", None)
        if prev_unpooled is not None:
            os.environ["DATABASE_URL_UNPOOLED"] = prev_unpooled
        else:
            os.environ.pop("DATABASE_URL_UNPOOLED", None)
        get_settings.cache_clear()
    engine = create_engine(pg_url, pool_size=20, max_overflow=5, future=True)
    SessionMaker = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    hospital_id = get_settings().hospital_id

    with SessionMaker() as db:
        seed_demo_data(db)
        now = datetime.now(timezone.utc)
        dept_id, doc, slots = _seed_doctor_and_slots(
            db,
            hospital_id=hospital_id,
            doc_name="Dr. PG20",
            start_times=[now + timedelta(minutes=20 + (30 * i)) for i in range(3)],
        )
        for i in range(3):
            p = _create_patient(db, hospital_id=hospital_id, idx=100 + i)
            b = asyncio.run(
                book_appointment_atomic(
                    db,
                    hospital_id=hospital_id,
                    patient_id=p.patient_id,
                    department_id=dept_id,
                    doctor_id=doc.doctor_id,
                    slot_id=slots[i].slot_id,
                    scope="staff",
                )
            )
            check_in_queue_entry(db, hospital_id=hospital_id, appointment_id=b.appointment.appointment_id, allow_override=True)
        db.commit()
        q_date = get_hospital_local_date(db, hospital_id)
        target_doctor_id = doc.doctor_id

    def _try_call_next(_i: int) -> str:
        with SessionMaker() as s:
            try:
                entry = call_next_patient(s, hospital_id=hospital_id, queue_date=q_date, doctor_id=target_doctor_id)
                s.commit()
                return entry.token_number if entry else "none"
            except Exception as exc:
                s.rollback()
                return f"err:{getattr(exc, 'status_code', type(exc).__name__)}"

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_try_call_next, range(20)))

    called = [r for r in results if r.startswith("A-")]
    assert len(called) == 1, f"Expected exactly 1 called patient across 20 concurrent Call Next requests, got: {results}"

    # Two independent QueueConnectionManager instances syncing via PostgreSQL LISTEN/NOTIFY
    async def _verify_two_instances() -> None:
        mgr_a = QueueConnectionManager()
        mgr_b = QueueConnectionManager()
        mgr_a.configure_postgres_sync(pg_url)
        mgr_b.configure_postgres_sync(pg_url)
        await mgr_b.start_listener()
        await asyncio.sleep(0.5)

        received: list[dict[str, object]] = []

        class _FakeWS:
            async def accept(self) -> None:
                pass

            async def send_json(self, data: dict[str, object]) -> None:
                received.append(data)

        await mgr_b.connect(hospital_id, _FakeWS(), doctor_id=target_doctor_id)  # type: ignore[arg-type]
        await mgr_a.broadcast(
            hospital_id,
            {"event": "queue.updated", "current_serving_token": called[0], "waiting_count": 2},
            doctor_id=target_doctor_id,
        )
        for _ in range(20):
            if received:
                break
            await asyncio.sleep(0.1)
        await mgr_b.stop_listener()
        assert len(received) == 1
        assert received[0]["current_serving_token"] == called[0]

    asyncio.run(_verify_two_instances())
    engine.dispose()
