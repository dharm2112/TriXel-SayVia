"""Phase 8.0 mandatory hardening tests: timezone/midnight boundaries, digital refund separation, background refund recovery, and PG17 financial races."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.permissions import StaffRole
from app.config import Settings, get_settings
from app.models import (
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    HospitalMembership,
    Patient,
    Payment,
    ReconciliationException,
    Refund,
    StaffUser,
)
from app.services.billing_engine import (
    apply_advance_to_invoice,
    close_cashier_shift,
    collect_patient_advance,
    collect_payment,
    confirm_refund,
    create_and_issue_invoice,
    create_digital_payment_order,
    open_cashier_shift,
    process_gateway_webhook,
    reconcile_pending_payments,
    request_refund,
    review_refund,
    verify_checkout_payment,
)
from app.services.billing_pricing import record_service_charge
from app.services.booking import book_appointment_atomic
from app.services.payment_providers import FakeLocalPaymentProvider, GatewayRefundResult
from app.services.queue import check_in_queue_entry


def _seed_hosp(db: Session, *, tz: str = "Asia/Kolkata") -> Hospital:
    hosp = Hospital(
        hospital_id=uuid4(),
        name="Phase 8.0 Hardening Hospital",
        address="100 Hardening Way",
        phone="022-4000-0000",
        opening_hours="08:00-20:00",
        timezone=tz,
        is_active=True,
    )
    db.add(hosp)
    db.flush()
    return hosp


def _make_staff(db: Session, *, hospital_id, role: str, email: str) -> StaffUser:
    u = StaffUser(user_id=uuid4(), email=email, display_name=role, password_hash="x", is_active=True)
    db.add(u)
    db.flush()
    db.add(HospitalMembership(membership_id=uuid4(), user_id=u.user_id, hospital_id=hospital_id, role=role, is_active=True))
    db.flush()
    return u


def _make_patient(db: Session, hospital_id) -> Patient:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name="Boundary Patient",
        full_name_key="boundary patient",
        mobile_number="9876548888",
        reported_age_years=31,
        date_of_birth=date(1995, 5, 15),
        gender="other",
        identity_verification_status="verified",
    )
    db.add(p)
    db.flush()
    return p


@pytest.mark.parametrize(
    "local_hour,local_minute,year,month,day",
    [
        (0, 1, 2027, 6, 15),
        (0, 15, 2027, 6, 15),
        (6, 0, 2027, 6, 15),
        (12, 0, 2027, 6, 15),
        (22, 30, 2027, 6, 15),
        (23, 15, 2027, 6, 15),
        (23, 45, 2027, 11, 30),  # Month boundary (Nov 30 -> Dec 1)
        (23, 59, 2027, 12, 31),  # Year boundary (Dec 31 -> Jan 1)
    ],
)
def test_phase8_0a_timezone_and_midnight_boundary_checkin(
    db_session: Session,
    local_hour: int,
    local_minute: int,
    year: int,
    month: int,
    day: int,
) -> None:
    tz = ZoneInfo("Asia/Kolkata")
    hosp = _seed_hosp(db_session, tz="Asia/Kolkata")
    dept = Department(department_id=uuid4(), hospital_id=hosp.hospital_id, name="Medicine", description="Gen Med", is_active=True)
    db_session.add(dept)
    doc = Doctor(doctor_id=uuid4(), hospital_id=hosp.hospital_id, department_id=dept.department_id, display_name="Dr. TZ", specialty="General", profile_summary="MD", is_active=True)
    db_session.add(doc)
    pat = _make_patient(db_session, hosp.hospital_id)

    now_local = datetime(year, month, day, local_hour, local_minute, tzinfo=tz)
    now_utc = now_local.astimezone(timezone.utc)

    # Same-day slot (within 120-min window, e.g. 30 min ahead unless near 23:45/23:59 where we place it 10 min ago within grace)
    if local_hour == 23 and local_minute >= 30:
        same_day_start = (now_local - timedelta(minutes=10)).astimezone(timezone.utc)
    else:
        same_day_start = (now_local + timedelta(minutes=30)).astimezone(timezone.utc)
    next_day_start = (datetime(year, month, day, 23, 55, tzinfo=tz) + timedelta(minutes=20)).astimezone(timezone.utc)

    s_same = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp.hospital_id, doctor_id=doc.doctor_id, starts_at=same_day_start, ends_at=same_day_start + timedelta(minutes=20), status="available")
    s_next = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp.hospital_id, doctor_id=doc.doctor_id, starts_at=next_day_start, ends_at=next_day_start + timedelta(minutes=20), status="available")
    db_session.add_all([s_same, s_next])
    db_session.commit()

    b_same = asyncio.run(book_appointment_atomic(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, department_id=dept.department_id, doctor_id=doc.doctor_id, slot_id=s_same.slot_id, scope="staff"))
    b_next = asyncio.run(book_appointment_atomic(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, department_id=dept.department_id, doctor_id=doc.doctor_id, slot_id=s_next.slot_id, scope="staff"))

    # Same-day check-in succeeds at all boundary hours
    entry = check_in_queue_entry(db_session, hospital_id=hosp.hospital_id, appointment_id=b_same.appointment.appointment_id, now=now_utc)
    assert entry.status == "waiting"

    # Next-day appointment check-in is blocked with CHECKIN_FUTURE_DATE
    with pytest.raises(HTTPException) as exc:
        check_in_queue_entry(db_session, hospital_id=hosp.hospital_id, appointment_id=b_next.appointment.appointment_id, now=now_utc)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "CHECKIN_FUTURE_DATE"


def test_phase8_0b_and_0c_digital_refund_separation_and_recovery(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    hosp = _seed_hosp(db_session)
    cash_u = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"c80-{uuid4()}@example.com")
    bm_u = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm80-{uuid4()}@example.com")
    pat = _make_patient(db_session, hosp.hospital_id)
    settings = get_settings()

    chg = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"c80-{uuid4()}", description="Consult", unit_price=Decimal("500.00"))
    inv = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[chg.charge_id], actor_user_id=bm_u.user_id, idempotency_key=f"i80-{uuid4()}")

    ord_res = create_digital_payment_order(db_session, settings=settings, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, payment_method="upi", amount="500.00", actor_user_id=cash_u.user_id, idempotency_key=f"o80-{uuid4()}")
    fl = FakeLocalPaymentProvider(settings)
    prov_pay_id = f"fl_pay_{uuid4().hex[:10]}"
    sig = fl.sign_checkout(provider_order_id=str(ord_res["provider_order_id"]), provider_payment_id=prov_pay_id)
    pay = verify_checkout_payment(db_session, settings=settings, hospital_id=hosp.hospital_id, payment_id=UUID(str(ord_res["payment_id"])), provider_order_id=str(ord_res["provider_order_id"]), provider_payment_id=prov_pay_id, signature=sig)
    assert pay.status == "confirmed"

    # Request & approve digital refund -> moves to pending_provider
    ref = request_refund(db_session, hospital_id=hosp.hospital_id, payment_id=pay.payment_id, amount="200.00", reason="Digital refund test", actor_user_id=cash_u.user_id, idempotency_key=f"r80-{uuid4()}")
    ref = review_refund(db_session, hospital_id=hosp.hospital_id, refund_id=ref.refund_id, actor_user_id=bm_u.user_id, approve=True, settings=settings)
    assert ref.status == "pending_provider"

    # 8.0B: Manual staff confirm_refund MUST be rejected on pending_provider digital refund
    with pytest.raises(HTTPException) as exc:
        confirm_refund(db_session, hospital_id=hosp.hospital_id, refund_id=ref.refund_id, actor_user_id=cash_u.user_id)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "DIGITAL_REFUND_REQUIRES_PROVIDER_CONFIRMATION"

    # 8.0C: Simulate transient timeout during background recovery -> records ReconciliationException when stale
    ref.processed_at = datetime.now(timezone.utc) - timedelta(hours=3)
    db_session.commit()

    def _timeout_fetch(self, *, provider_refund_id: str) -> GatewayRefundResult:
        raise httpx.ReadTimeout("Gateway timeout")

    monkeypatch.setattr(FakeLocalPaymentProvider, "fetch_refund", _timeout_fetch)
    rec_err = reconcile_pending_payments(db_session, settings=settings, hospital_id=hosp.hospital_id)
    assert rec_err["refund_errors"] == 1
    assert db_session.scalar(select(ReconciliationException).where(ReconciliationException.reference_id == ref.refund_id)) is not None

    # Now provider returns confirmed -> background recovery confirms idempotently, and duplicate webhook is ignored!
    def _ok_fetch(self, *, provider_refund_id: str) -> GatewayRefundResult:
        return GatewayRefundResult(provider_name="fake_local", provider_refund_id=provider_refund_id, provider_payment_id=prov_pay_id, status="confirmed", raw_status="processed", amount_paise=20000)

    monkeypatch.setattr(FakeLocalPaymentProvider, "fetch_refund", _ok_fetch)
    rec_ok = reconcile_pending_payments(db_session, settings=settings, hospital_id=hosp.hospital_id)
    assert rec_ok["refunds_confirmed"] == 1
    db_session.refresh(ref)
    assert ref.status == "confirmed"

    # Duplicate worker run does nothing
    rec_dup = reconcile_pending_payments(db_session, settings=settings, hospital_id=hosp.hospital_id)
    assert rec_dup["refunds_confirmed"] == 0

    # Late webhook after worker confirmation is idempotent
    wh_body = json.dumps({
        "event_id": f"evt_rf_{uuid4().hex[:8]}",
        "event": "refund.processed",
        "provider_refund_id": ref.provider_refund_id,
        "provider_payment_id": prov_pay_id,
        "status": "refund_processed",
        "amount_paise": 20000,
        "currency": "INR",
        "notes": {"hospital_id": str(hosp.hospital_id)},
    }).encode("utf-8")
    wh_sig = hmac.new(fl._secret.encode("utf-8"), wh_body, hashlib.sha256).hexdigest()
    wh_res = process_gateway_webhook(db_session, settings=settings, provider_name="fake_local", raw_body=wh_body, headers={"x-fake-signature": wh_sig})
    assert wh_res["status"] == "processed"
    db_session.refresh(inv)
    assert inv.credited_amount == Decimal("200.00")


def test_phase8_0f_postgres_financial_concurrency_races() -> None:
    pg_url = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set")

    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()

    with SessionLocal() as db:
        hosp = _seed_hosp(db)
        cash_u = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"c80f-{uuid4()}@example.com")
        bm_u = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm80f-{uuid4()}@example.com")
        pat = _make_patient(db, hosp.hospital_id)
        shift = open_cashier_shift(db, hospital_id=hosp.hospital_id, cashier_user_id=cash_u.user_id, opening_cash="500.00")
        c1 = record_service_charge(db, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"f1-{uuid4()}", description="Consult", unit_price=Decimal("1000.00"))
        inv = create_and_issue_invoice(db, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c1.charge_id], actor_user_id=bm_u.user_id, idempotency_key=f"fi-{uuid4()}")
        adv = collect_patient_advance(db, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, amount="300.00", payment_method="upi", actor_user_id=cash_u.user_id, idempotency_key=f"fa-{uuid4()}")
        db.commit()
        hid, cuid, sid, iid, aid = hosp.hospital_id, cash_u.user_id, shift.shift_id, inv.invoice_id, adv.advance_id

    # 1. Shift closing vs cash payment race
    def _close() -> str:
        with SessionLocal() as s:
            try:
                close_cashier_shift(s, hospital_id=hid, shift_id=sid, actor_user_id=cuid, actual_counted_cash="500.00")
                return "closed"
            except HTTPException:
                return "rejected"

    def _cash_pay() -> str:
        with SessionLocal() as s:
            try:
                collect_payment(s, hospital_id=hid, invoice_id=iid, payment_method="cash", amount="200.00", actor_user_id=cuid, idempotency_key=f"cp-{uuid4()}", shift_id=sid)
                return "paid"
            except HTTPException:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_close = pool.submit(_close)
        f_pay = pool.submit(_cash_pay)
        r_close, r_pay = f_close.result(), f_pay.result()
    assert r_close == "closed" or r_pay == "paid"

    # 2. Concurrent advance allocation (5 workers racing for 300.00 advance with 200.00 each -> at most 1 succeeds)
    def _apply_adv(i: int) -> str:
        with SessionLocal() as s:
            try:
                apply_advance_to_invoice(s, hospital_id=hid, advance_id=aid, invoice_id=iid, amount="200.00", actor_user_id=cuid, idempotency_key=f"aa-{i}-{uuid4()}")
                return "ok"
            except HTTPException:
                return "err"

    with ThreadPoolExecutor(max_workers=5) as pool:
        adv_results = list(pool.map(_apply_adv, range(5)))
    assert adv_results.count("ok") == 1
    engine.dispose()
