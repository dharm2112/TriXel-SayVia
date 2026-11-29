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
        "description": "Demo heart and chest care department (chest discomfort, blood pressure, palpitations).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222222",
        "name": "General Medicine",
        "description": "Demo general medicine department (fever, weakness, cold, general illness).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222223",
        "name": "Laboratory",
        "description": "Demo diagnostic laboratory service for the VoiceCare demonstration.",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222224",
        "name": "Dermatology",
        "description": "Demo skin and hair care department (rashes, itching, skin concerns).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222225",
        "name": "Orthopedics",
        "description": "Demo bone and joint care department (joint pain, fractures, back pain).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222226",
        "name": "Neurology",
        "description": "Demo brain and nerve care department (headaches, migraine, dizziness).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222227",
        "name": "Pediatrics",
        "description": "Demo children's health department (child fever, growth, pediatric care).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222228",
        "name": "ENT",
        "description": "Demo ear, nose, and throat department (earache, sinus, sore throat).",
    },
    {
        "department_id": "22222222-2222-4222-8222-222222222229",
        "name": "Gastroenterology",
        "description": "Demo stomach and digestive care department (acidity, stomach pain, digestion).",
    },
)

DEMO_DOCTORS = (
    {
        "doctor_id": "33333333-3333-4333-8333-333333333331",
        "department_id": "22222222-2222-4222-8222-222222222221",
        "display_name": "Dr. Mira Example",
        "specialty": "Cardiology",
        "profile_summary": "Demo cardiology profile for VoiceCare demonstration (chest discomfort, heart care).",
        "room_number": "Room 201",
        "floor_number": "2nd Floor",
        "building_name": "Main Hospital Block",
        "wing": "East Wing",
        "location_description": "Take the central elevator to the 2nd Floor, turn right into Cardiology East Wing.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333332",
        "department_id": "22222222-2222-4222-8222-222222222222",
        "display_name": "Dr. Kiran Sample",
        "specialty": "General Medicine",
        "profile_summary": "Demo general-medicine profile for VoiceCare demonstration (fever, weakness).",
        "room_number": "Room 102",
        "floor_number": "Ground Floor",
        "building_name": "OPD Block A",
        "wing": "North Wing",
        "location_description": "Walk straight past Reception into OPD Block A North Wing, second cabin on the left.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333333",
        "department_id": "22222222-2222-4222-8222-222222222222",
        "display_name": "Dr. Amit Patel",
        "specialty": "General Medicine",
        "profile_summary": "Demo General Physician (fever, weakness, general illness). Morning & afternoon OPD.",
        "room_number": "Room 101",
        "floor_number": "Ground Floor",
        "building_name": "OPD Block A",
        "wing": "North Wing",
        "location_description": "Walk straight past Reception into OPD Block A North Wing, first cabin on the left.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333334",
        "department_id": "22222222-2222-4222-8222-222222222221",
        "display_name": "Dr. Neha Shah",
        "specialty": "Cardiology",
        "profile_summary": "Demo Cardiologist (chest discomfort, blood pressure, heart-related concerns).",
        "room_number": "Room 202",
        "floor_number": "2nd Floor",
        "building_name": "Main Hospital Block",
        "wing": "East Wing",
        "location_description": "Take the central elevator to the 2nd Floor, turn right into Cardiology East Wing, Cabin 202.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333335",
        "department_id": "22222222-2222-4222-8222-222222222224",
        "display_name": "Dr. Riya Mehta",
        "specialty": "Dermatology",
        "profile_summary": "Demo Dermatologist (skin problems, rashes, allergies).",
        "room_number": "Room 108",
        "floor_number": "1st Floor",
        "building_name": "OPD Block A",
        "wing": "West Wing",
        "location_description": "Take stairs or lift to 1st Floor, turn left toward Dermatology West Wing, Room 108.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333336",
        "department_id": "22222222-2222-4222-8222-222222222224",
        "display_name": "Dr. Pooja Nair",
        "specialty": "Dermatology",
        "profile_summary": "Demo Dermatologist (skin infections, eczema, hair concerns).",
        "room_number": "Room 109",
        "floor_number": "1st Floor",
        "building_name": "OPD Block A",
        "wing": "West Wing",
        "location_description": "Take stairs or lift to 1st Floor, turn left toward Dermatology West Wing, Room 109.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333337",
        "department_id": "22222222-2222-4222-8222-222222222225",
        "display_name": "Dr. Karan Desai",
        "specialty": "Orthopedics",
        "profile_summary": "Demo Orthopedic Specialist (joint pain, bone injuries, back pain).",
        "room_number": "Room 104",
        "floor_number": "Ground Floor",
        "building_name": "OPD Block B",
        "wing": "South Wing",
        "location_description": "Turn right from the Main Atrium into OPD Block B South Wing, Room 104.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333338",
        "department_id": "22222222-2222-4222-8222-222222222225",
        "display_name": "Dr. Vikram Joshi",
        "specialty": "Orthopedics",
        "profile_summary": "Demo Orthopedic Specialist (knee pain, sports injuries, fractures).",
        "room_number": "Room 105",
        "floor_number": "Ground Floor",
        "building_name": "OPD Block B",
        "wing": "South Wing",
        "location_description": "Turn right from the Main Atrium into OPD Block B South Wing, Room 105.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333339",
        "department_id": "22222222-2222-4222-8222-222222222226",
        "display_name": "Dr. Rahul Joshi",
        "specialty": "Neurology",
        "profile_summary": "Demo Neurologist (headaches, migraines, neurological concerns).",
        "room_number": "Room 301",
        "floor_number": "3rd Floor",
        "building_name": "Main Hospital Block",
        "wing": "East Wing",
        "location_description": "Take the central elevator to 3rd Floor, Neurosciences East Wing, Room 301.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333340",
        "department_id": "22222222-2222-4222-8222-222222222226",
        "display_name": "Dr. Sneha Trivedi",
        "specialty": "Neurology",
        "profile_summary": "Demo Neurologist (dizziness, nerve pain, sleep disorders).",
        "room_number": "Room 302",
        "floor_number": "3rd Floor",
        "building_name": "Main Hospital Block",
        "wing": "East Wing",
        "location_description": "Take the central elevator to 3rd Floor, Neurosciences East Wing, Room 302.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333341",
        "department_id": "22222222-2222-4222-8222-222222222227",
        "display_name": "Dr. Priya Shah",
        "specialty": "Pediatrics",
        "profile_summary": "Demo Pediatrician (children's health concerns, fever, vaccination).",
        "room_number": "Room 112",
        "floor_number": "1st Floor",
        "building_name": "OPD Block B",
        "wing": "North Wing",
        "location_description": "Take lift to 1st Floor OPD Block B, follow Pediatric signs to Room 112.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333342",
        "department_id": "22222222-2222-4222-8222-222222222227",
        "display_name": "Dr. Anjali Parmar",
        "specialty": "Pediatrics",
        "profile_summary": "Demo Pediatrician (infant care, pediatric respiratory & nutrition care).",
        "room_number": "Room 113",
        "floor_number": "1st Floor",
        "building_name": "OPD Block B",
        "wing": "North Wing",
        "location_description": "Take lift to 1st Floor OPD Block B, follow Pediatric signs to Room 113.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333343",
        "department_id": "22222222-2222-4222-8222-222222222228",
        "display_name": "Dr. Jay Patel",
        "specialty": "ENT",
        "profile_summary": "Demo ENT Specialist (ear, nose, and throat problems, sinusitis).",
        "room_number": "Room 206",
        "floor_number": "2nd Floor",
        "building_name": "OPD Block A",
        "wing": "South Wing",
        "location_description": "Take lift to 2nd Floor OPD Block A South Wing, ENT Clinic Room 206.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333344",
        "department_id": "22222222-2222-4222-8222-222222222228",
        "display_name": "Dr. Meera Modi",
        "specialty": "ENT",
        "profile_summary": "Demo ENT Specialist (hearing, tonsils, throat irritation).",
        "room_number": "Room 207",
        "floor_number": "2nd Floor",
        "building_name": "OPD Block A",
        "wing": "South Wing",
        "location_description": "Take lift to 2nd Floor OPD Block A South Wing, ENT Clinic Room 207.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333345",
        "department_id": "22222222-2222-4222-8222-222222222229",
        "display_name": "Dr. Mehul Shah",
        "specialty": "Gastroenterology",
        "profile_summary": "Demo Gastroenterologist (stomach and digestive problems, acidity).",
        "room_number": "Room 210",
        "floor_number": "2nd Floor",
        "building_name": "Main Hospital Block",
        "wing": "West Wing",
        "location_description": "Take elevator to 2nd Floor West Wing, Digestive Care Room 210.",
    },
    {
        "doctor_id": "33333333-3333-4333-8333-333333333346",
        "department_id": "22222222-2222-4222-8222-222222222229",
        "display_name": "Dr. Harsh Vyas",
        "specialty": "Gastroenterology",
        "profile_summary": "Demo Gastroenterologist (abdominal pain, liver & digestive care).",
        "room_number": "Room 211",
        "floor_number": "2nd Floor",
        "building_name": "Main Hospital Block",
        "wing": "West Wing",
        "location_description": "Take elevator to 2nd Floor West Wing, Digestive Care Room 211.",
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

    morning_hours = ((9, 0), (9, 30), (10, 0), (10, 30), (11, 0), (11, 30))
    afternoon_hours = ((14, 0), (14, 30), (15, 0), (15, 30), (16, 0), (16, 30))

    now_utc = datetime.now(timezone.utc)
    existing_pairs = {
        (
            doc_id,
            dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc),
        )
        for doc_id, dt in session.execute(
            select(AppointmentSlot.doctor_id, AppointmentSlot.starts_at).where(
                AppointmentSlot.hospital_id == hospital_id,
                AppointmentSlot.starts_at >= now_utc,
            )
        ).all()
    }
    new_slots: list[AppointmentSlot] = []

    for day_offset in range(0, 7):
        slot_date = today + timedelta(days=day_offset)

        for idx, doctor_id in enumerate(demo_doctor_ids):
            schedule = morning_hours if idx % 2 == 0 else afternoon_hours
            for hour, minute in schedule:
                local_start = datetime.combine(
                    slot_date,
                    time(hour, minute),
                    tzinfo=hospital_timezone,
                )
                starts_at = local_start.astimezone(timezone.utc)
                if starts_at <= now_utc:
                    continue
                if (doctor_id, starts_at) in existing_pairs:
                    continue
                new_slots.append(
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
    if new_slots:
        session.add_all(new_slots)


def main() -> None:
    with SessionLocal() as session:
        seed_demo_data(session)
    print("Fictional hospital, directory, and map seed data are ready.")


if __name__ == "__main__":
    main()
