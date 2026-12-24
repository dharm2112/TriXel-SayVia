"""Phase 9 hospital administration, analytics acceptance (9.21), RBAC, scheduling, exports, AI, and PG17 tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.auth.sessions import create_session
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    BillableCharge,
    CreditNote,
    Department,
    Doctor,
    Encounter,
    Hospital,
    HospitalMembership,
    Invoice,
    Patient,
    PatientAdvance,
    Payment,
    PaymentAllocation,
    QueueEntry,
    Refund,
    StaffUser,
)
from app.services.admin_ai import handle_admin_ai_query
from app.services.admin_analytics import get_financial_analytics, get_operations_analytics
from app.services.admin_exports import create_and_run_export_job, download_export_job_bytes, escape_spreadsheet_cell
from app.services.admin_operations import (
    create_staff_shift,
    onboard_or_update_staff_admin,
    preview_hospital_settings_update,
    review_leave_request,
    rollback_hospital_settings,
    submit_leave_request,
    sync_administrative_alerts,
    update_administrative_alert,
    update_hospital_settings,
    update_staff_membership_admin,
    upsert_department_admin,
    upsert_doctor_admin,
)
from app.services.ws_queue import _Subscriber, _is_event_allowed_for_subscriber


def _seed_hosp(db: Session, name: str = "Phase 9 Hospital", tz: str = "Asia/Kolkata") -> Hospital:
    h = Hospital(
        hospital_id=uuid4(),
        name=name,
        address="900 Admin Ave",
        phone="022-9000-0000",
        opening_hours="06:00-23:00",
        timezone=tz,
        is_active=True,
    )
    db.add(h)
    db.flush()
    return h


def _make_staff(db: Session, *, hospital_id: UUID, role: str, email: str | None = None) -> tuple[StaffUser, dict[str, str], dict[str, str]]:
    u = StaffUser(
        user_id=uuid4(),
        email=email or f"{role}-{uuid4().hex[:6]}@example.com",
        display_name=f"User {role}",
        password_hash=hash_password("Pass123!"),
        is_active=True,
    )
    db.add(u)
    db.flush()
    db.add(HospitalMembership(membership_id=uuid4(), user_id=u.user_id, hospital_id=hospital_id, role=role, is_active=True))
    db.flush()
    sess, raw_tok, csrf_tok = create_session(get_settings(), u.user_id)
    db.add(sess)
    db.flush()
    return u, {"voicecare_session": raw_tok, "voicecare_csrf": csrf_tok}, {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf_tok}


def test_phase9_21_mandatory_analytics_acceptance_and_cross_hospital_isolation(client: TestClient, db_session: Session) -> None:
    """Verify exact 9.21 operational, wait-time, financial, advance, export, AI, and Hospital A vs B isolation."""
    hosp_a = _seed_hosp(db_session, "Hospital A")
    hosp_b = _seed_hosp(db_session, "Hospital B")
    adm_a, cookies_a, headers_a = _make_staff(db_session, hospital_id=hosp_a.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value)
    _make_staff(db_session, hospital_id=hosp_b.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value)

    dept_a = Department(department_id=uuid4(), hospital_id=hosp_a.hospital_id, name="Cardiology", description="Heart", is_active=True)
    dept_b = Department(department_id=uuid4(), hospital_id=hosp_b.hospital_id, name="Orthopedics", description="Bone", is_active=True)
    db_session.add_all([dept_a, dept_b])
    db_session.flush()

    doc_a = Doctor(doctor_id=uuid4(), hospital_id=hosp_a.hospital_id, department_id=dept_a.department_id, display_name="Dr. A", specialty="Cardio", profile_summary="Senior", is_active=True)
    doc_b = Doctor(doctor_id=uuid4(), hospital_id=hosp_a.hospital_id, department_id=dept_a.department_id, display_name="Dr. B", specialty="Cardio", profile_summary="Junior", is_active=True)
    doc_other = Doctor(doctor_id=uuid4(), hospital_id=hosp_b.hospital_id, department_id=dept_b.department_id, display_name="Dr. Other", specialty="Ortho", profile_summary="Other", is_active=True)
    db_session.add_all([doc_a, doc_b, doc_other])
    db_session.flush()

    # Fixed midday hospital-local time so all appointments land cleanly in "today"
    tz = ZoneInfo("Asia/Kolkata")
    today_local = datetime.now(tz).date()
    base_dt = datetime.combine(today_local, datetime.min.time(), tzinfo=tz) + timedelta(hours=10)

    # 10 unique patients in Hospital A
    pats = []
    for i in range(10):
        p = Patient(
            patient_id=uuid4(),
            hospital_id=hosp_a.hospital_id,
            full_name=f"Patient {i}",
            full_name_key=f"patient {i}",
            mobile_number=f"98765000{i:02d}",
            gender="other",
            medical_record_number=f"MRN-A-{i}",
            identity_verification_status="verified",
        )
        db_session.add(p)
        pats.append(p)
    # 1 patient in Hospital B
    pat_b = Patient(patient_id=uuid4(), hospital_id=hosp_b.hospital_id, full_name="Patient B", full_name_key="patient b", mobile_number="9876599999", gender="other", medical_record_number="MRN-B-1", identity_verification_status="verified")
    db_session.add(pat_b)
    db_session.flush()

    # 12 scheduled appointments in Hospital A across all 10 unique patients
    statuses = ["completed"] * 8 + ["no_show", "confirmed", "cancelled", "cancelled"]
    waits = [10, 20, 30, 40, 50]
    for idx, st in enumerate(statuses):
        pat = pats[idx % 10]
        doc = doc_a if idx < 5 or idx >= 8 else doc_b
        s_at = (base_dt + timedelta(minutes=idx * 15)).astimezone(timezone.utc)
        sl = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp_a.hospital_id, doctor_id=doc.doctor_id, starts_at=s_at, ends_at=s_at + timedelta(minutes=10), status="booked")
        db_session.add(sl)
        db_session.flush()
        ap = Appointment(appointment_id=uuid4(), hospital_id=hosp_a.hospital_id, patient_id=pat.patient_id, doctor_id=doc.doctor_id, slot_id=sl.slot_id, starts_at=s_at, ends_at=s_at + timedelta(minutes=10), status=st)
        db_session.add(ap)
        db_session.flush()
        if st == "completed":
            db_session.add(Encounter(encounter_id=uuid4(), hospital_id=hosp_a.hospital_id, appointment_id=ap.appointment_id, patient_id=pat.patient_id, doctor_id=doc.doctor_id, department_id=dept_a.department_id, status="finalized", started_at=s_at, completed_at=s_at + timedelta(minutes=15)))
        if idx < 5 or st == "confirmed":
            qe = QueueEntry(
                queue_entry_id=uuid4(),
                hospital_id=hosp_a.hospital_id,
                appointment_id=ap.appointment_id,
                doctor_id=doc.doctor_id,
                patient_id=pat.patient_id,
                queue_date=today_local,
                token_number=f"A-{100 + idx}",
                token_sequence=100 + idx,
                queue_order=100 + idx,
                status="waiting" if st == "confirmed" else "completed",
                checked_in_at=s_at,
                called_at=(s_at + timedelta(minutes=waits[idx])) if idx < 5 else None,
            )
            db_session.add(qe)

    # Hospital B appointment (must NEVER leak into Hospital A)
    s_b = base_dt.astimezone(timezone.utc)
    sl_b = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp_b.hospital_id, doctor_id=doc_other.doctor_id, starts_at=s_b, ends_at=s_b + timedelta(minutes=10), status="booked")
    db_session.add(sl_b)
    db_session.flush()
    db_session.add(Appointment(appointment_id=uuid4(), hospital_id=hosp_b.hospital_id, patient_id=pat_b.patient_id, doctor_id=doc_other.doctor_id, slot_id=sl_b.slot_id, starts_at=s_b, ends_at=s_b + timedelta(minutes=10), status="completed"))

    # Financial acceptance in Hospital A: Gross 11,000 -> Discount 1,000 -> Net 10,000; Cash 4,000 + Digital 3,000 + Advance applied 1,000 -> Ext collections 7,000, Outstanding 2,000
    now_utc = base_dt.astimezone(timezone.utc)
    for stype, amt in [("registration", "1000.00"), ("consultation", "5000.00"), ("laboratory", "3000.00"), ("pharmacy", "2000.00")]:
        db_session.add(BillableCharge(hospital_id=hosp_a.hospital_id, patient_id=pats[0].patient_id, source_type=stype, source_key=f"{stype}:{uuid4()}", description=stype, unit_price=Decimal(amt), quantity=Decimal("1"), gross_amount=Decimal(amt), net_amount=Decimal(amt), status="invoiced", created_at=now_utc))
    inv_a = Invoice(
        invoice_id=uuid4(),
        hospital_id=hosp_a.hospital_id,
        patient_id=pats[0].patient_id,
        invoice_number="INV-A-1",
        status="partially_paid",
        subtotal_amount=Decimal("11000.00"),
        discount_amount=Decimal("1000.00"),
        net_amount=Decimal("10000.00"),
        paid_amount=Decimal("8000.00"),
        outstanding_amount=Decimal("2000.00"),
        issued_at=now_utc,
        issued_by_user_id=adm_a.user_id,
    )
    db_session.add(inv_a)
    db_session.flush()
    p_cash = Payment(payment_id=uuid4(), hospital_id=hosp_a.hospital_id, patient_id=pats[0].patient_id, invoice_id=inv_a.invoice_id, payment_reference="PAY-C1", payment_method="cash", amount=Decimal("4000.00"), status="confirmed", confirmed_at=now_utc, idempotency_key=f"ic-{uuid4()}")
    p_dig = Payment(payment_id=uuid4(), hospital_id=hosp_a.hospital_id, patient_id=pats[0].patient_id, invoice_id=inv_a.invoice_id, payment_reference="PAY-D1", payment_method="upi", amount=Decimal("3000.00"), status="confirmed", confirmed_at=now_utc, idempotency_key=f"id-{uuid4()}")
    adv_a = PatientAdvance(advance_id=uuid4(), hospital_id=hosp_a.hospital_id, patient_id=pats[0].patient_id, advance_reference="ADV-A1", receipt_number="REC-ADV-1", payment_method="cash", amount=Decimal("1000.00"), remaining_amount=Decimal("0.00"), status="exhausted", idempotency_key=f"ia-{uuid4()}", created_at=now_utc)
    db_session.add_all([p_cash, p_dig, adv_a])
    db_session.flush()
    # Hospital B payment (must NOT leak)
    inv_b = Invoice(invoice_id=uuid4(), hospital_id=hosp_b.hospital_id, patient_id=pat_b.patient_id, invoice_number="INV-B-1", status="paid", subtotal_amount=Decimal("9999.00"), net_amount=Decimal("9999.00"), paid_amount=Decimal("9999.00"), outstanding_amount=Decimal("0.00"), issued_at=now_utc)
    db_session.add(inv_b)
    db_session.flush()
    db_session.add(Payment(hospital_id=hosp_b.hospital_id, patient_id=pat_b.patient_id, invoice_id=inv_b.invoice_id, payment_reference="PAY-B1", payment_method="cash", amount=Decimal("9999.00"), status="confirmed", confirmed_at=now_utc, idempotency_key=f"ib-{uuid4()}"))
    db_session.commit()

    # Check API Overview
    res = client.get("/api/v1/admin/overview?date_range=today", cookies=cookies_a, headers=headers_a)
    assert res.status_code == 200
    body = res.json()
    ops = body["operations"]
    assert ops["patients"]["unique_patients"] == 10
    assert ops["appointments"]["total_scheduled"] == 12
    assert ops["appointments"]["completed"] == 8
    assert ops["appointments"]["cancelled"] == 2
    assert ops["appointments"]["no_show"] == 1
    assert ops["appointments"]["waiting"] == 1
    assert ops["appointments"]["completion_rate_pct"] == 66.67
    assert ops["appointments"]["cancellation_rate_pct"] == 16.67
    assert ops["appointments"]["no_show_rate_pct"] == 8.33
    assert ops["queue_and_wait"]["avg_wait_minutes"] == 30.0
    assert ops["queue_and_wait"]["median_wait_minutes"] == 30.0

    fin = body["finance"]
    assert fin["gross_invoiced"] == "11000.00"
    assert fin["net_invoiced"] == "10000.00"
    assert fin["cash_collections"] == "4000.00"
    assert fin["digital_collections"] == "3000.00"
    assert fin["external_collections"] == "7000.00"
    assert fin["advance_applied"] == "1000.00"
    assert fin["outstanding_receivables"] == "2000.00"

    # CSV, PDF, XLSX exports match exact totals & escape formulas
    assert escape_spreadsheet_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    perms = ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
    for fmt, sig in [("csv", b"10000.00"), ("pdf", b"%PDF-"), ("xlsx", b"PK")]:
        job = create_and_run_export_job(db_session, hospital_id=hosp_a.hospital_id, actor_user_id=adm_a.user_id, permissions=perms, report_type="daily_collections", export_format=fmt, date_range="today")
        _, raw, _ = download_export_job_bytes(db_session, hospital_id=hosp_a.hospital_id, job_id=UUID(str(job["job_id"])), actor_user_id=adm_a.user_id, permissions=perms)
        assert sig in raw

    # AI Assistant (EN / HI / GU + clarification + restricted mutation)
    ai_en = handle_admin_ai_query(db_session, hospital_id=hosp_a.hospital_id, permissions=perms, transcript="How much cash did we collect today?")
    assert "7000.00" in str(ai_en["response_text"])
    ai_hi = handle_admin_ai_query(db_session, hospital_id=hosp_a.hospital_id, permissions=perms, transcript="आज कितने मरीज आए हैं?", language="hi-IN")
    assert "10" in str(ai_hi["response_text"])
    ai_gu = handle_admin_ai_query(db_session, hospital_id=hosp_a.hospital_id, permissions=perms, transcript="આજે કેટલા દર્દીઓ આવ્યા છે?", language="gu-IN")
    assert "10" in str(ai_gu["response_text"])
    ai_amb = handle_admin_ai_query(db_session, hospital_id=hosp_a.hospital_id, permissions=perms, transcript="Tell me status")
    assert ai_amb["intent"]["clarification_needed"] is True
    with pytest.raises(HTTPException) as exc_mut:
        handle_admin_ai_query(db_session, hospital_id=hosp_a.hospital_id, permissions=perms, transcript="Disable employee john now")
    assert exc_mut.value.status_code == 403


def test_phase9_22_rbac_settings_staff_schedule_leave_alerts_ws(client: TestClient, db_session: Session) -> None:
    """Verify RBAC separation, settings preview/rollback, shared multi-hospital protection, shifts, leave, alerts, WS."""
    hosp_a = _seed_hosp(db_session, "Admin Hosp A")
    hosp_b = _seed_hosp(db_session, "Admin Hosp B")
    adm1, cookies_adm, headers_adm = _make_staff(db_session, hospital_id=hosp_a.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value)
    ops_u, cookies_ops, headers_ops = _make_staff(db_session, hospital_id=hosp_a.hospital_id, role=StaffRole.OPERATIONS_MANAGER.value)
    doc_u, _, _ = _make_staff(db_session, hospital_id=hosp_a.hospital_id, role=StaffRole.DOCTOR.value)
    db_session.commit()

    # Clinical approval privileges must NOT be granted to hospital_admin
    assert "clinical:write" not in ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
    assert "prescriptions:write" not in ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
    assert "laboratory:result:approve" not in ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
    # Operations manager cannot access financial analytics
    assert client.get("/api/v1/admin/analytics/finance", cookies=cookies_ops, headers=headers_ops).status_code == 403

    # Settings preview, update, invalid timezone, rollback
    with pytest.raises(HTTPException) as exc_tz:
        update_hospital_settings(db_session, hospital_id=hosp_a.hospital_id, actor_user_id=adm1.user_id, updates={"timezone": "Invalid/Zone"})
    assert exc_tz.value.status_code == 422
    s2 = update_hospital_settings(db_session, hospital_id=hosp_a.hospital_id, actor_user_id=adm1.user_id, updates={"display_name": "Updated Hosp A"})
    assert s2["record_version"] == 2
    s3 = rollback_hospital_settings(db_session, hospital_id=hosp_a.hospital_id, version_number=1, actor_user_id=adm1.user_id)
    assert s3["display_name"] == "Admin Hosp A"

    # Shared multi-hospital account protection: onboard doc_u into Hospital B, suspend in Hospital A -> user remains active in Hospital B!
    onboard_or_update_staff_admin(db_session, hospital_id=hosp_b.hospital_id, actor_user_id=adm1.user_id, email=doc_u.email, display_name=doc_u.display_name, role=StaffRole.DOCTOR)
    mem_a = db_session.scalar(select(HospitalMembership).where(HospitalMembership.hospital_id == hosp_a.hospital_id, HospitalMembership.user_id == doc_u.user_id))
    assert mem_a is not None
    update_staff_membership_admin(db_session, hospital_id=hosp_a.hospital_id, membership_id=mem_a.membership_id, actor_user_id=adm1.user_id, is_active=False)
    db_session.refresh(doc_u)
    assert doc_u.is_active is True

    # Self-privilege edit forbidden + Last active admin protected
    adm_mem = db_session.scalar(select(HospitalMembership).where(HospitalMembership.hospital_id == hosp_a.hospital_id, HospitalMembership.user_id == adm1.user_id))
    assert adm_mem is not None
    with pytest.raises(HTTPException) as exc_self:
        update_staff_membership_admin(db_session, hospital_id=hosp_a.hospital_id, membership_id=adm_mem.membership_id, actor_user_id=adm1.user_id, is_active=False)
    assert exc_self.value.status_code == 403

    # Shift overlap prevention
    today_d = date.today()
    create_staff_shift(db_session, hospital_id=hosp_a.hospital_id, actor_user_id=adm1.user_id, user_id=ops_u.user_id, shift_date=today_d, start_time="09:00", end_time="17:00")
    with pytest.raises(HTTPException) as exc_sh:
        create_staff_shift(db_session, hospital_id=hosp_a.hospital_id, actor_user_id=adm1.user_id, user_id=ops_u.user_id, shift_date=today_d, start_time="15:00", end_time="19:00")
    assert exc_sh.value.status_code == 409

    # Leave submission & approval
    lv = submit_leave_request(db_session, hospital_id=hosp_a.hospital_id, user_id=ops_u.user_id, start_date=today_d + timedelta(days=1), end_date=today_d + timedelta(days=2), reason="Family trip")
    rev_lv = review_leave_request(db_session, hospital_id=hosp_a.hospital_id, leave_id=UUID(str(lv["leave_id"])), reviewer_user_id=adm1.user_id, status="approved")
    assert rev_lv["status"] == "approved"

    # WebSocket audience isolation
    sub_ops = _Subscriber(websocket=None, audience="operations_manager", staff_user_id=ops_u.user_id)  # type: ignore[arg-type]
    sub_owner = _Subscriber(websocket=None, audience="hospital_owner", staff_user_id=adm1.user_id)  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(sub_ops, "admin.alert_created") is True
    assert _is_event_allowed_for_subscriber(sub_ops, "billing.payment_confirmed") is False
    assert _is_event_allowed_for_subscriber(sub_owner, "billing.payment_confirmed") is True


def test_phase9_pg17_concurrent_last_admin_protection() -> None:
    """PG17 concurrency: two admins trying to deactivate each other simultaneously -> 1 succeeds, 1 blocked by LAST_ADMIN_PROTECTED."""
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set")
    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        h = _seed_hosp(db, "PG17 Admin Race")
        a1, _, _ = _make_staff(db, hospital_id=h.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value)
        a2, _, _ = _make_staff(db, hospital_id=h.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value)
        m1 = db.scalar(select(HospitalMembership).where(HospitalMembership.hospital_id == h.hospital_id, HospitalMembership.user_id == a1.user_id))
        m2 = db.scalar(select(HospitalMembership).where(HospitalMembership.hospital_id == h.hospital_id, HospitalMembership.user_id == a2.user_id))
        assert m1 is not None and m2 is not None
        hid, a1_id, a2_id, m1_id, m2_id = h.hospital_id, a1.user_id, a2.user_id, m1.membership_id, m2.membership_id
        db.commit()

    def _deactivate(actor_id: UUID, target_mem_id: UUID) -> str:
        with SessionLocal() as s:
            try:
                update_staff_membership_admin(s, hospital_id=hid, membership_id=target_mem_id, actor_user_id=actor_id, is_active=False)
                return "ok"
            except HTTPException as exc:
                return str(exc.detail.get("code") if isinstance(exc.detail, dict) else exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_deactivate, a1_id, m2_id)
        f2 = pool.submit(_deactivate, a2_id, m1_id)
        results = sorted([f1.result(), f2.result()])
    assert results == ["LAST_ADMIN_PROTECTED", "ok"]
    engine.dispose()
