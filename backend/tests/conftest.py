import asyncio
import hashlib
import os
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["HOSPITAL_ID"] = "11111111-1111-4111-8111-111111111111"
os.environ["APP_ENV"] = "development"
os.environ.setdefault("PAYMENT_PROVIDER", "fake_local")
os.environ["SESSION_SECRET"] = "voicecare-test-session-secret-not-for-production"
os.environ["SESSION_COOKIE_SECURE"] = "false"
os.environ["SPEECH_PROVIDER"] = "azure"
os.environ["LLM_PROVIDER"] = "deterministic"

from app.auth.passwords import hash_password
from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.db import get_db
from app.main import app
from app.models import Base, Hospital, HospitalMembership, StaffSession, StaffUser

TEST_HOSPITAL_ID = UUID(os.environ["HOSPITAL_ID"])
test_engine = create_engine(
    "sqlite+pysqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


@event.listens_for(test_engine, "connect")
def enable_sqlite_foreign_keys(connection, _record) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


class _APIClient:
    def delete(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> httpx.Response:
        async def send_request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies=cookies,
            ) as client:
                return await client.delete(path, headers=headers)

        return asyncio.run(send_request())

    def get(
        self,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> httpx.Response:
        async def send_request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies=cookies,
            ) as client:
                return await client.get(path, headers=headers)

        return asyncio.run(send_request())

    def post(
        self,
        path: str,
        json: dict[str, object] | None = None,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> httpx.Response:
        async def send_request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies=cookies,
            ) as client:
                return await client.post(path, json=json, content=content, headers=headers)

        return asyncio.run(send_request())

    def patch(
        self,
        path: str,
        json: dict[str, object],
        *,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> httpx.Response:
        async def send_request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies=cookies,
            ) as client:
                return await client.patch(path, json=json, headers=headers)

        return asyncio.run(send_request())


@pytest.fixture(autouse=True)
def prepare_database() -> Iterator[None]:
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def override_database() -> Iterator[None]:
    def override_get_db() -> Iterator[Session]:
        with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client(override_database: None) -> _APIClient:
    return _APIClient()


@pytest.fixture
def db_session() -> Iterator[Session]:
    with TestSessionLocal() as session:
        yield session


@pytest.fixture
def seeded_hospital() -> Hospital:
    with TestSessionLocal() as session:
        hospital = Hospital(
            hospital_id=TEST_HOSPITAL_ID,
            name="VoiceCare Demo Hospital",
            address="Demo Campus, Ahmedabad, Gujarat, India",
            phone="+91-00000-00000",
            opening_hours="Monday-Friday, 09:00-17:00 (demo only)",
            timezone="Asia/Kolkata",
        )
        session.add(hospital)
        session.commit()
        session.refresh(hospital)
        return hospital


@pytest.fixture
def create_staff_context(
    db_session: Session,
    seeded_hospital: Hospital,
) -> Callable[[str], tuple[dict[str, str], dict[str, str]]]:
    def create(role: str) -> tuple[dict[str, str], dict[str, str]]:
        user = StaffUser(
            email=f"{role}-{uuid4()}@example.invalid",
            password_hash=hash_password("TestStaffPass123!"),
            display_name=f"Fictional {role.replace('_', ' ').title()}",
        )
        db_session.add(user)
        db_session.flush()
        db_session.add(
            HospitalMembership(
                hospital_id=seeded_hospital.hospital_id,
                user_id=user.user_id,
                role=role,
            )
        )
        session_token = f"test-session-{uuid4()}"
        csrf_token = f"test-csrf-{uuid4()}"
        db_session.add(
            StaffSession(
                user_id=user.user_id,
                token_hash=hashlib.sha256(session_token.encode("utf-8")).hexdigest(),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db_session.commit()
        return (
            {
                SESSION_COOKIE_NAME: session_token,
                CSRF_COOKIE_NAME: csrf_token,
            },
            {
                "X-Hospital-ID": str(seeded_hospital.hospital_id),
                "X-CSRF-Token": csrf_token,
            },
        )

    return create
