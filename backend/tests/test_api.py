from typing import Protocol
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DEFAULT_HOSPITAL_ID
from app.models import Department, Hospital, Location
from app.seed import DEMO_LOCATIONS, seed_demo_data


class APIClient(Protocol):
    def get(self, path: str) -> httpx.Response: ...

    def post(self, path: str, json: dict[str, object]) -> httpx.Response: ...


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
    seed_demo_data(db_session)
    seed_demo_data(db_session)
    hospitals = db_session.scalars(select(Hospital)).all()

    assert len(hospitals) == 1
    assert hospitals[0].hospital_id == UUID(str(DEFAULT_HOSPITAL_ID))
    assert len(db_session.scalars(select(Department)).all()) == 9


def test_directory_endpoints_return_only_configured_fictional_data(
    client: APIClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    departments = client.get("/api/v1/departments")
    doctors = client.get("/api/v1/doctors?specialty=cardio")
    locations = client.get("/api/v1/navigation/locations")

    assert departments.status_code == 200
    assert {item["name"] for item in departments.json()} == {
        "Cardiology",
        "Dermatology",
        "ENT",
        "Gastroenterology",
        "General Medicine",
        "Laboratory",
        "Neurology",
        "Orthopedics",
        "Pediatrics",
    }
    assert doctors.status_code == 200
    assert len(doctors.json()) >= 1
    assert "Dr. Mira Example" in [doc["display_name"] for doc in doctors.json()]
    assert "availability" not in doctors.json()[0]
    assert locations.status_code == 200
    assert len(locations.json()) == len(DEMO_LOCATIONS)


def test_directory_rejects_blank_specialty(client: APIClient) -> None:
    response = client.get("/api/v1/doctors?specialty=%20%20")

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_SPECIALTY"


def test_directory_and_routes_are_scoped_to_the_configured_hospital(
    client: APIClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    other_department_id = UUID("88888888-8888-4888-8888-888888888888")
    other_location_id = UUID("99999999-9999-4999-8999-999999999999")
    db_session.add(
        Hospital(
            hospital_id=other_hospital_id,
            name="Other Fictional Hospital",
            address="Other Demo Campus",
            phone="+91-00000-00001",
            opening_hours="Demo only",
            timezone="Asia/Kolkata",
        )
    )
    db_session.flush()
    db_session.add(
        Department(
            department_id=other_department_id,
            hospital_id=other_hospital_id,
            name="Other Fictional Department",
            description="Not part of the selected hospital.",
        )
    )
    db_session.add(
        Location(
            location_id=other_location_id,
            hospital_id=other_hospital_id,
            floor_name="Other demo floor",
            name="Other Demo Location",
            kind="service",
            x=0,
            y=0,
        )
    )
    db_session.commit()

    departments = client.get("/api/v1/departments")
    route = client.post(
        "/api/v1/navigation/routes",
        json={
            "origin_location_id": str(other_location_id),
            "destination_location_id": DEMO_LOCATIONS[0]["location_id"],
        },
    )

    assert departments.status_code == 200
    assert all(item["name"] != "Other Fictional Department" for item in departments.json())
    assert route.status_code == 404
    assert route.json()["detail"]["code"] == "LOCATION_NOT_FOUND"


def test_navigation_returns_shortest_and_accessible_routes(
    client: APIClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    origin_id = DEMO_LOCATIONS[0]["location_id"]
    pharmacy_id = DEMO_LOCATIONS[-1]["location_id"]
    body = {
        "origin_location_id": origin_id,
        "destination_location_id": pharmacy_id,
    }

    shortest = client.post("/api/v1/navigation/routes", json=body)
    accessible = client.post(
        "/api/v1/navigation/routes",
        json={**body, "accessible_only": True},
    )

    assert shortest.status_code == 200
    assert [step["location_name"] for step in shortest.json()["steps"]] == [
        "Demo Main Entrance",
        "Demo Atrium",
        "Demo Pharmacy",
    ]
    assert shortest.json()["total_distance_meters"] == 11
    assert accessible.status_code == 200
    assert [step["location_name"] for step in accessible.json()["steps"]] == [
        "Demo Main Entrance",
        "Demo Atrium",
        "Demo Reception",
        "Demo Pharmacy",
    ]
    assert accessible.json()["total_distance_meters"] == 18


def test_navigation_rejects_unknown_locations_and_extra_input(
    client: APIClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    unknown_location = "66666666-6666-4666-8666-666666666666"
    missing = client.post(
        "/api/v1/navigation/routes",
        json={
            "origin_location_id": unknown_location,
            "destination_location_id": DEMO_LOCATIONS[0]["location_id"],
        },
    )
    invalid = client.post(
        "/api/v1/navigation/routes",
        json={
            "origin_location_id": DEMO_LOCATIONS[0]["location_id"],
            "destination_location_id": DEMO_LOCATIONS[-1]["location_id"],
            "hospital_id": str(DEFAULT_HOSPITAL_ID),
        },
    )

    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "LOCATION_NOT_FOUND"
    assert invalid.status_code == 422
