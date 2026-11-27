from datetime import datetime, time, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    Location,
    NavigationEdge,
)
from app.models.base import Base

DEMO_HOSPITAL = {
    "name": "VoiceCare Demo Hospital",
    "address": "Demo Campus, Ahmedabad, Gujarat, India",
    "phone": "+91-00000-00000",
    "opening_hours": "Monday-Friday, 09:00-17:00 (demo only)",
    "timezone": "Asia/Kolkata",
}

DEMO_DEPARTMENTS = (
    {
        "department_id": "22222222-2222-4222-8222-222222222221",
        "name": "Cardiology",
        "description": "Fictional heart-care department for the VoiceCare demonstration.",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222222",
        "name": "General Medicine",
        "description": "Fictional general-medicine department for the VoiceCare demonstration.",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222223",
        "name": "Laboratory",
        "description": "Fictional laboratory service for the VoiceCare demonstration.",
    },
)

DEMO_DOCTORS = (
    {
        "doctor_id": "33333333-3333-4333-8333-333333333331",
        "department_id": "22222222-2222-4222-8222-222222222221",
        "display_name": "Dr. Mira Example",
        "specialty": "Cardiology",
        "profile_summary": "Fictional cardiology profile; no appointment availability is implied.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333332",
        "department_id": "22222222-2222-4222-8222-222222222222",
        "display_name": "Dr. Kiran Sample",
        "specialty": "General Medicine",
        "profile_summary": "Fictional general-medicine profile; no appointment availability is implied.",
    },
)

DEMO_LOCATIONS = (
    {
        "location_id": "44444444-4444-4444-8444-444444444441",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Main Entrance",
        "kind": "entrance",
        "x": 0,
        "y": 0,
    },
    {
        "location_id": "44444444-4444-4444-8444-444444444442",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Atrium",
        "kind": "junction",
        "x": 5,
        "y": 0,
    },
    {
        "location_id": "44444444-4444-4444-8444-444444444443",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Reception",
        "kind": "service",
        "x": 5,
        "y": 5,
    },
    {
        "location_id": "44444444-4444-4444-8444-444444444444",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Cardiology",
        "kind": "department",
        "x": 15,
        "y": 0,
    },
    {
        "location_id": "44444444-4444-4444-8444-444444444445",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Laboratory",
        "kind": "department",
        "x": 15,
        "y": 5,
    },
    {
        "location_id": "44444444-4444-4444-8444-444444444446",
        "floor_name": "Ground floor (demo map)",
        "name": "Demo Pharmacy",
        "kind": "service",
        "x": 0,
        "y": 10,
    },
)

DEMO_EDGES = (
    (
        "55555555-5555-4555-8555-555555555551",
        "44444444-4444-4444-8444-444444444441",
        "44444444-4444-4444-8444-444444444442",
        5,
        True,
    ),
    (
        "55555555-5555-4555-8555-555555555552",
        "44444444-4444-4444-8444-444444444442",
        "44444444-4444-4444-8444-444444444443",
        5,
        True,
    ),
    (
        "55555555-5555-4555-8555-555555555553",
        "44444444-4444-4444-8444-444444444442",
        "44444444-4444-4444-8444-444444444444",
        10,
        True,
    ),
    (
        "55555555-5555-4555-8555-555555555554",
        "44444444-4444-4444-8444-444444444443",
        "44444444-4444-4444-8444-444444444445",
        10,
        True,
    ),
    (
        "55555555-5555-4555-8555-555555555555",
        "44444444-4444-4444-8444-444444444443",
        "44444444-4444-4444-8444-444444444446",
        8,
        True,
    ),
    (
        "55555555-5555-4555-8555-555555555556",
        "44444444-4444-4444-8444-444444444442",
        "44444444-4444-4444-8444-444444444446",
        6,
        False,
    ),
)


def _update_or_add(
    session: Session,
    model: type[Base],
    record_id: UUID,
    values: dict[str, object],
) -> None:
    record = session.get(model, record_id)
    if record is None:
        session.add(model(**values))
        return

    for field, value in values.items():
        setattr(record, field, value)


def seed_demo_data(session: Session) -> None:
    hospital_id = get_settings().hospital_id
    hospital = session.get(Hospital, hospital_id)

    if hospital is None:
        hospital = Hospital(hospital_id=hospital_id, **DEMO_HOSPITAL)
        session.add(hospital)
    else:
        for field, value in DEMO_HOSPITAL.items():
            setattr(hospital, field, value)
        hospital.is_active = True

    session.flush()

    for record in DEMO_DEPARTMENTS:
        values = {
            **record,
            "department_id": UUID(record["department_id"]),
            "hospital_id": hospital_id,
            "is_active": True,
        }
        _update_or_add(session, Department, UUID(record["department_id"]), values)

    session.flush()

    for record in DEMO_DOCTORS:
        values = {
            **record,
            "doctor_id": UUID(record["doctor_id"]),
            "department_id": UUID(record["department_id"]),
            "hospital_id": hospital_id,
            "is_active": True,
        }
        _update_or_add(session, Doctor, UUID(record["doctor_id"]), values)

    session.flush()
    _seed_demo_appointment_slots(session, hospital_id, hospital.timezone)

    for record in DEMO_LOCATIONS:
        values = {
            **record,
            "location_id": UUID(record["location_id"]),
            "hospital_id": hospital_id,
            "is_active": True,
        }
        _update_or_add(session, Location, UUID(record["location_id"]), values)

    session.flush()

    for edge_id, from_id, to_id, distance, is_accessible in DEMO_EDGES:
        values = {
            "navigation_edge_id": UUID(edge_id),
            "hospital_id": hospital_id,
            "from_location_id": UUID(from_id),
            "to_location_id": UUID(to_id),
            "distance_meters": distance,
            "is_accessible": is_accessible,
            "is_bidirectional": True,
        }
        _update_or_add(session, NavigationEdge, UUID(edge_id), values)

    session.commit()


def _seed_demo_appointment_slots(
    session: Session,
    hospital_id: UUID,
    timezone_name: str,
) -> None:
    hospital_timezone = ZoneInfo(timezone_name)
    today = datetime.now(timezone.utc).astimezone(hospital_timezone).date()
    demo_doctor_ids = tuple(UUID(record["doctor_id"]) for record in DEMO_DOCTORS)

    for day_offset in range(1, 15):
        slot_date = today + timedelta(days=day_offset)
        if slot_date.weekday() >= 5:
            continue

        for doctor_id in demo_doctor_ids:
            for hour, minute in ((9, 0), (9, 30), (10, 0), (10, 30)):
                local_start = datetime.combine(
                    slot_date,
                    time(hour, minute),
                    tzinfo=hospital_timezone,
                )
                starts_at = local_start.astimezone(timezone.utc)
                existing_slot = session.scalar(
                    select(AppointmentSlot.slot_id).where(
                        AppointmentSlot.hospital_id == hospital_id,
                        AppointmentSlot.doctor_id == doctor_id,
                        AppointmentSlot.starts_at == starts_at,
                    )
                )
                if existing_slot is not None:
                    continue
                session.add(
                    AppointmentSlot(
                        slot_id=uuid4(),
                        hospital_id=hospital_id,
                        doctor_id=doctor_id,
                        starts_at=starts_at,
                        ends_at=starts_at + timedelta(minutes=30),
                        status="available",
                        is_demo_schedule=True,
                    )
                )


def main() -> None:
    with SessionLocal() as session:
        seed_demo_data(session)
    print("Fictional hospital, directory, and map seed data are ready.")


if __name__ == "__main__":
    main()
