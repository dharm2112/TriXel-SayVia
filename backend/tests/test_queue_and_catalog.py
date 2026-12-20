from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi.testclient import TestClient

from app.auth.permissions import StaffRole
from app.config import DEFAULT_HOSPITAL_ID
from app.main import app
from app.seed import seed_demo_data


def test_doctor_and_slot_crud_and_queue_lifecycle(client, create_staff_context, db_session) -> None:
    seed_demo_data(db_session)
    db_session.commit()
    # Unauthenticated access must fail
    assert client.post("/api/v1/staff/doctors", json={}).status_code == 401
    assert client.get("/api/v1/staff/queue").status_code == 401

    cookies, headers = create_staff_context(role=StaffRole.HOSPITAL_ADMIN)

    # 1. Fetch departments to get a real department_id
    depts = client.get("/api/v1/departments").json()
    assert depts
    dept_id = depts[0]["department_id"]

    # 2. Create and edit a doctor
    doc_res = client.post(
        "/api/v1/staff/doctors",
        headers=headers,
        cookies=cookies,
        json={
            "department_id": dept_id,
            "display_name": "Dr. Phase One Test",
            "specialty": "Cardiology Specialist",
            "profile_summary": "Senior cardiologist for Phase 1 verification.",
        },
    )
    assert doc_res.status_code == 201, doc_res.text
    doctor_id = doc_res.json()["doctor_id"]

    upd_doc = client.patch(
        f"/api/v1/staff/doctors/{doctor_id}",
        headers=headers,
        cookies=cookies,
        json={"specialty": "Interventional Cardiology"},
    )
    assert upd_doc.status_code == 200
    assert upd_doc.json()["specialty"] == "Interventional Cardiology"

    # 3. Create 2 appointment slots for tomorrow
    start1 = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    end1 = start1 + timedelta(minutes=30)
    start2 = end1
    end2 = start2 + timedelta(minutes=30)

    slot1 = client.post(
        "/api/v1/staff/appointment-slots",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": doctor_id, "starts_at": start1.isoformat(), "ends_at": end1.isoformat()},
    )
    assert slot1.status_code == 201, slot1.text
    slot1_id = slot1.json()["slot_id"]

    slot2 = client.post(
        "/api/v1/staff/appointment-slots",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": doctor_id, "starts_at": start2.isoformat(), "ends_at": end2.isoformat()},
    )
    assert slot2.status_code == 201, slot2.text
    slot2_id = slot2.json()["slot_id"]

    # Invalid range must fail 422
    bad_slot = client.post(
        "/api/v1/staff/appointment-slots",
        headers=headers,
        cookies=cookies,
        json={"doctor_id": doctor_id, "starts_at": end1.isoformat(), "ends_at": start1.isoformat()},
    )
    assert bad_slot.status_code == 422

    # 4. Register 2 patients and book both slots -> automatic sequential tokens
    p1 = client.post(
        "/api/v1/staff/patients",
        headers=headers,
        cookies=cookies,
        json={
            "full_name": "Asha Patel",
            "date_of_birth": "1990-05-10",
            "gender": "female",
            "mobile_number": "+919876543210",
        },
    )
    assert p1.status_code == 201, p1.text
    p2 = client.post(
        "/api/v1/staff/patients",
        headers=headers,
        cookies=cookies,
        json={
            "full_name": "Rohan Mehta",
            "date_of_birth": "1988-02-15",
            "gender": "male",
            "mobile_number": "+919876543211",
        },
    )
    assert p2.status_code == 201, p2.text

    b1 = client.post(
        "/api/v1/staff/appointments",
        headers=headers,
        cookies=cookies,
        json={"patient_id": p1.json()["patient_id"], "department_id": dept_id, "doctor_id": doctor_id, "slot_id": slot1_id},
    )
    assert b1.status_code == 201, b1.text
    b2 = client.post(
        "/api/v1/staff/appointments",
        headers=headers,
        cookies=cookies,
        json={"patient_id": p2.json()["patient_id"], "department_id": dept_id, "doctor_id": doctor_id, "slot_id": slot2_id},
    )
    assert b2.status_code == 201, b2.text

    # Booked slot cannot be toggled unavailable
    assert (
        client.patch(
            f"/api/v1/staff/appointment-slots/{slot1_id}",
            headers=headers,
            cookies=cookies,
            json={"status": "unavailable"},
        ).status_code
        == 409
    )

    # 5. Public queue status lookup: newly booked appointments start as 'scheduled' until check-in
    q_date = start1.astimezone(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    st1_sched = client.get(f"/api/v1/queue/status?appointment_id={b1.json()['appointment_id']}")
    assert st1_sched.status_code == 200
    assert st1_sched.json()["status"] == "scheduled"

    # Check in both patients into the active queue
    ci1 = client.post(
        f"/api/v1/staff/queue/check-in/{b1.json()['appointment_id']}",
        headers=headers,
        cookies=cookies,
        json={"allow_override": True, "override_reason": "Walk-in test check-in"},
    )
    assert ci1.status_code == 200, ci1.text
    ci2 = client.post(
        f"/api/v1/staff/queue/check-in/{b2.json()['appointment_id']}",
        headers=headers,
        cookies=cookies,
        json={"allow_override": True, "override_reason": "Walk-in test check-in"},
    )
    assert ci2.status_code == 200, ci2.text

    st1 = client.get(f"/api/v1/queue/status?appointment_id={b1.json()['appointment_id']}")
    st2 = client.get(f"/api/v1/queue/status?appointment_id={b2.json()['appointment_id']}")
    assert st1.status_code == 200 and st2.status_code == 200
    t1 = st1.json()["token_number"]
    t2 = st2.json()["token_number"]
    assert t1 != t2
    assert st1.json()["patients_ahead"] == 0
    assert st2.json()["patients_ahead"] == 1
    assert st2.json()["estimated_wait_minutes"] == 10

    # 6. Staff queue list + call-next + status update
    q_list = client.get(f"/api/v1/staff/queue?date={q_date}", headers=headers, cookies=cookies)
    assert q_list.status_code == 200
    assert len(q_list.json()["entries"]) >= 2

    called = client.post(
        "/api/v1/staff/queue/call-next",
        headers=headers,
        cookies=cookies,
        json={"queue_date": q_date},
    )
    assert called.status_code == 200
    assert called.json()["token_number"] == t1
    assert called.json()["status"] == "called"

    # Now second patient has 0 patients ahead and sees current_serving_token == t1
    st2_after = client.get(f"/api/v1/queue/status?token_number={t2}&queue_date={q_date}")
    assert st2_after.status_code == 200
    assert st2_after.json()["current_serving_token"] == t1
    assert st2_after.json()["patients_ahead"] == 0

    # Complete first patient
    comp = client.patch(
        f"/api/v1/staff/queue/{called.json()['queue_entry_id']}",
        headers=headers,
        cookies=cookies,
        json={"status": "completed"},
    )
    assert comp.status_code == 200
    assert comp.json()["status"] == "completed"


def test_queue_websocket_snapshot(override_database) -> None:
    with TestClient(app) as ws_client:
        with ws_client.websocket_connect(f"/api/v1/ws/queue?hospital_id={UUID(str(DEFAULT_HOSPITAL_ID))}") as ws:
            msg = ws.receive_json()
            assert msg["event"] == "queue.updated"
            assert "waiting_count" in msg
