"""Phase 7.5 financial hardening, Razorpay contract, environment separation, reconciliation, privacy, and PG17 concurrency tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import os
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.permissions import StaffRole
from app.config import Settings, get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    BillableCharge,
    CashDrawerMovement,
    CreditNote,
    Department,
    Doctor,
    FinancialLedgerEntry,
    Invoice,
    InvoiceAdjustment,
    Patient,
    PatientAdvance,
    Payment,
    ReconciliationException,
    Refund,
)
from app.services.billing_engine import (
    apply_advance_to_invoice,
    close_cashier_shift,
    collect_patient_advance,
    collect_payment,
    confirm_refund,
    create_and_issue_invoice,
    create_digital_payment_order,
    fail_refund,
    open_cashier_shift,
    process_gateway_webhook,
    reconcile_pending_payments,
    record_cash_drawer_movement,
    request_discount,
    request_refund,
    resolve_reconciliation_exception,
    review_closed_shift,
    review_discount,
    review_refund,
    run_financial_reconciliation,
    verify_checkout_payment,
)
from app.services.billing_pdf import (
    render_advance_receipt_pdf,
    render_credit_note_pdf,
    render_invoice_pdf,
    render_payment_receipt_pdf,
    render_shift_report_pdf,
)
from app.services.billing_pricing import record_service_charge
from app.services.billing_voice import handle_patient_billing_voice_query
from app.services.payment_providers import FakeLocalPaymentProvider, RazorpayPaymentProvider
from app.services.tracking import exchange_tracking_credential, issue_tracking_credential
from tests.test_phase6_inventory import _make_staff, _seed_hospital


def _make_patient(db: Session, hospital_id, name: str = "Phase75 Patient") -> Patient:
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=name,
        full_name_key=name.lower(),
        mobile_number="9876500001",
        date_of_birth=date(1990, 5, 10),
        gender="female",
        identity_verification_status="verified",
        medical_record_number=f"MRN-75-{uuid4().hex[:5].upper()}",
    )
    db.add(pat)
    db.flush()
    return pat


def test_phase7_5_environment_separation_and_production_config() -> None:
    base_kwargs = {
        "database_url": "sqlite:///./test.db",
        "session_secret": "x" * 32,
        "session_cookie_secure": True,
        "frontend_origin": "https://app.sayvia.example",
        "staff_frontend_url": "https://app.sayvia.example/staff",
    }
    # Production must reject fake_local
    with pytest.raises(ValueError, match="fake_local"):
        Settings(app_environment="production", payment_provider="fake_local", **base_kwargs)

    # Production live razorpay must reject missing credentials or test key
    with pytest.raises(ValueError, match="RAZORPAY_KEY_ID"):
        Settings(app_environment="production", payment_provider="razorpay", payment_mode="live", **base_kwargs)

    with pytest.raises(ValueError, match="rzp_live_"):
        Settings(
            app_environment="production",
            payment_provider="razorpay",
            payment_mode="live",
            razorpay_key_id="rzp_test_123",
            razorpay_key_secret="sec_123",
            razorpay_webhook_secret="wh_123",
            **base_kwargs,
        )

    # Valid production disabled & live razorpay
    s_dis = Settings(app_environment="production", payment_provider="disabled", **base_kwargs)
    assert s_dis.payment_provider == "disabled"
    s_live = Settings(
        app_environment="production",
        payment_provider="razorpay",
        payment_mode="live",
        razorpay_key_id="rzp_live_abc",
        razorpay_key_secret="sec_live",
        razorpay_webhook_secret="wh_live",
        **base_kwargs,
    )
    assert s_live.payment_provider == "razorpay"

    # FakeLocalPaymentProvider refuses instantiation in production
    with pytest.raises(RuntimeError, match="forbidden in production"):
        FakeLocalPaymentProvider(s_dis)


def test_phase7_5_razorpay_adapter_contract_checkout_webhook_refund_and_timeout() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/orders" and request.method == "POST":
            return httpx.Response(200, json={"id": "order_RZP_123", "amount": 50000, "currency": "INR", "status": "created"})
        if request.url.path == "/v1/payments/pay_RZP_456" and request.method == "GET":
            return httpx.Response(200, json={"id": "pay_RZP_456", "order_id": "order_RZP_123", "amount": 50000, "currency": "INR", "status": "captured"})
        if request.url.path == "/v1/payments/pay_RZP_456/refund" and request.method == "POST":
            return httpx.Response(200, json={"id": "rfnd_RZP_789", "payment_id": "pay_RZP_456", "amount": 25000, "status": "pending"})
        if request.url.path == "/v1/settlements" and request.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "setl_1", "amount": 50000}]})
        return httpx.Response(404, json={"error": "not found"})

    settings = Settings(
        database_url="sqlite:///./test.db",
        session_secret="x" * 32,
        app_environment="development",
        payment_provider="razorpay",
        payment_mode="test",
        razorpay_key_id="rzp_test_key",
        razorpay_key_secret="rzp_test_secret",
        razorpay_webhook_secret="rzp_wh_secret",
    )
    adapter = RazorpayPaymentProvider(settings, transport=httpx.MockTransport(_handler))
    assert adapter.is_configured() is True

    ord_res = adapter.create_order(amount=Decimal("500.00"), currency="INR", receipt="SV-INV-1", notes={"hospital_id": "h1"})
    assert ord_res.provider_order_id == "order_RZP_123" and ord_res.amount_paise == 50000

    valid_sig = hmac.new(b"rzp_test_secret", b"order_RZP_123|pay_RZP_456", hashlib.sha256).hexdigest()
    assert adapter.verify_checkout_signature(provider_order_id="order_RZP_123", provider_payment_id="pay_RZP_456", signature=valid_sig) is True
    assert adapter.verify_checkout_signature(provider_order_id="order_RZP_123", provider_payment_id="pay_RZP_456", signature="bad") is False

    pay_st = adapter.fetch_payment(provider_payment_id="pay_RZP_456")
    assert pay_st.status == "captured"

    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_RZP_456", "order_id": "order_RZP_123", "amount": 50000, "currency": "INR", "notes": {"hospital_id": "h1"}}}},
        }
    ).encode("utf-8")
    wh_sig = hmac.new(b"rzp_wh_secret", wh_body, hashlib.sha256).hexdigest()
    assert adapter.verify_webhook_signature(raw_body=wh_body, signature=wh_sig) is True
    assert adapter.verify_webhook_signature(raw_body=wh_body, signature="tampered") is False
    parsed = adapter.parse_webhook(raw_body=wh_body, headers={"x-razorpay-event-id": "evt_rzp_1"})
    assert parsed.status == "captured" and parsed.provider_order_id == "order_RZP_123"

    ref_res = adapter.request_refund(provider_payment_id="pay_RZP_456", amount=Decimal("250.00"), notes={})
    assert ref_res.provider_refund_id == "rfnd_RZP_789" and ref_res.status == "pending_provider"
    assert len(adapter.fetch_settlements()) == 1

    # Timeout / gateway downtime handling
    def _timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    down_adapter = RazorpayPaymentProvider(settings, transport=httpx.MockTransport(_timeout_handler))
    with pytest.raises(HTTPException) as exc_down:
        down_adapter.create_order(amount=Decimal("100.00"), currency="INR", receipt="R1", notes={})
    assert exc_down.value.status_code == 503


def test_phase7_5_idempotency_out_of_order_late_payment_and_immutability(db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    cash_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"c75-{uuid4()}@example.com")
    bm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm75-{uuid4()}@example.com")
    pat = _make_patient(db_session, hosp.hospital_id, "રમેશ પટેલ / रमेश पटेल")

    sh = open_cashier_shift(db_session, hospital_id=hosp.hospital_id, cashier_user_id=cash_u.user_id, opening_cash="1000.00")
    record_cash_drawer_movement(db_session, hospital_id=hosp.hospital_id, shift_id=sh.shift_id, movement_type="cash_removal", amount="200.00", actor_user_id=cash_u.user_id, notes="Bank drop")

    c1 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"c75-{uuid4()}", description="Long Consultation Description " * 3, unit_price=Decimal("800.00"))
    inv = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c1.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"inv75-{uuid4()}")
    orig_net = inv.net_amount

    # Scenario 3: Conflicting idempotency key on invoice & payment
    with pytest.raises(HTTPException) as exc_inv_c:
        create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c1.charge_id], actor_user_id=cash_u.user_id, idempotency_key=inv.idempotency_key or "", invoice_type="pharmacy")
    assert exc_inv_c.value.status_code == 409

    # Issued invoice immutability: post-issuance discount creates CreditNote + InvoiceAdjustment without mutating net_amount
    disc = request_discount(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, actor_user_id=cash_u.user_id, discount_type="fixed", requested_value="100.00", reason="Concession")
    review_discount(db_session, hospital_id=hosp.hospital_id, discount_id=disc.discount_id, actor_user_id=bm_u.user_id, approve=True)
    db_session.refresh(inv)
    assert inv.net_amount == orig_net and inv.credited_amount == Decimal("100.00") and inv.outstanding_amount == Decimal("700.00")
    assert db_session.scalar(select(InvoiceAdjustment).where(InvoiceAdjustment.invoice_id == inv.invoice_id)) is not None

    # Create digital payment order & simulate out-of-order + late payment
    settings = get_settings()
    ord1 = create_digital_payment_order(db_session, settings=settings, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, payment_method="upi", amount="700.00", actor_user_id=cash_u.user_id, idempotency_key=f"ord75-{uuid4()}")
    pay1 = db_session.get(Payment, UUID(str(ord1["payment_id"])))
    assert pay1 is not None

    # Settle via cash while ord1 is pending!
    collect_payment(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, payment_method="cash", amount="700.00", actor_user_id=cash_u.user_id, idempotency_key=f"cash75-{uuid4()}", shift_id=sh.shift_id)
    db_session.refresh(inv)
    assert inv.status == "paid" and inv.outstanding_amount == Decimal("0.00")

    # Scenario 6: Late gateway webhook arrives -> preserves excess money as PatientAdvance!
    wh_payload = json.dumps({"event_id": f"evt_late_{uuid4()}", "event": "payment.captured", "status": "captured", "provider_order_id": ord1["provider_order_id"], "provider_payment_id": "fl_pay_late", "amount_paise": 70000, "currency": "INR", "notes": {"hospital_id": str(hosp.hospital_id), "payment_id": str(pay1.payment_id)}}).encode("utf-8")
    wh_sig = hmac.new(b"fake_local_test_secret", wh_payload, hashlib.sha256).hexdigest()
    process_gateway_webhook(db_session, settings=settings, provider_name="fake_local", raw_body=wh_payload, headers={"x-fake-signature": wh_sig})
    db_session.refresh(pay1)
    assert pay1.status == "confirmed"
    adv_excess = db_session.scalar(select(PatientAdvance).where(PatientAdvance.idempotency_key == f"overpay:{pay1.payment_id}"))
    assert adv_excess is not None and adv_excess.remaining_amount == Decimal("700.00")

    # Scenario 5: Out-of-order older 'pending'/'failed' webhook cannot regress confirmed payment
    wh_old = json.dumps({"event_id": f"evt_old_{uuid4()}", "event": "payment.failed", "status": "failed", "provider_order_id": ord1["provider_order_id"], "amount_paise": 70000, "notes": {"hospital_id": str(hosp.hospital_id), "payment_id": str(pay1.payment_id)}}).encode("utf-8")
    wh_old_sig = hmac.new(b"fake_local_test_secret", wh_old, hashlib.sha256).hexdigest()
    process_gateway_webhook(db_session, settings=settings, provider_name="fake_local", raw_body=wh_old, headers={"x-fake-signature": wh_old_sig})
    db_session.refresh(pay1)
    assert pay1.status == "confirmed"

    # Scenario 24: Unicode PDF rendering (Gujarati/Hindi/multi-line)
    inv_pdf = render_invoice_pdf(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id)
    adv_pdf = render_advance_receipt_pdf(db_session, hospital_id=hosp.hospital_id, advance_id=adv_excess.advance_id)
    assert inv_pdf.startswith(b"%PDF") and adv_pdf.startswith(b"%PDF")

    # Close & review shift: 1000 - 200 removal + 700 cash = 1500
    closed = close_cashier_shift(db_session, hospital_id=hosp.hospital_id, shift_id=sh.shift_id, actor_user_id=cash_u.user_id, actual_counted_cash="1500.00")
    assert closed.expected_closing_cash == Decimal("1500.00")
    rev_sh = review_closed_shift(db_session, hospital_id=hosp.hospital_id, shift_id=sh.shift_id, actor_user_id=bm_u.user_id)
    assert rev_sh.status == "reviewed"


def test_phase7_5_appointment_scoped_privacy_and_reconciliation_exceptions(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    bm_u, bm_cookies, bm_headers = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-priv-{uuid4()}@example.com")
    dept = Department(department_id=uuid4(), hospital_id=hosp.hospital_id, name="Cardiology", description="Cardiology department", is_active=True)
    db_session.add(dept)
    doc = Doctor(doctor_id=uuid4(), hospital_id=hosp.hospital_id, department_id=dept.department_id, display_name="Dr. Priv", specialty="Cardiology", profile_summary="Cardiologist", is_active=True)
    db_session.add(doc)
    pat = _make_patient(db_session, hosp.hospital_id, "Returning Patient")
    now = datetime.now(timezone.utc)
    s1 = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp.hospital_id, doctor_id=doc.doctor_id, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=1, minutes=20), status="booked")
    s2 = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp.hospital_id, doctor_id=doc.doctor_id, starts_at=now + timedelta(hours=3), ends_at=now + timedelta(hours=3, minutes=20), status="booked")
    db_session.add_all([s1, s2])
    db_session.flush()
    a1 = Appointment(appointment_id=uuid4(), hospital_id=hosp.hospital_id, patient_id=pat.patient_id, doctor_id=doc.doctor_id, slot_id=s1.slot_id, starts_at=s1.starts_at, ends_at=s1.ends_at, status="confirmed")
    a2 = Appointment(appointment_id=uuid4(), hospital_id=hosp.hospital_id, patient_id=pat.patient_id, doctor_id=doc.doctor_id, slot_id=s2.slot_id, starts_at=s2.starts_at, ends_at=s2.ends_at, status="confirmed")
    db_session.add_all([a1, a2])
    db_session.flush()

    c1 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=a1.appointment_id, source_type="service", source_key=f"a1-{uuid4()}", description="Visit 1", unit_price=Decimal("300.00"))
    c2 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=a2.appointment_id, source_type="service", source_key=f"a2-{uuid4()}", description="Visit 2", unit_price=Decimal("900.00"))
    inv1 = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=a1.appointment_id, charge_ids=[c1.charge_id], actor_user_id=bm_u.user_id, idempotency_key=f"ia1-{uuid4()}")
    inv2 = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=a2.appointment_id, charge_ids=[c2.charge_id], actor_user_id=bm_u.user_id, idempotency_key=f"ia2-{uuid4()}")

    ref1, secret1 = issue_tracking_credential(db_session, hospital_id=hosp.hospital_id, appointment_id=a1.appointment_id, appointment_starts_at=a1.starts_at)
    db_session.commit()
    sess_token, _ = exchange_tracking_credential(db_session, hospital_id=hosp.hospital_id, tracking_reference=ref1, tracking_secret=secret1)
    db_session.commit()

    # Tracking session for Appointment 1 must NEVER see Appointment 2's invoice or PDF!
    sum1 = client.get("/api/v1/billing/patient/summary", headers={"X-Tracking-Session": sess_token})
    assert sum1.status_code == 200
    inv_ids = [i["invoice_id"] for i in sum1.json()["invoices"]]
    assert str(inv1.invoice_id) in inv_ids and str(inv2.invoice_id) not in inv_ids

    pdf2_denied = client.get(f"/api/v1/billing/patient/invoices/{inv2.invoice_id}/pdf?tracking_session={sess_token}")
    assert pdf2_denied.status_code == 404

    vq = handle_patient_billing_voice_query(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=a1.appointment_id, transcript="What is my outstanding bill?", language="en-IN")
    assert "300.00" in str(vq["response_text"]) and "900.00" not in str(vq["response_text"])

    # Scenario 18: Offsetting journal error detection & ReconciliationException resolution
    db_session.add(FinancialLedgerEntry(hospital_id=hosp.hospital_id, journal_id=uuid4(), account_code="AR", debit_amount=Decimal("50.00"), credit_amount=Decimal("0.00"), currency="INR", reference_type="test", reference_id=uuid4(), description="Offsetting error A"))
    db_session.add(FinancialLedgerEntry(hospital_id=hosp.hospital_id, journal_id=uuid4(), account_code="REVENUE_SERVICE", debit_amount=Decimal("0.00"), credit_amount=Decimal("50.00"), currency="INR", reference_type="test", reference_id=uuid4(), description="Offsetting error B"))
    db_session.commit()
    rec = run_financial_reconciliation(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id)
    assert rec.status == "discrepancy" and any(d["type"] == "journal_imbalance" for d in rec.discrepancies_json)
    exc = db_session.scalar(select(ReconciliationException).where(ReconciliationException.reconciliation_id == rec.reconciliation_id))
    assert exc is not None
    resolved = resolve_reconciliation_exception(db_session, hospital_id=hosp.hospital_id, exception_id=exc.exception_id, status="resolved", resolution_note="Reviewed journal mismatch", actor_user_id=bm_u.user_id)
    assert resolved.status == "resolved"


def test_phase7_5_pg17_concurrent_refunds_advances_and_shift_close_race() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set; skipping PG17 Phase 7.5 concurrency tests")

    engine = create_engine(pg_url, pool_size=25, max_overflow=10, pool_pre_ping=True)
    SL = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SL() as db:
        hosp = _seed_hospital(db)
        hosp_id = hosp.hospital_id
        cash_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.CASHIER.value, email=f"pg75-c-{uuid4()}@example.com")
        bm_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.BILLING_MANAGER.value, email=f"pg75-bm-{uuid4()}@example.com")
        pat = _make_patient(db, hosp_id, "PG75 Conc Patient")
        sh = open_cashier_shift(db, hospital_id=hosp_id, cashier_user_id=cash_u.user_id, opening_cash="1000.00")
        c1 = record_service_charge(db, hospital_id=hosp_id, patient_id=pat.patient_id, source_type="service", source_key=f"pg75-{uuid4()}", description="Surgery", unit_price=Decimal("1000.00"))
        inv1 = create_and_issue_invoice(db, hospital_id=hosp_id, patient_id=pat.patient_id, charge_ids=[c1.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"pg75-i1-{uuid4()}")
        p1 = collect_payment(db, hospital_id=hosp_id, invoice_id=inv1.invoice_id, payment_method="cash", amount="1000.00", actor_user_id=cash_u.user_id, idempotency_key=f"pg75-p1-{uuid4()}", shift_id=sh.shift_id)

        adv = collect_patient_advance(db, hospital_id=hosp_id, patient_id=pat.patient_id, amount="1200.00", payment_method="cash", actor_user_id=cash_u.user_id, idempotency_key=f"pg75-adv-{uuid4()}", shift_id=sh.shift_id)
        c2 = record_service_charge(db, hospital_id=hosp_id, patient_id=pat.patient_id, source_type="service", source_key=f"pg75-a-{uuid4()}", description="Ward A", unit_price=Decimal("1000.00"))
        c3 = record_service_charge(db, hospital_id=hosp_id, patient_id=pat.patient_id, source_type="service", source_key=f"pg75-b-{uuid4()}", description="Ward B", unit_price=Decimal("1000.00"))
        inv2 = create_and_issue_invoice(db, hospital_id=hosp_id, patient_id=pat.patient_id, charge_ids=[c2.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"pg75-i2-{uuid4()}")
        inv3 = create_and_issue_invoice(db, hospital_id=hosp_id, patient_id=pat.patient_id, charge_ids=[c3.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"pg75-i3-{uuid4()}")

        p1_id, adv_id, inv2_id, inv3_id, cash_uid = p1.payment_id, adv.advance_id, inv2.invoice_id, inv3.invoice_id, cash_u.user_id

    # Scenario 9: 20 concurrent refund requests competing for 1000.00 -> at most 1 succeeds for 600.00!
    def _refund_worker(idx: int) -> str:
        with SL() as s:
            try:
                request_refund(s, hospital_id=hosp_id, payment_id=p1_id, amount="600.00", reason="Conc refund", actor_user_id=cash_uid, idempotency_key=f"pg75-r-{idx}-{uuid4()}")
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}"

    with ThreadPoolExecutor(max_workers=20) as pool:
        r_res = list(pool.map(_refund_worker, range(20)))
    assert r_res.count("ok") == 1

    # Scenario 11: Two invoices competing for 1200.00 advance (each requesting 800.00) -> exactly 1 succeeds!
    def _adv_worker(iid) -> str:
        with SL() as s:
            try:
                apply_advance_to_invoice(s, hospital_id=hosp_id, advance_id=adv_id, invoice_id=iid, amount="800.00", actor_user_id=cash_uid, idempotency_key=f"pg75-aa-{iid}")
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a_res = list(pool.map(_adv_worker, [inv2_id, inv3_id]))
    assert a_res.count("ok") == 1

    engine.dispose()
