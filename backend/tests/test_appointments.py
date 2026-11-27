from datetime import date, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Appointment, AppointmentSlot, AuditEvent, Hospital, Patient
from app.seed import seed_demo_data


def _register_patient(client, cookies, headers) -> str:
    response = client.post(
        "/api/v1/staff/patients",
        json={
            "full_name": "Mira Fictional Patient",
            "date_of_birth": "1987-06-22",
            "gender": "female",
            "mobile_number": "+919876543212",
        },
        headers=headers,
        cookies=cookies,
    )
    assert response.status_code == 201
    return response.json()["patient_id"]


def _first_seeded_slot(db_session: Session) -> tuple[AppointmentSlot, date]:
    slot = db_session.scalar(
        select(AppointmentSlot)
        .where(AppointmentSlot.status == "available")
        .order_by(AppointmentSlot.starts_at)
    )
    assert slot is not None
    starts_at = slot.starts_at
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    return slot, starts_at.astimezone(ZoneInfo("Asia/Kolkata")).date()


def _slot_options(client, cookies, headers, slot_date: date):
    return client.get(
        f"/api/v1/staff/appointment-slots?date={slot_date.isoformat()}",
        headers=headers,
        cookies=cookies,
    )


def test_seeded_slots_are_hospital_scoped_and_explicitly_demo(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")
    slot, slot_date = _first_seeded_slot(db_session)
    response = _slot_options(client, cookies, headers, slot_date)
    unavailable_date = _slot_options(
        client,
        cookies,
        headers,
        date.today() - timedelta(days=365),
    )
    invalid_date = client.get(
        "/api/v1/staff/appointment-slots?date=not-a-date",
        headers=headers,
        cookies=cookies,
    )

    assert response.status_code == 200
    assert any(item["slot_id"] == str(slot.slot_id) for item in response.json())
    assert all(item["is_demo_schedule"] for item in response.json())
    assert unavailable_date.status_code == 200
    assert unavailable_date.json() == []
    assert invalid_date.status_code == 422


def test_booking_is_atomic_prevents_double_booking_and_cancellation_releases_slot(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")
    patient_id = _register_patient(client, cookies, headers)
    slot, slot_date = _first_seeded_slot(db_session)
    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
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
    other_patient = Patient(
        hospital_id=other_hospital_id,
        full_name="Other Fictional Patient",
        full_name_key="other fictional patient",
        date_of_birth=date(1988, 2, 1),
        gender="prefer_not_to_say",
        mobile_number="+919876543213",
        status="active",
    )
    db_session.add(other_patient)
    db_session.commit()
    options = _slot_options(client, cookies, headers, slot_date)
    selected_slot = next(
        item for item in options.json() if item["slot_id"] == str(slot.slot_id)
    )
    booking_body = {
        "patient_id": patient_id,
        "department_id": selected_slot["department_id"],
        "doctor_id": selected_slot["doctor_id"],
        "slot_id": selected_slot["slot_id"],
    }
    cross_hospital_patient = client.post(
        "/api/v1/staff/appointments",
        json={**booking_body, "patient_id": str(other_patient.patient_id)},
        headers=headers,
        cookies=cookies,
    )

    booked = client.post(
        "/api/v1/staff/appointments",
        json=booking_body,
        headers=headers,
        cookies=cookies,
    )
    duplicate = client.post(
        "/api/v1/staff/appointments",
        json=booking_body,
        headers=headers,
        cookies=cookies,
    )

    assert booked.status_code == 201
    assert cross_hospital_patient.status_code == 404
    assert booked.json()["status"] == "scheduled"
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "SLOT_UNAVAILABLE"
    db_session.refresh(slot)
    assert slot.status == "booked"

    appointment = db_session.get(
        Appointment,
        UUID(booked.json()["appointment_id"]),
    )
    assert appointment is not None
    conflicting_appointment = Appointment(
        hospital_id=appointment.hospital_id,
        patient_id=appointment.patient_id,
        doctor_id=appointment.doctor_id,
        slot_id=appointment.slot_id,
        starts_at=appointment.starts_at,
        ends_at=appointment.ends_at,
        status="scheduled",
        created_by_user_id=appointment.created_by_user_id,
    )
    db_session.add(conflicting_appointment)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    cancelled = client.post(
        f"/api/v1/staff/appointments/{appointment.appointment_id}/cancel",
        headers=headers,
        cookies=cookies,
    )
    db_session.refresh(slot)
    profile = client.get(
        f"/api/v1/staff/patients/{patient_id}",
        headers=headers,
        cookies=cookies,
    )
    rebooked = client.post(
        "/api/v1/staff/appointments",
        json=booking_body,
        headers=headers,
        cookies=cookies,
    )

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert slot.status == "available"
    assert rebooked.status_code == 201
    assert len(profile.json()["appointments"]) == 1
    actions = db_session.scalars(select(AuditEvent.action)).all()
    assert "appointment.booked" in actions
    assert "appointment.booking.denied" in actions
    assert "appointment.cancelled" in actions


def test_appointment_roles_status_transitions_and_hospital_access(
    client,
    db_session: Session,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context("receptionist")
    patient_id = _register_patient(client, cookies, headers)
    slot, slot_date = _first_seeded_slot(db_session)
    selected_slot = next(
        item
        for item in _slot_options(client, cookies, headers, slot_date).json()
        if item["slot_id"] == str(slot.slot_id)
    )
    booking = client.post(
        "/api/v1/staff/appointments",
        json={
            "patient_id": patient_id,
            "department_id": selected_slot["department_id"],
            "doctor_id": selected_slot["doctor_id"],
            "slot_id": selected_slot["slot_id"],
        },
        headers=headers,
        cookies=cookies,
    )
    appointment_id = booking.json()["appointment_id"]
    wrong_department = client.post(
        "/api/v1/staff/appointments",
        json={
            "patient_id": patient_id,
            "department_id": "22222222-2222-4222-8222-222222222223",
            "doctor_id": selected_slot["doctor_id"],
            "slot_id": str(_first_seeded_slot(db_session)[0].slot_id),
        },
        headers=headers,
        cookies=cookies,
    )
    lab_cookies, lab_headers = create_staff_context("laboratory_staff")
    forbidden = client.get(
        "/api/v1/staff/appointments",
        headers=lab_headers,
        cookies=lab_cookies,
    )
    cross_hospital = client.get(
        f"/api/v1/staff/appointments/{appointment_id}",
        headers={**headers, "X-Hospital-ID": "77777777-7777-4777-8777-777777777777"},
        cookies=cookies,
    )
    premature_completion = client.patch(
        f"/api/v1/staff/appointments/{appointment_id}/status",
        json={"status": "completed"},
        headers=headers,
        cookies=cookies,
    )
    confirmed = client.patch(
        f"/api/v1/staff/appointments/{appointment_id}/status",
        json={"status": "confirmed"},
        headers=headers,
        cookies=cookies,
    )
    completed = client.patch(
        f"/api/v1/staff/appointments/{appointment_id}/status",
        json={"status": "completed"},
        headers=headers,
        cookies=cookies,
    )
    cancelled = client.post(
        f"/api/v1/staff/appointments/{appointment_id}/cancel",
        headers=headers,
        cookies=cookies,
    )

    assert booking.status_code == 201
    assert cross_hospital.status_code == 403
    assert wrong_department.status_code == 404
    assert forbidden.status_code == 403
    assert premature_completion.status_code == 409
    assert confirmed.status_code == 200
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert cancelled.status_code == 409
