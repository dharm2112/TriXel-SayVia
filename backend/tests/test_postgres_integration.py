import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.exc import ArgumentError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.auth.sessions import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME
from app.db import get_db
from app.main import app
from app.models import AuditEvent
from app.seed import seed_demo_data


def _is_safe_postgres_test_database(database_url: str) -> bool:
    try:
        parsed_url = make_url(database_url)
    except ArgumentError:
        return False

    return (
        parsed_url.get_backend_name() == "postgresql"
        and parsed_url.database == "voicecare_test"
        and parsed_url.host in {"localhost", "127.0.0.1", "::1"}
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
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_MODE", "development")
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
    login_response = client.post("/api/v1/auth/dev-login")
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
    assert len(departments_response.json()) == 3
    assert login_response.status_code == 200
    assert dashboard_response.status_code == 200
    assert dashboard_response.json()["role"] == "hospital_admin"

    with session_factory() as session:
        actions = session.scalars(select(AuditEvent.action)).all()
    assert "login.succeeded" in actions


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
