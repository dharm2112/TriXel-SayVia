import asyncio
import os
from collections.abc import Iterator
from uuid import UUID

import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["HOSPITAL_ID"] = "11111111-1111-4111-8111-111111111111"
os.environ["APP_ENV"] = "development"
os.environ["AUTH_MODE"] = "development"
os.environ["SESSION_SECRET"] = "voicecare-test-session-secret-not-for-production"
os.environ["SESSION_COOKIE_SECURE"] = "false"

from app.db import get_db
from app.main import app
from app.models import Base, Hospital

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
                return await client.post(path, json=json, headers=headers)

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
