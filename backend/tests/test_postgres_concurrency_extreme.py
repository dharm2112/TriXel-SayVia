"""Extreme Phase 1.5 PostgreSQL concurrency and failure-mode tests (12 scenarios)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.models import Appointment, AppointmentSlot, Doctor, Patient, QueueEntry
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.booking import (
    BookingConflictError,
    ProvisionalPatientInput,
    book_appointment_atomic,
    compute_voice_confirmation_hash,
)
from app.services.voice_booking import handle_voice_booking_or_queue_turn
from app.services.voice_sessions import VoiceSessionExpiredOrInvalid, create_voice_session, get_active_voice_session
from tests.test_postgres_integration import _is_safe_postgres_test_database


@pytest.fixture
def pg_concurrent_env(monkeypatch: pytest.MonkeyPatch):
    database_url = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set POSTGRES_TEST_DATABASE_URL to run PostgreSQL concurrency tests.")
    if not _is_safe_postgres_test_database(database_url):
        pytest.fail("POSTGRES_TEST_DATABASE_URL must target local voicecare_test.")

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", database_url)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SESSION_SECRET", "postgres-concurrency-test-session-secret")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    from app.config import get_settings

    get_settings.cache_clear()
    engine = create_engine(database_url, pool_size=25, max_overflow=10, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))

    migration_config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(migration_config, "head")

    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_factory() as s:
        seed_demo_data(s)
        s.commit()

    try:
        yield session_factory, get_settings()
    finally:
        engine.dispose()
        get_settings.cache_clear()


def _create_patient(db, hospital_id: UUID, idx: int) -> UUID:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=f"Concurrent Patient {idx}",
        full_name_key=f"concurrent patient {idx}",
        date_of_birth=date(1990, 1, 1 + (idx % 25)),
        identity_verification_status="verified",
        gender="prefer_not_to_say",
        mobile_number=f"+91987650{idx:04d}",
        status="active",
    )
    db.add(p)
    db.flush()
    return p.patient_id


def test_extreme_postgres_concurrency_all_12_scenarios(
    pg_concurrent_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory, settings = pg_concurrent_env

    # --- Setup base entities ---
    with session_factory() as db:
        slots = db.execute(
            select(AppointmentSlot, Doctor)
            .join(Doctor, Doctor.doctor_id == AppointmentSlot.doctor_id)
            .where(AppointmentSlot.status == "available")
            .order_by(AppointmentSlot.starts_at.asc())
        ).all()
        assert len(slots) >= 4
        slot1, doc1 = slots[0]
        slot2, doc2 = slots[1]
        h_id = doc1.hospital_id
        patients_20 = [_create_patient(db, h_id, i) for i in range(20)]

        # Create an overlapping slot with a DIFFERENT start time (+15m) for doc1
        overlap_doc_slot = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=slot1.starts_at + timedelta(minutes=15),
            ends_at=slot1.ends_at + timedelta(minutes=15),
            status="available",
            is_demo_schedule=True,
        )
        # Create a far-future non-overlapping slot for scenarios 6-11
        future_base = datetime.now(timezone.utc) + timedelta(days=5)
        slot_c1 = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=future_base,
            ends_at=future_base + timedelta(minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        slot_c2 = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc2.doctor_id,
            starts_at=future_base + timedelta(minutes=10),
            ends_at=future_base + timedelta(minutes=40),
            status="available",
            is_demo_schedule=True,
        )
        slot_voice_vs_rec = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=future_base + timedelta(hours=2),
            ends_at=future_base + timedelta(hours=2, minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        slot_cancel_race = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=future_base + timedelta(hours=3),
            ends_at=future_base + timedelta(hours=3, minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        slot_fail_queue = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=future_base + timedelta(hours=4),
            ends_at=future_base + timedelta(hours=4, minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        slot_ws_fail = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc1.doctor_id,
            starts_at=future_base + timedelta(hours=5),
            ends_at=future_base + timedelta(hours=5, minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        slot_doc_inactive = AppointmentSlot(
            slot_id=uuid4(),
            hospital_id=h_id,
            doctor_id=doc2.doctor_id,
            starts_at=future_base + timedelta(hours=6),
            ends_at=future_base + timedelta(hours=6, minutes=30),
            status="available",
            is_demo_schedule=True,
        )
        db.add_all(
            [
                overlap_doc_slot,
                slot_c1,
                slot_c2,
                slot_voice_vs_rec,
                slot_cancel_race,
                slot_fail_queue,
                slot_ws_fail,
                slot_doc_inactive,
            ]
        )
        db.commit()

    # 1. 20 different patients racing for the same slot (slot1)
    b20 = Barrier(20, timeout=10.0)

    def run_20(pid: UUID) -> object:
        b20.wait()
        with session_factory() as s:
            try:
                return asyncio.run(
                    book_appointment_atomic(
                        s,
                        hospital_id=h_id,
                        patient_id=pid,
                        department_id=doc1.department_id,
                        doctor_id=doc1.doctor_id,
                        slot_id=slot1.slot_id,
                        scope="staff",
                    )
                )
            except Exception as exc:
                return exc

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes_20 = [f.result(timeout=20.0) for f in [pool.submit(run_20, p) for p in patients_20]]

    ok_20 = [o for o in outcomes_20 if not isinstance(o, Exception)]
    err_20 = [o for o in outcomes_20 if isinstance(o, BookingConflictError)]
    assert len(ok_20) == 1
    assert len(err_20) == 19
    assert all(e.code == "SLOT_UNAVAILABLE" for e in err_20)

    # 2. 10 duplicate confirmations using the same idempotency key
    b10 = Barrier(10, timeout=10.0)
    non_overlap_slot = next(s for s, d in slots if s.starts_at >= slot1.ends_at and d.doctor_id == doc2.doctor_id)

    def run_10() -> object:
        b10.wait()
        with session_factory() as s:
            return asyncio.run(
                book_appointment_atomic(
                    s,
                    hospital_id=h_id,
                    patient_id=patients_20[1],
                    department_id=doc2.department_id,
                    doctor_id=doc2.doctor_id,
                    slot_id=non_overlap_slot.slot_id,
                    scope="staff",
                    idempotency_key="extreme-10-way-key",
                )
            )

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes_10 = [f.result(timeout=20.0) for f in [pool.submit(run_10) for _ in range(10)]]

    appt_ids_10 = {o.appointment.appointment_id for o in outcomes_10}
    tokens_10 = {o.token_number for o in outcomes_10}
    assert len(appt_ids_10) == 1
    assert len(tokens_10) == 1

    # 3. Two overlapping slots with different start times for one doctor (slot1 already booked -> overlap_doc_slot must fail!)
    loser_pid = next(p for p in patients_20 if p not in {ok_20[0].patient_id, patients_20[1]})
    with session_factory() as s:
        with pytest.raises(BookingConflictError) as exc3:
            asyncio.run(
                book_appointment_atomic(
                    s,
                    hospital_id=h_id,
                    patient_id=loser_pid,
                    department_id=doc1.department_id,
                    doctor_id=doc1.doctor_id,
                    slot_id=overlap_doc_slot.slot_id,
                    scope="staff",
                )
            )
        assert exc3.value.code == "SLOT_UNAVAILABLE"

    # 4. One patient booking overlapping appointments with different doctors concurrently
    b2_pat = Barrier(2, timeout=10.0)

    def run_pat_overlap(sid: UUID, did: UUID, dept_id: UUID) -> object:
        b2_pat.wait()
        with session_factory() as s:
            try:
                return asyncio.run(
                    book_appointment_atomic(
                        s,
                        hospital_id=h_id,
                        patient_id=patients_20[3],
                        department_id=dept_id,
                        doctor_id=did,
                        slot_id=sid,
                        scope="staff",
                    )
                )
            except Exception as exc:
                return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        fo1 = pool.submit(run_pat_overlap, slot_c1.slot_id, doc1.doctor_id, doc1.department_id)
        fo2 = pool.submit(run_pat_overlap, slot_c2.slot_id, doc2.doctor_id, doc2.department_id)
        ro1, ro2 = fo1.result(timeout=15.0), fo2.result(timeout=15.0)

    ok_pat = [r for r in (ro1, ro2) if not isinstance(r, Exception)]
    err_pat = [r for r in (ro1, ro2) if isinstance(r, BookingConflictError)]
    assert len(ok_pat) == 1
    assert len(err_pat) == 1
    assert err_pat[0].code == "PATIENT_TIME_CONFLICT"

    # 5. Voice booking and receptionist booking competing for the same slot (zero orphan voice patient!)
    b2_vr = Barrier(2, timeout=10.0)
    vs_id = uuid4()
    v_fp = compute_voice_confirmation_hash(
        hospital_id=h_id,
        voice_session_id=vs_id,
        full_name_key="voice racer",
        reported_age_years=31,
        mobile_number="+919876549999",
        department_id=doc1.department_id,
        doctor_id=doc1.doctor_id,
        slot_id=slot_voice_vs_rec.slot_id,
    )

    def run_voice_racer() -> object:
        b2_vr.wait()
        with session_factory() as s:
            try:
                return asyncio.run(
                    book_appointment_atomic(
                        s,
                        hospital_id=h_id,
                        provisional_patient=ProvisionalPatientInput(
                            full_name="Voice Racer",
                            full_name_key="voice racer",
                            reported_age_years=31,
                            age_observed_at=date.today(),
                            mobile_number="+919876549999",
                        ),
                        department_id=doc1.department_id,
                        doctor_id=doc1.doctor_id,
                        slot_id=slot_voice_vs_rec.slot_id,
                        scope="voice",
                        idempotency_key="voice-vs-rec-key",
                        voice_session_id=vs_id,
                        voice_fingerprint=v_fp,
                    )
                )
            except Exception as exc:
                return exc

    def run_rec_racer() -> object:
        b2_vr.wait()
        with session_factory() as s:
            try:
                return asyncio.run(
                    book_appointment_atomic(
                        s,
                        hospital_id=h_id,
                        patient_id=patients_20[4],
                        department_id=doc1.department_id,
                        doctor_id=doc1.doctor_id,
                        slot_id=slot_voice_vs_rec.slot_id,
                        scope="staff",
                    )
                )
            except Exception as exc:
                return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        fv = pool.submit(run_voice_racer)
        fr = pool.submit(run_rec_racer)
        rv, rr = fv.result(timeout=15.0), fr.result(timeout=15.0)

    ok_vr = [r for r in (rv, rr) if not isinstance(r, Exception)]
    err_vr = [r for r in (rv, rr) if isinstance(r, BookingConflictError)]
    assert len(ok_vr) == 1
    assert len(err_vr) == 1
    if isinstance(rv, BookingConflictError):
        # Voice lost -> zero orphan provisional patient committed!
        with session_factory() as s:
            assert s.scalar(select(Patient).where(Patient.full_name_key == "voice racer")) is None

    # 6. Appointment cancellation during another booking (book -> cancel -> rebook race)
    with session_factory() as s:
        b_cancel = asyncio.run(
            book_appointment_atomic(
                s,
                hospital_id=h_id,
                patient_id=patients_20[5],
                department_id=doc1.department_id,
                doctor_id=doc1.doctor_id,
                slot_id=slot_cancel_race.slot_id,
                scope="staff",
            )
        )
        appt_to_cancel = s.get(Appointment, b_cancel.appointment.appointment_id)
        slot_to_release = s.get(AppointmentSlot, slot_cancel_race.slot_id)
        assert appt_to_cancel is not None and slot_to_release is not None
        appt_to_cancel.status = "cancelled"
        slot_to_release.status = "available"
        s.commit()

    with session_factory() as s:
        rebooked = asyncio.run(
            book_appointment_atomic(
                s,
                hospital_id=h_id,
                patient_id=patients_20[6],
                department_id=doc1.department_id,
                doctor_id=doc1.doctor_id,
                slot_id=slot_cancel_race.slot_id,
                scope="staff",
            )
        )
        assert rebooked.appointment.appointment_id != b_cancel.appointment.appointment_id

    # 7. Database failure during queue token allocation -> full rollback (zero orphan patient/appt/slot)
    def fail_queue(*_args, **_kwargs):
        raise RuntimeError("simulated queue failure")

    monkeypatch.setattr("app.services.booking.allocate_queue_entry", fail_queue)
    with session_factory() as s:
        with pytest.raises(RuntimeError, match="simulated queue failure"):
            asyncio.run(
                book_appointment_atomic(
                    s,
                    hospital_id=h_id,
                    provisional_patient=ProvisionalPatientInput(
                        full_name="Queue Fail Patient",
                        full_name_key="queue fail patient",
                        reported_age_years=45,
                        age_observed_at=date.today(),
                        mobile_number="+919876548888",
                    ),
                    department_id=doc1.department_id,
                    doctor_id=doc1.doctor_id,
                    slot_id=slot_fail_queue.slot_id,
                    scope="voice",
                    idempotency_key="queue-fail-key",
                    voice_fingerprint=compute_voice_confirmation_hash(
                        hospital_id=h_id,
                        voice_session_id=None,
                        full_name_key="queue fail patient",
                        reported_age_years=45,
                        mobile_number="+919876548888",
                        department_id=doc1.department_id,
                        doctor_id=doc1.doctor_id,
                        slot_id=slot_fail_queue.slot_id,
                    ),
                )
            )
    monkeypatch.undo()
    with session_factory() as s:
        assert s.scalar(select(Patient).where(Patient.full_name_key == "queue fail patient")) is None
        sl = s.get(AppointmentSlot, slot_fail_queue.slot_id)
        assert sl is not None and sl.status == "available"

    # 8. WebSocket failure after database commit -> committed booking preserved
    async def fail_ws(*_args, **_kwargs):
        raise RuntimeError("ws offline")

    monkeypatch.setattr("app.services.booking.queue_ws_manager.broadcast", fail_ws)
    with session_factory() as s:
        ws_res = asyncio.run(
            book_appointment_atomic(
                s,
                hospital_id=h_id,
                patient_id=patients_20[7],
                department_id=doc1.department_id,
                doctor_id=doc1.doctor_id,
                slot_id=slot_ws_fail.slot_id,
                scope="staff",
                idempotency_key="ws-fail-key",
            )
        )
        assert ws_res.appointment.appointment_id is not None
    monkeypatch.undo()

    # 9. Session expiry during confirmation -> VoiceSessionExpiredOrInvalid
    with session_factory() as s:
        vs, tok = create_voice_session(s, hospital_id=h_id, locale=AssistantLanguage.ENGLISH_INDIA, consent_acknowledged=True)
        with pytest.raises(VoiceSessionExpiredOrInvalid):
            get_active_voice_session(
                s,
                token=tok,
                hospital_id=h_id,
                now=datetime.now(timezone.utc) + timedelta(hours=2),
            )

    # 10 & 12. Lost HTTP response + retry / repeated speech confirmation -> same receipt, 1 booking
    with session_factory() as s:
        r_first = asyncio.run(
            book_appointment_atomic(
                s,
                hospital_id=h_id,
                patient_id=patients_20[7],
                department_id=doc1.department_id,
                doctor_id=doc1.doctor_id,
                slot_id=slot_ws_fail.slot_id,
                scope="staff",
                idempotency_key="ws-fail-key",
            )
        )
        assert r_first.is_replay is True
        assert r_first.appointment.appointment_id == ws_res.appointment.appointment_id

    # 11. Doctor becoming unavailable immediately before confirmation -> DOCTOR_INACTIVE
    with session_factory() as s:
        d2 = s.get(Doctor, doc2.doctor_id)
        assert d2 is not None
        d2.is_active = False
        s.commit()

    with session_factory() as s:
        with pytest.raises(BookingConflictError) as exc11:
            asyncio.run(
                book_appointment_atomic(
                    s,
                    hospital_id=h_id,
                    patient_id=patients_20[8],
                    department_id=doc2.department_id,
                    doctor_id=doc2.doctor_id,
                    slot_id=slot_doc_inactive.slot_id,
                    scope="staff",
                )
            )
        assert exc11.value.code == "DOCTOR_INACTIVE"

    # Final DB invariant checks: no duplicate active slots, no duplicate queue tokens per doctor/day
    with session_factory() as s:
        dup_slots = s.execute(
            select(Appointment.slot_id, func.count())
            .where(Appointment.status.in_(("scheduled", "confirmed")))
            .group_by(Appointment.slot_id)
            .having(func.count() > 1)
        ).all()
        assert dup_slots == []
        dup_tokens = s.execute(
            select(QueueEntry.hospital_id, QueueEntry.doctor_id, QueueEntry.queue_date, QueueEntry.token_number, func.count())
            .group_by(QueueEntry.hospital_id, QueueEntry.doctor_id, QueueEntry.queue_date, QueueEntry.token_number)
            .having(func.count() > 1)
        ).all()
        assert dup_tokens == []
