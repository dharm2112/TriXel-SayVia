from typing import Protocol
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DEFAULT_HOSPITAL_ID
from app.models import Hospital
from app.seed import seed_hospital


class APIClient(Protocol):
    def get(self, path: str) -> httpx.Response: ...


def test_health_endpoints(client: APIClient) -> None:
    live_response = client.get("/api/v1/health/live")
    ready_response = client.get("/api/v1/health/ready")

    assert live_response.status_code == 200
    assert live_response.json() == {"status": "ok"}
    assert ready_response.status_code == 200
    assert ready_response.json() == {"status": "ready", "database": "connected"}


def test_hospital_info_returns_seeded_hospital(
    client: APIClient,
    seeded_hospital: Hospital,
) -> None:
    response = client.get("/api/v1/hospital-info")

    assert response.status_code == 200
    assert response.json() == {
        "hospital_id": str(seeded_hospital.hospital_id),
        "name": "VoiceCare Demo Hospital",
        "address": "Demo Campus, Ahmedabad, Gujarat, India",
        "phone": "+91-00000-00000",
        "opening_hours": "Monday-Friday, 09:00-17:00 (demo only)",
        "timezone": "Asia/Kolkata",
        "created_at": seeded_hospital.created_at.isoformat(),
        "updated_at": seeded_hospital.updated_at.isoformat(),
    }


def test_hospital_info_returns_not_found_when_missing(client: APIClient) -> None:
    response = client.get("/api/v1/hospital-info")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "HOSPITAL_NOT_CONFIGURED"


def test_seed_is_idempotent_with_session(db_session: Session) -> None:
    seed_hospital(db_session)
    seed_hospital(db_session)
    hospitals = db_session.scalars(select(Hospital)).all()

    assert len(hospitals) == 1
    assert hospitals[0].hospital_id == UUID(str(DEFAULT_HOSPITAL_ID))
