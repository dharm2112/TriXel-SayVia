from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Hospital

DEMO_HOSPITAL = {
    "name": "VoiceCare Demo Hospital",
    "address": "Demo Campus, Ahmedabad, Gujarat, India",
    "phone": "+91-00000-00000",
    "opening_hours": "Monday-Friday, 09:00-17:00 (demo only)",
    "timezone": "Asia/Kolkata",
}


def seed_hospital(session: Session) -> None:
    hospital_id = get_settings().hospital_id
    hospital = session.get(Hospital, hospital_id)

    if hospital is None:
        hospital = Hospital(hospital_id=hospital_id, **DEMO_HOSPITAL)
        session.add(hospital)
    else:
        for field, value in DEMO_HOSPITAL.items():
            setattr(hospital, field, value)
        hospital.is_active = True

    session.commit()


def main() -> None:
    with SessionLocal() as session:
        seed_hospital(session)
    print("Fictional hospital seed data is ready.")


if __name__ == "__main__":
    main()
