import os
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.exc import ArgumentError, IntegrityError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.db import get_db
from app.main import app
from app.models import (
    Appointment,
    AppointmentSlot,
    AuditEvent,
    Doctor,
    Hospital,
    KnowledgeChunk,
    KnowledgeDocument,
    Patient,
    StaffUser,
    VoiceConversationSession,
)
from app.schemas import AssistantLanguage
from app.seed import seed_demo_data
from app.services.knowledge import retrieve_approved_chunks


def _is_safe_postgres_test_database(database_url: str) -> bool:
    try:
        parsed_url = make_url(database_url)
    except ArgumentError:
        return False

    host = (parsed_url.host or "").lower()
    is_local_host = host in {"localhost", "127.0.0.1", "::1"}
    is_neon_test_host = host.endswith(".neon.tech") and not host.startswith("ep-silent-hill-ben21pwn")
    return (
        parsed_url.get_backend_name() == "postgresql"
        and parsed_url.database == "voicecare_test"
        and (is_local_host or is_neon_test_host)
    )


@pytest.fixture
def postgres_client(monkeypatch: pytest.MonkeyPatch, client) -> Iterator[tuple[object, object]]:
    database_url = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set POSTGRES_TEST_DATABASE_URL to run PostgreSQL integration tests.")
    if not _is_safe_postgres_test_database(database_url):
        pytest.fail(
            "POSTGRES_TEST_DATABASE_URL must target the local PostgreSQL database "
            "'voicecare_test'."
        )

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", database_url)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SESSION_SECRET", "postgres-integration-test-session-secret")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    from app.config import get_settings

    get_settings.cache_clear()
    migration_config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.downgrade(migration_config, "base")
    command.upgrade(migration_config, "head")

    engine = create_engine(database_url, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with session_factory() as session:
        seed_demo_data(session)
        session.commit()

    try:
        yield client, session_factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        get_settings.cache_clear()


def test_postgres_migrations_seed_directory_and_staff_access(postgres_client) -> None:
    client, session_factory = postgres_client

    hospital_response = client.get("/api/v1/hospital-info")
    departments_response = client.get("/api/v1/departments")
    with session_factory() as session:
        from app.auth.bootstrap import bootstrap_initial_admin

        bootstrap_initial_admin(
            session,
            hospital_id=UUID("11111111-1111-4111-8111-111111111111"),
            email="pg-admin@example.com",
            display_name="Postgres Admin",
            password="PgAdminPassword123!",
        )
        session.commit()

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "pg-admin@example.com", "password": "PgAdminPassword123!"},
    )
    cookies = {
        SESSION_COOKIE_NAME: login_response.cookies[SESSION_COOKIE_NAME],
        CSRF_COOKIE_NAME: login_response.cookies[CSRF_COOKIE_NAME],
    }
    dashboard_response = client.get(
        "/api/v1/staff/dashboard",
        headers={"X-Hospital-ID": "11111111-1111-4111-8111-111111111111"},
        cookies=cookies,
    )

    assert hospital_response.status_code == 200
    assert departments_response.status_code == 200
    assert len(departments_response.json()) == 9
    assert login_response.status_code == 200
    assert dashboard_response.status_code == 200
    assert dashboard_response.json()["role"] == "hospital_admin"

    with session_factory() as session:
        actions = session.scalars(select(AuditEvent.action)).all()
    assert "auth.login.succeeded" in actions


@pytest.mark.parametrize(
    ("database_url", "expected"),
    [
        ("postgresql+psycopg://localhost:5432/voicecare_test", True),
        ("postgresql+psycopg://localhost:5432/voicecare", False),
        ("postgresql+psycopg://db.example.test:5432/voicecare_test", False),
        ("sqlite+pysqlite:///voicecare_test", False),
        ("not-a-database-url", False),
    ],
)
def test_postgres_integration_requires_local_disposable_database(
    database_url: str,
    expected: bool,
) -> None:
    assert _is_safe_postgres_test_database(database_url) is expected


def test_postgres_tenant_isolation_constraints_and_rollback(postgres_client) -> None:
    client, session_factory = postgres_client
    hospital_a_id = "11111111-1111-4111-8111-111111111111"

    with session_factory() as session:
        from app.auth.bootstrap import bootstrap_initial_admin

        bootstrap_initial_admin(
            session,
            hospital_id=UUID(hospital_a_id),
            email="pg-tenant-admin@example.com",
            display_name="Postgres Tenant Admin",
            password="PgAdminPassword123!",
        )
        session.commit()

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "pg-tenant-admin@example.com", "password": "PgAdminPassword123!"},
    )
    assert login_response.status_code == 200
    cookies = {
        SESSION_COOKIE_NAME: login_response.cookies[SESSION_COOKIE_NAME],
        CSRF_COOKIE_NAME: login_response.cookies[CSRF_COOKIE_NAME],
    }

    with session_factory() as session:
        hospital_b = Hospital(
            hospital_id=uuid4(),
            name="Other Tenant Hospital",
            address="456 Side St",
            phone="+91-00000-00099",
            opening_hours="09:00-18:00",
            timezone="Asia/Kolkata",
            is_active=True,
        )
        session.add(hospital_b)
        session.commit()
        hospital_b_id = hospital_b.hospital_id

        doctor_a = session.scalar(select(Doctor))
        slot_a = session.scalar(select(AppointmentSlot))
        staff_user = session.scalar(select(StaffUser))
        assert doctor_a is not None and slot_a is not None and staff_user is not None

        patient_a = Patient(
            patient_id=uuid4(),
            hospital_id=doctor_a.hospital_id,
            full_name="Asha Patel",
            full_name_key="asha patel",
            date_of_birth=datetime(1990, 5, 10, tzinfo=timezone.utc).date(),
            gender="female",
            mobile_number="+919876500001",
            status="active",
        )
        session.add(patient_a)
        session.commit()

        # 1. Partial unique slot constraint: two active appointments on same slot fail.
        appt_1 = Appointment(
            appointment_id=uuid4(),
            hospital_id=doctor_a.hospital_id,
            patient_id=patient_a.patient_id,
            doctor_id=doctor_a.doctor_id,
            slot_id=slot_a.slot_id,
            starts_at=slot_a.starts_at,
            ends_at=slot_a.ends_at,
            status="scheduled",
            created_by_user_id=staff_user.user_id,
        )
        session.add(appt_1)
        session.commit()

        appt_dup = Appointment(
            appointment_id=uuid4(),
            hospital_id=doctor_a.hospital_id,
            patient_id=patient_a.patient_id,
            doctor_id=doctor_a.doctor_id,
            slot_id=slot_a.slot_id,
            starts_at=slot_a.starts_at,
            ends_at=slot_a.ends_at,
            status="confirmed",
            created_by_user_id=staff_user.user_id,
        )
        session.add(appt_dup)
        with pytest.raises(IntegrityError) as slot_exc:
            session.commit()
        assert "uq_appointments_active_slot" in str(slot_exc.value)
        session.rollback()

        # Cancelling the first appointment frees the slot under the partial unique index.
        appt_1_db = session.get(Appointment, appt_1.appointment_id)
        assert appt_1_db is not None
        appt_1_db.status = "cancelled"
        session.commit()

        appt_rebook = Appointment(
            appointment_id=uuid4(),
            hospital_id=doctor_a.hospital_id,
            patient_id=patient_a.patient_id,
            doctor_id=doctor_a.doctor_id,
            slot_id=slot_a.slot_id,
            starts_at=slot_a.starts_at,
            ends_at=slot_a.ends_at,
            status="scheduled",
            created_by_user_id=staff_user.user_id,
        )
        session.add(appt_rebook)
        session.commit()

        # 2. Composite FK constraints block cross-hospital references.
        cross_tenant_appt = Appointment(
            appointment_id=uuid4(),
            hospital_id=hospital_b_id,
            patient_id=patient_a.patient_id,
            doctor_id=doctor_a.doctor_id,
            slot_id=slot_a.slot_id,
            starts_at=slot_a.starts_at,
            ends_at=slot_a.ends_at,
            status="scheduled",
            created_by_user_id=staff_user.user_id,
        )
        session.add(cross_tenant_appt)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        cross_tenant_chunk = KnowledgeChunk(
            chunk_id=uuid4(),
            hospital_id=hospital_b_id,
            document_id=uuid4(),
            chunk_index=0,
            section_anchor="Sec",
            text="Orphan cross-tenant chunk",
        )
        session.add(cross_tenant_chunk)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # 3. Check constraint on VoiceConversationSession.locale
        bad_session = VoiceConversationSession(
            session_id=uuid4(),
            hospital_id=doctor_a.hospital_id,
            token_hash="a" * 64,
            locale="fr-FR",
            consent_acknowledged=True,
            turns=[],
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=60),
        )
        session.add(bad_session)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # 4. Transaction rollback leaves no partial Patient row persisted.
        rolled_back_patient_id = uuid4()
        session.add(
            Patient(
                patient_id=rolled_back_patient_id,
                hospital_id=doctor_a.hospital_id,
                full_name="Rolled Back User",
                full_name_key="rolled back user",
                date_of_birth=datetime(1992, 1, 1, tzinfo=timezone.utc).date(),
                gender="other",
                mobile_number="+919876500002",
                status="active",
            )
        )
        session.flush()
        session.rollback()
        assert session.get(Patient, rolled_back_patient_id) is None

    # 5. Cross-hospital API isolation check
    denied = client.get(
        "/api/v1/staff/dashboard",
        headers={"X-Hospital-ID": str(hospital_b_id)},
        cookies=cookies,
    )
    assert denied.status_code == 403
    allowed = client.get(
        "/api/v1/staff/dashboard",
        headers={"X-Hospital-ID": hospital_a_id},
        cookies=cookies,
    )
    assert allowed.status_code == 200


def test_postgres_voice_sessions_and_knowledge_fts(postgres_client) -> None:
    client, session_factory = postgres_client
    hospital_a_id = "11111111-1111-4111-8111-111111111111"

    # Voice session creation, turn persistence, and clear
    created_session = client.post(
        "/api/v1/voice/sessions",
        json={"language": "en-IN", "consent_acknowledged": True},
    )
    assert created_session.status_code == 201
    token = created_session.json()["session_token"]

    turn_resp = client.post(
        "/api/v1/voice/turns",
        json={"text": "What are the hospital opening hours?", "language": "en-IN"},
        headers={"X-Voice-Session": token},
    )
    assert turn_resp.status_code == 200

    with session_factory() as session:
        stored_session = session.scalar(select(VoiceConversationSession))
        assert stored_session is not None
        assert len(stored_session.turns) == 2
        assert stored_session.turns[0]["role"] == "user"
        assert stored_session.turns[1]["role"] == "assistant"

    cleared = client.delete(
        "/api/v1/voice/sessions/current",
        headers={"X-Voice-Session": token},
    )
    assert cleared.status_code == 204
    with session_factory() as session:
        stored_session = session.scalar(select(VoiceConversationSession))
        assert stored_session is not None
        assert stored_session.turns == []
        assert stored_session.cleared_at is not None

    # Staff login + KnowledgeDocument persistence + PostgreSQL FTS retrieval
    with session_factory() as session:
        from app.auth.bootstrap import bootstrap_initial_admin

        bootstrap_initial_admin(
            session,
            hospital_id=UUID(hospital_a_id),
            email="pg-tenant-admin@example.com",
            display_name="Postgres Tenant Admin",
            password="PgAdminPassword123!",
        )
        session.commit()

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "pg-tenant-admin@example.com", "password": "PgAdminPassword123!"},
    )
    assert login_response.status_code == 200
    cookies = {
        SESSION_COOKIE_NAME: login_response.cookies[SESSION_COOKIE_NAME],
        CSRF_COOKIE_NAME: login_response.cookies[CSRF_COOKIE_NAME],
    }
    staff_headers = {
        "X-Hospital-ID": hospital_a_id,
        "X-CSRF-Token": login_response.cookies[CSRF_COOKIE_NAME],
    }

    for title, locale, source_label, raw_text in (
        (
            "Visiting Hours EN",
            "en-IN",
            "visiting-pg-en",
            "# Visiting Hours\nGeneral ward visiting hours are 4 PM to 6 PM daily.",
        ),
        (
            "મુલાકાત સમય GU",
            "gu-IN",
            "visiting-pg-gu",
            "# મુલાકાત સમય\nદર્દીને મળવાનો સમય સાંજે 4 થી 6 વાગ્યાનો છે.",
        ),
        (
            "मुलाकात समय HI",
            "hi-IN",
            "visiting-pg-hi",
            "# मिलने का समय\nमरीज से मिलने का समय शाम 4 से 6 बजे तक है।",
        ),
    ):
        doc = client.post(
            "/api/v1/staff/knowledge-documents",
            json={
                "title": title,
                "locale": locale,
                "source_label": source_label,
                "raw_text": raw_text,
            },
            headers=staff_headers,
            cookies=cookies,
        )
        assert doc.status_code == 201
        doc_id = doc.json()["document_id"]
        approved = client.post(
            f"/api/v1/staff/knowledge-documents/{doc_id}/approve",
            json={},
            headers=staff_headers,
            cookies=cookies,
        )
        assert approved.status_code == 200

    with session_factory() as session:
        assert session.bind is not None and session.bind.dialect.name == "postgresql"
        docs = session.scalars(select(KnowledgeDocument)).all()
        chunks = session.scalars(select(KnowledgeChunk)).all()
        assert len(docs) == 3
        assert len(chunks) == 3

        en_hits = retrieve_approved_chunks(
            session,
            hospital_id=docs[0].hospital_id,
            query="general ward visiting hours on sunday",
            locale=AssistantLanguage.ENGLISH_INDIA,
        )
        assert len(en_hits) == 1
        assert en_hits[0].source_label == "visiting-pg-en"

        gu_hits = retrieve_approved_chunks(
            session,
            hospital_id=docs[0].hospital_id,
            query="દર્દીને મળવાનો સમય",
            locale=AssistantLanguage.GUJARATI,
        )
        assert len(gu_hits) == 1
        assert gu_hits[0].source_label == "visiting-pg-gu"

        hi_hits = retrieve_approved_chunks(
            session,
            hospital_id=docs[0].hospital_id,
            query="मिलने का समय",
            locale=AssistantLanguage.HINDI,
        )
        assert len(hi_hits) == 1
        assert hi_hits[0].source_label == "visiting-pg-hi"
