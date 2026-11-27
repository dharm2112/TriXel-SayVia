from datetime import date, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Hospital, Patient
from app.seed import seed_demo_data


def _patient_body(**overrides: object) -> dict[str, object]:
    return {
        "full_name": "Aarav Fictional Patient",
        "date_of_birth": "1990-04-12",
        "gender": "male",
        "mobile_number": "+919876543210",
        **overrides,
    }


def test_registration_generates_patient_id_prevents_duplicates_and_audits(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")

    created = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(email="aarav@example.com"),
        headers=headers,
        cookies=cookies,
    )
    assert created.status_code == 201, created.text
    patient_id = created.json()["patient_id"]
    search = client.post(
        "/api/v1/staff/patients/search",
        json={"patient_id": patient_id},
        headers=headers,
        cookies=cookies,
    )
    duplicate = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(
            full_name="  Aarav   Fictional Patient ",
            mobile_number="+91 98765-43210",
        ),
        headers=headers,
        cookies=cookies,
    )
    shared_mobile = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(
            full_name="Another Fictional Patient",
            date_of_birth="1994-09-03",
        ),
        headers=headers,
        cookies=cookies,
    )

    assert created.status_code == 201
    assert UUID(patient_id).version == 4
    assert created.json()["status"] == "active"
    assert created.json()["appointments"] == []
    assert search.status_code == 200
    assert search.json()[0]["masked_mobile_number"] == "••••3210"
    assert "mobile_number" not in search.json()[0]
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "POSSIBLE_DUPLICATE_PATIENT"
    assert shared_mobile.status_code == 201
    assert db_session.scalar(select(func.count()).select_from(Patient)) == 2
    actions = db_session.scalars(select(AuditEvent.action)).all()
    assert "patient.registered" in actions
    assert "patient.registration.duplicate" in actions


def test_patient_validation_update_and_sensitive_audit(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("hospital_admin")
    invalid_birth_date = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(date_of_birth=(date.today() + timedelta(days=1)).isoformat()),
        headers=headers,
        cookies=cookies,
    )
    invalid_mobile = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(mobile_number="not-a-phone"),
        headers=headers,
        cookies=cookies,
    )
    created = client.post(
        "/api/v1/staff/patients",
        json=_patient_body(),
        headers=headers,
        cookies=cookies,
    )
    assert created.status_code == 201, created.text
    patient_id = created.json()["patient_id"]
    updated = client.patch(
        f"/api/v1/staff/patients/{patient_id}",
        json={"address": "Fictional Demo Address", "email": "updated@example.com"},
        headers=headers,
        cookies=cookies,
    )

    assert invalid_birth_date.status_code == 422
    assert invalid_mobile.status_code == 422
    assert updated.status_code == 200
    assert updated.json()["address"] == "Fictional Demo Address"
    assert updated.json()["email"] == "updated@example.com"
    event = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "patient.updated")
    )
    assert event is not None
    assert event.details == {"changed_fields": "address,email"}


def test_patient_search_and_profile_require_permission_and_stay_hospital_scoped(
    client,
    db_session: Session,
    seeded_hospital: Hospital,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    other_hospital = Hospital(
        hospital_id=other_hospital_id,
        name="Other Fictional Hospital",
        address="Other Demo Campus",
        phone="+91-00000-00001",
        opening_hours="Demo only",
        timezone="Asia/Kolkata",
    )
    other_patient = Patient(
        patient_id=uuid4(),
        hospital_id=other_hospital_id,
        full_name="Other Fictional Patient",
        full_name_key="other fictional patient",
        date_of_birth=date(1988, 2, 1),
        gender="prefer_not_to_say",
        mobile_number="+919876543211",
        status="active",
    )
    db_session.add_all([other_hospital, other_patient])
    db_session.commit()
    cookies, headers = create_staff_context("receptionist")

    unauthenticated = client.post(
        "/api/v1/staff/patients/search",
        json={"name": "Other"},
        headers={"X-Hospital-ID": str(seeded_hospital.hospital_id)},
    )
    inaccessible_profile = client.get(
        f"/api/v1/staff/patients/{other_patient.patient_id}",
        headers=headers,
        cookies=cookies,
    )
    inaccessible_search = client.post(
        "/api/v1/staff/patients/search",
        json={"patient_id": str(other_patient.patient_id)},
        headers=headers,
        cookies=cookies,
    )
    empty_search = client.post(
        "/api/v1/staff/patients/search",
        json={},
        headers=headers,
        cookies=cookies,
    )
    lab_cookies, lab_headers = create_staff_context("laboratory_staff")
    forbidden_search = client.post(
        "/api/v1/staff/patients/search",
        json={"name": "Other"},
        headers=lab_headers,
        cookies=lab_cookies,
    )

    assert unauthenticated.status_code == 401
    assert inaccessible_profile.status_code == 404
    assert inaccessible_search.status_code == 200
    assert inaccessible_search.json() == []
    assert empty_search.status_code == 422
    assert forbidden_search.status_code == 403
