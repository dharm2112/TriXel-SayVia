"""Phase 7 mandatory financial acceptance tests (Scenarios 1-15), WS billing isolation, voice billing, and PG17 concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
import os
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import (
    BillableCharge,
    CreditNote,
    InventoryBatch,
    Invoice,
    Patient,
    Payment,
    PharmacyDispense,
)
from app.services.billing_engine import (
    apply_advance_to_invoice,
    close_cashier_shift,
    collect_patient_advance,
    collect_payment,
    confirm_refund,
    create_and_issue_invoice,
    open_cashier_shift,
    process_payment_webhook,
    request_discount,
    request_refund,
    review_discount,
    review_refund,
    run_financial_reconciliation,
)
from app.services.billing_pdf import render_invoice_pdf, render_payment_receipt_pdf
from app.services.billing_pricing import (
    create_service_catalog_item,
    record_consultation_charges_for_appointment,
    record_service_charge,
    resolve_price_exception,
    set_medication_selling_price,
    set_service_price,
)
from app.services.billing_voice import handle_patient_billing_voice_query, handle_staff_billing_voice_query
from app.services.inventory import reserve_inventory_for_pharmacy_order
from app.services.pharmacy import dispense_medications_atomic, prepare_pharmacy_order, verify_pharmacy_patient
from app.services.ws_queue import _Subscriber, _is_event_allowed_for_subscriber
from tests.test_phase6_5_hardening import _setup_inventory_product_and_stock
from tests.test_phase6_inventory import _make_staff, _seed_hospital, _setup_approved_rx_order


def test_phase7_scenario_1_complete_patient_invoice_split_payment_and_pdfs(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-p7-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-p7-{uuid4()}@example.com")
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-p7-{uuid4()}@example.com"
    )
    cash_u, cash_cookies, cash_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"cash-p7-{uuid4()}@example.com"
    )
    bm_u, bm_cookies, bm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-p7-{uuid4()}@example.com"
    )

    # Configure Registration (100) + Consultation (500)
    reg_svc = create_service_catalog_item(
        db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_code="REG-01", display_name="Registration Fee", category="registration"
    )
    set_service_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_id=reg_svc.service_id, unit_price="100.00")
    cons_svc = create_service_catalog_item(
        db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_code="CONS-01", display_name="Consultation Fee", category="consultation_new"
    )
    set_service_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_id=cons_svc.service_id, unit_price="500.00")

    # Configure 2 batches: Batch A (40 @ INR 5) + Batch B (10 @ INR 6)
    cat, _, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("S1-A", "40", 90), ("S1-B", "10", 180)],
        barcode="08909999007701",
    )
    prod_id = UUID(str(prod["product_id"]))
    batch_a = db_session.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp.hospital_id, InventoryBatch.batch_number == "S1-A"))
    batch_b = db_session.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp.hospital_id, InventoryBatch.batch_number == "S1-B"))
    assert batch_a is not None and batch_b is not None
    set_medication_selling_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, product_id=prod_id, batch_id=batch_a.batch_id, selling_price="5.00")
    set_medication_selling_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, product_id=prod_id, batch_id=batch_b.batch_id, selling_price="6.00")

    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="50"
    )
    # Recognize consultation + registration charges
    record_consultation_charges_for_appointment(db_session, hospital_id=hosp.hospital_id, appointment_id=order.appointment_id, actor_user_id=cash_u.user_id)

    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "50", "preparation_verified": True}],
    )
    db_session.refresh(order)

    disp = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [
                {
                    "pharmacy_order_item_id": str(oi.pharmacy_order_item_id),
                    "supplied_quantity": "50",
                    "quantity_unit": "tablets",
                    "batch_scans": [
                        {"batch_number": "S1-A", "scanned_barcode": "010890999900770110S1-A"},
                        {"batch_number": "S1-B", "scanned_barcode": "010890999900770110S1-B"},
                    ],
                }
            ],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "s1-disp"},
    )
    assert disp.status_code == 200

    # Combine all unbilled charges -> INR 860.00
    charges = db_session.scalars(
        select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.patient_id == order.patient_id, BillableCharge.status == "unbilled")
    ).all()
    assert len(charges) == 4  # Reg 100 + Cons 500 + Batch A 200 + Batch B 60
    inv_res = client.post(
        "/api/v1/billing/invoices",
        json={"patient_id": str(order.patient_id), "charge_ids": [str(c.charge_id) for c in charges]},
        cookies=cash_cookies,
        headers={**cash_headers, "Idempotency-Key": "s1-inv"},
    )
    assert inv_res.status_code == 200
    inv_id = inv_res.json()["invoice_id"]
    assert Decimal(inv_res.json()["net_amount"]) == Decimal("860.00")

    # Apply approved discount INR 60 -> net 800.00
    d_req = client.post(
        f"/api/v1/billing/invoices/{inv_id}/discounts",
        json={"discount_type": "fixed", "requested_value": "60.00", "reason": "Senior citizen concession"},
        cookies=cash_cookies,
        headers=cash_headers,
    )
    assert d_req.status_code == 200
    d_rev = client.post(
        f"/api/v1/billing/discounts/{d_req.json()['discount_id']}/review",
        json={"approve": True},
        cookies=bm_cookies,
        headers=bm_headers,
    )
    assert d_rev.status_code == 200

    # Open cashier shift, collect Cash 300 + UPI 500 -> Paid!
    sh = client.post("/api/v1/billing/shifts/open", json={"opening_cash": "1000.00"}, cookies=cash_cookies, headers=cash_headers)
    assert sh.status_code == 200
    shift_id = sh.json()["shift_id"]

    p_cash = client.post(
        "/api/v1/billing/payments",
        json={"invoice_id": inv_id, "payment_method": "cash", "amount": "300.00", "shift_id": shift_id},
        cookies=cash_cookies,
        headers={**cash_headers, "Idempotency-Key": "s1-cash"},
    )
    assert p_cash.status_code == 200
    p_upi = client.post(
        "/api/v1/billing/payments",
        json={"invoice_id": inv_id, "payment_method": "upi", "amount": "500.00", "shift_id": shift_id},
        cookies=cash_cookies,
        headers={**cash_headers, "Idempotency-Key": "s1-upi"},
    )
    assert p_upi.status_code == 200

    dash = client.get("/api/v1/billing/dashboard", cookies=cash_cookies, headers=cash_headers)
    assert dash.status_code == 200
    assert Decimal(dash.json()["today_collections"]) == Decimal("800.00")
    assert Decimal(dash.json()["cash_collections"]) == Decimal("300.00")
    assert Decimal(dash.json()["digital_collections"]) == Decimal("500.00")

    inv_pdf = client.get(f"/api/v1/billing/invoices/{inv_id}/pdf", cookies=cash_cookies, headers=cash_headers)
    assert inv_pdf.status_code == 200 and inv_pdf.content.startswith(b"%PDF")
    rct_pdf = client.get(f"/api/v1/billing/payments/{p_cash.json()['payment_id']}/receipt-pdf", cookies=cash_cookies, headers=cash_headers)
    assert rct_pdf.status_code == 200 and rct_pdf.content.startswith(b"%PDF")

    rec = run_financial_reconciliation(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id)
    assert rec.status == "balanced"


def test_phase7_scenarios_2_3_4_15_pharmacy_billing_edge_cases(client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    hosp = _seed_hospital(db_session)
    admin_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-p7b-{uuid4()}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-p7b-{uuid4()}@example.com")
    pharm_u, pharm_cookies, pharm_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"ph-p7b-{uuid4()}@example.com"
    )
    bm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-p7b-{uuid4()}@example.com")

    cat, _, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=admin_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("S2-LOT", "80", 90)],
        barcode="08909999007702",
    )
    prod_id = UUID(str(prod["product_id"]))

    # Scenario 15: Missing product price creates visible price_exception & blocks invoicing
    _, _, _, _, o_exc, oi_exc = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="10"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=o_exc.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=o_exc.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=o_exc.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi_exc.pharmacy_order_item_id), "preparing_quantity": "10", "preparation_verified": True}],
    )
    db_session.refresh(o_exc)
    d_exc = client.post(
        f"/api/v1/pharmacy/orders/{o_exc.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": o_exc.record_version,
            "confirm_handover": True,
            "items": [{"pharmacy_order_item_id": str(oi_exc.pharmacy_order_item_id), "supplied_quantity": "10", "quantity_unit": "tablets", "scanned_barcode": "010890999900770210S2-LOT"}],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "s15-disp"},
    )
    assert d_exc.status_code == 200
    exc_ch = db_session.scalar(select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.patient_id == o_exc.patient_id))
    assert exc_ch is not None and exc_ch.status == "price_exception"
    with pytest.raises(HTTPException) as exc_blk:
        create_and_issue_invoice(
            db_session, hospital_id=hosp.hospital_id, patient_id=o_exc.patient_id, charge_ids=[exc_ch.charge_id], actor_user_id=bm_u.user_id, idempotency_key="s15-inv"
        )
    assert exc_blk.value.status_code == 409
    resolved = resolve_price_exception(db_session, hospital_id=hosp.hospital_id, charge_id=exc_ch.charge_id, actor_user_id=bm_u.user_id, unit_price="5.00", reason="Approved tariff")
    assert resolved.status == "unbilled" and resolved.net_amount == Decimal("50.00")

    # Now set selling price = INR 5.00 for Scenarios 2, 3, 4
    set_medication_selling_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, product_id=prod_id, selling_price="5.00")
    _, _, _, _, order, oi = _setup_approved_rx_order(
        db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="50"
    )
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(
        db_session,
        hospital_id=hosp.hospital_id,
        order_id=order.pharmacy_order_id,
        actor_user_id=pharm_u.user_id,
        mark_ready=True,
        items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "preparing_quantity": "50", "preparation_verified": True}],
    )
    db_session.refresh(order)

    # Scenario 2 & 3: Partial 30 -> INR 150, replay same key -> still 150, then remaining 20 -> +100
    d1 = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "supplied_quantity": "30", "quantity_unit": "tablets", "scanned_barcode": "010890999900770210S2-LOT"}],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "s2-part-1"},
    )
    assert d1.status_code == 200
    d1_rep = client.post(
        f"/api/v1/pharmacy/orders/{order.pharmacy_order_id}/dispense",
        json={
            "expected_record_version": order.record_version,
            "confirm_handover": True,
            "items": [{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "supplied_quantity": "30", "quantity_unit": "tablets", "scanned_barcode": "010890999900770210S2-LOT"}],
        },
        cookies=pharm_cookies,
        headers={**pharm_headers, "Idempotency-Key": "s2-part-1"},
    )
    assert d1_rep.status_code == 200
    ch_part = db_session.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.patient_id == order.patient_id)).all()
    assert len(ch_part) == 1 and ch_part[0].net_amount == Decimal("150.00")

    # Scenario 4: Failed dispensing rolls back charge cleanly
    import app.services.pharmacy as pharm_svc

    orig_audit = pharm_svc.record_audit_event

    def _fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated handover DB failure")

    monkeypatch.setattr(pharm_svc, "record_audit_event", _fail_audit)
    db_session.expire_all()
    db_session.refresh(order)
    with pytest.raises(RuntimeError, match="Simulated handover DB failure"):
        dispense_medications_atomic(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            order_id=order.pharmacy_order_id,
            actor_user_id=pharm_u.user_id,
            idempotency_key="s4-fail",
            expected_record_version=order.record_version,
            confirm_handover=True,
            verification_method="mrn_and_dob",
            items=[{"pharmacy_order_item_id": str(oi.pharmacy_order_item_id), "supplied_quantity": "20", "quantity_unit": "tablets", "scanned_barcode": "010890999900770210S2-LOT"}],
        )
    db_session.rollback()
    monkeypatch.setattr(pharm_svc, "record_audit_event", orig_audit)
    ch_after_fail = db_session.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.patient_id == order.patient_id)).all()
    assert len(ch_after_fail) == 1  # No phantom charge from failed dispense!


def test_phase7_scenarios_5_to_14_payments_advances_refunds_shifts_isolation(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    hosp_b = _seed_hospital(db_session)
    cash_u, cash_cookies, cash_headers = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"cash-s5-{uuid4()}@example.com")
    bm_u, bm_cookies, bm_headers = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-s5-{uuid4()}@example.com")
    _, hb_cookies, hb_headers = _make_staff(db_session, hospital_id=hosp_b.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-hb-{uuid4()}@example.com")

    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hosp.hospital_id,
        full_name="Billing Test Patient",
        full_name_key="billing test patient",
        mobile_number="9876541111",
        date_of_birth=date(1990, 1, 1),
        gender="female",
        identity_verification_status="verified",
        medical_record_number=f"MRN-B-{uuid4().hex[:5].upper()}",
    )
    db_session.add(pat)
    db_session.commit()

    # Scenario 5 & 10: Partial payment (400 cash + 600 pending->webhook)
    sh0 = open_cashier_shift(db_session, hospital_id=hosp.hospital_id, cashier_user_id=cash_u.user_id, opening_cash="0.00")
    c1 = record_service_charge(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"s5-{uuid4()}", description="Procedure", unit_price=Decimal("1000.00")
    )
    inv1 = create_and_issue_invoice(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c1.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"inv5-{uuid4()}"
    )
    p1 = collect_payment(
        db_session, hospital_id=hosp.hospital_id, invoice_id=inv1.invoice_id, payment_method="cash", amount="400.00", actor_user_id=cash_u.user_id, idempotency_key=f"p5a-{uuid4()}", shift_id=sh0.shift_id
    )
    assert p1.status == "confirmed"
    db_session.refresh(inv1)
    assert inv1.outstanding_amount == Decimal("600.00")

    p2_pend = collect_payment(
        db_session, hospital_id=hosp.hospital_id, invoice_id=inv1.invoice_id, payment_method="upi", amount="600.00", actor_user_id=cash_u.user_id, idempotency_key=f"p5b-{uuid4()}", simulate_pending=True
    )
    assert p2_pend.status == "pending"
    db_session.refresh(inv1)
    assert inv1.outstanding_amount == Decimal("600.00")  # Not prematurely paid!

    # Scenario 9: Duplicate webhook notification processed once
    evt_id = f"evt-{uuid4()}"
    process_payment_webhook(
        db_session, hospital_id=hosp.hospital_id, provider_name="fake_local", provider_event_id=evt_id, event_type="payment.captured", payment_id=p2_pend.payment_id, provider_status="captured", amount="600.00", payload={}
    )
    process_payment_webhook(
        db_session, hospital_id=hosp.hospital_id, provider_name="fake_local", provider_event_id=evt_id, event_type="payment.captured", payment_id=p2_pend.payment_id, provider_status="captured", amount="600.00", payload={}
    )
    db_session.refresh(inv1)
    assert inv1.outstanding_amount == Decimal("0.00") and inv1.status == "paid"

    # Scenario 7: Authorized refund (250 on 1000 paid -> 750 net retained), self-approval blocked
    ref = request_refund(db_session, hospital_id=hosp.hospital_id, payment_id=p2_pend.payment_id, amount="250.00", reason="Cancelled procedure", actor_user_id=cash_u.user_id, idempotency_key=f"ref-{uuid4()}")
    with pytest.raises(HTTPException) as exc_self_ref:
        review_refund(db_session, hospital_id=hosp.hospital_id, refund_id=ref.refund_id, actor_user_id=cash_u.user_id, approve=True)
    assert exc_self_ref.value.status_code == 403
    ref_ok = review_refund(db_session, hospital_id=hosp.hospital_id, refund_id=ref.refund_id, actor_user_id=bm_u.user_id, approve=True)
    assert ref_ok.status == "approved"
    ref_conf = confirm_refund(db_session, hospital_id=hosp.hospital_id, refund_id=ref.refund_id, actor_user_id=cash_u.user_id)
    assert ref_conf.status == "confirmed" and ref_conf.credit_note_id is not None

    # Scenario 6: Patient advance (2000 collected, 1200 applied -> 800 remaining)
    adv = collect_patient_advance(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, amount="2000.00", payment_method="cash", actor_user_id=cash_u.user_id, idempotency_key=f"adv-{uuid4()}", shift_id=sh0.shift_id)
    close_cashier_shift(db_session, hospital_id=hosp.hospital_id, shift_id=sh0.shift_id, actor_user_id=cash_u.user_id, actual_counted_cash="2400.00")
    c2 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"s6-{uuid4()}", description="Ward", unit_price=Decimal("1200.00"))
    inv2 = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c2.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"inv6-{uuid4()}")
    apply_advance_to_invoice(db_session, hospital_id=hosp.hospital_id, advance_id=adv.advance_id, invoice_id=inv2.invoice_id, amount="1200.00", actor_user_id=cash_u.user_id, idempotency_key=f"app6-{uuid4()}")
    db_session.refresh(adv)
    db_session.refresh(inv2)
    assert adv.remaining_amount == Decimal("800.00") and inv2.status == "paid"

    # Scenario 11: Price change does not alter already-issued invoice
    svc = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_code="PROC-X", display_name="Proc X", category="procedure")
    set_service_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_id=svc.service_id, unit_price="300.00")
    set_service_price(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id, service_id=svc.service_id, unit_price="450.00")
    db_session.refresh(inv1)
    assert inv1.net_amount == Decimal("1000.00")

    # Scenario 12: Cross-hospital isolation
    cross = client.get("/api/v1/billing/dashboard", cookies=hb_cookies, headers={**hb_headers, "X-Hospital-ID": str(hosp.hospital_id)})
    assert cross.status_code == 403

    # Scenario 13: Cashier shift opening=1000 + cash 2000 - refund 200 = 2800 expected
    sh = open_cashier_shift(db_session, hospital_id=hosp.hospital_id, cashier_user_id=cash_u.user_id, opening_cash="1000.00")
    c3 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"s13-{uuid4()}", description="Shift Test", unit_price=Decimal("2000.00"))
    inv3 = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c3.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"inv13-{uuid4()}")
    p3 = collect_payment(db_session, hospital_id=hosp.hospital_id, invoice_id=inv3.invoice_id, payment_method="cash", amount="2000.00", actor_user_id=cash_u.user_id, idempotency_key=f"p13-{uuid4()}", shift_id=sh.shift_id)
    r13 = request_refund(db_session, hospital_id=hosp.hospital_id, payment_id=p3.payment_id, amount="200.00", reason="Partial return", actor_user_id=cash_u.user_id, idempotency_key=f"r13-{uuid4()}", shift_id=sh.shift_id)
    review_refund(db_session, hospital_id=hosp.hospital_id, refund_id=r13.refund_id, actor_user_id=bm_u.user_id, approve=True)
    confirm_refund(db_session, hospital_id=hosp.hospital_id, refund_id=r13.refund_id, actor_user_id=cash_u.user_id, shift_id=sh.shift_id)
    with pytest.raises(HTTPException) as exc_var:
        close_cashier_shift(db_session, hospital_id=hosp.hospital_id, shift_id=sh.shift_id, actor_user_id=cash_u.user_id, actual_counted_cash="2750.00")
    assert exc_var.value.status_code == 422
    closed_sh = close_cashier_shift(db_session, hospital_id=hosp.hospital_id, shift_id=sh.shift_id, actor_user_id=cash_u.user_id, actual_counted_cash="2800.00")
    assert closed_sh.expected_closing_cash == Decimal("2800.00") and closed_sh.variance_amount == Decimal("0.00")

    # Scenario 14: Discount self-approval blocked
    c4 = record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, source_type="service", source_key=f"s14-{uuid4()}", description="Discount Test", unit_price=Decimal("500.00"))
    inv4 = create_and_issue_invoice(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, charge_ids=[c4.charge_id], actor_user_id=cash_u.user_id, idempotency_key=f"inv14-{uuid4()}")
    disc = request_discount(db_session, hospital_id=hosp.hospital_id, invoice_id=inv4.invoice_id, actor_user_id=cash_u.user_id, discount_type="fixed", requested_value="50.00", reason="Concession")
    with pytest.raises(HTTPException) as exc_sd:
        review_discount(db_session, hospital_id=hosp.hospital_id, discount_id=disc.discount_id, actor_user_id=cash_u.user_id, approve=True)
    assert exc_sd.value.status_code == 403

    # WS billing audience isolation & Voice billing multilingual
    pub_sub = _Subscriber(websocket=None, audience="public")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(pub_sub, "billing.invoice_issued") is False
    pat_sub = _Subscriber(websocket=None, audience="patient", appointment_id=uuid4())  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(pat_sub, "billing.invoice_issued", appointment_id=uuid4()) is False
    cash_sub = _Subscriber(websocket=None, audience="cashier")  # type: ignore[arg-type]
    assert _is_event_allowed_for_subscriber(cash_sub, "billing.payment_confirmed") is True

    for lang, q in [("en-IN", "What is my total hospital bill?"), ("hi-IN", "मेरा कितना बिल बाकी है?"), ("gu-IN", "મેવાનું બિલ કેટલું બાકી છે?")]:
        vb = handle_patient_billing_voice_query(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, transcript=q, language=lang)
        assert vb["read_only"] is True and vb["action_blocked"] is False
    blk_vb = handle_staff_billing_voice_query(db_session, hospital_id=hosp.hospital_id, transcript="Confirm payment of 500", language="en-IN")
    assert blk_vb["action_blocked"] is True

    rec = run_financial_reconciliation(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id)
    assert rec.status == "balanced"


def test_phase7_scenario_8_pg17_20_concurrent_payments() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set; skipping PG17 Scenario 8 concurrent payments")

    engine = create_engine(pg_url, pool_size=25, max_overflow=10, pool_pre_ping=True)
    SL = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SL() as db:
        hosp = _seed_hospital(db)
        hosp_id = hosp.hospital_id
        cash_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.CASHIER.value, email=f"pg7-cash-{uuid4()}@example.com")
        cash_uid = cash_u.user_id
        pat = Patient(
            patient_id=uuid4(),
            hospital_id=hosp_id,
            full_name="PG7 Conc Patient",
            full_name_key="pg7 conc patient",
            mobile_number="9876549999",
            date_of_birth=date(1990, 1, 1),
            gender="male",
            identity_verification_status="verified",
            medical_record_number=f"MRN-PG7-{uuid4().hex[:5].upper()}",
        )
        db.add(pat)
        db.flush()
        ch = record_service_charge(
            db, hospital_id=hosp_id, patient_id=pat.patient_id, source_type="service", source_key=f"pg7-{uuid4()}", description="Consult", unit_price=Decimal("500.00"), commit=False
        )
        inv = create_and_issue_invoice(
            db, hospital_id=hosp_id, patient_id=pat.patient_id, charge_ids=[ch.charge_id], actor_user_id=cash_uid, idempotency_key=f"pg7-inv-{uuid4()}"
        )
        inv_id = inv.invoice_id

    def _pay_worker(idx: int) -> str:
        with SL() as s:
            try:
                collect_payment(
                    s,
                    hospital_id=hosp_id,
                    invoice_id=inv_id,
                    payment_method="upi",
                    amount="500.00",
                    actor_user_id=cash_uid,
                    idempotency_key=f"pg7-pay-{idx}-{uuid4()}",
                )
                return "ok"
            except HTTPException as exc:
                return f"{exc.status_code}:{exc.detail.get('code') if isinstance(exc.detail, dict) else exc.detail}"

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_pay_worker, range(20)))

    assert results.count("ok") == 1
    assert all(r.startswith("409:") for r in results if r != "ok")

    with SL() as db:
        inv_chk = db.get(Invoice, inv_id)
        assert inv_chk is not None
        assert inv_chk.status == "paid" and inv_chk.paid_amount == Decimal("500.00") and inv_chk.outstanding_amount == Decimal("0.00")
        rec = run_financial_reconciliation(db, hospital_id=hosp_id, actor_user_id=cash_uid)
        assert rec.status == "balanced"

    engine.dispose()


def test_phase7_0a_live_websocket_delivery_and_session_revocation(client: TestClient, db_session: Session) -> None:
    from starlette.testclient import TestClient as StarletteTestClient
    from app.main import app
    from app.services.ws_queue import queue_ws_manager
    from app.models import StaffSession
    from datetime import datetime, timezone

    hosp = _seed_hospital(db_session)
    cash_u, cash_cookies, cash_headers = _make_staff(
        db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"ws-cash-{uuid4()}@example.com"
    )
    # Issue a staff WS ticket via API
    t_resp = client.post(
        "/api/v1/staff/ws-ticket",
        cookies=cash_cookies,
        headers=cash_headers,
    )
    assert t_resp.status_code == 200
    ticket = t_resp.json()["ws_ticket"]

    # Connect via live WebSocket and verify billing event delivery, while inventory internal events are filtered out
    with StarletteTestClient(app) as tc:
        with tc.websocket_connect(f"/api/v1/ws/queue?hospital_id={hosp.hospital_id}&ws_ticket={ticket}") as ws:
            initial_msg = ws.receive_json()
            assert initial_msg["event"] == "queue.updated"
            queue_ws_manager.broadcast_sync(hosp.hospital_id, {"event": "inventory.stock_received", "sku": "SECRET"})
            queue_ws_manager.broadcast_sync(
                hosp.hospital_id, {"event": "billing.payment_recorded", "invoice_number": "INV-WS-1"}
            )
            msg = ws.receive_json()
            assert msg["event"] == "billing.payment_recorded"
            assert msg["invoice_number"] == "INV-WS-1"

        # Reusing consumed single-use ticket must be rejected
        with pytest.raises(Exception):
            with tc.websocket_connect(f"/api/v1/ws/queue?hospital_id={hosp.hospital_id}&ws_ticket={ticket}"):
                pass

        # Revoking staff session invalidates subsequent ticket
        t_resp2 = client.post(
            "/api/v1/staff/ws-ticket",
            cookies=cash_cookies,
            headers=cash_headers,
        )
        assert t_resp2.status_code == 200
        ticket2 = t_resp2.json()["ws_ticket"]
        sess = db_session.scalar(select(StaffSession).where(StaffSession.user_id == cash_u.user_id))
        if sess is not None:
            sess.revoked_at = datetime.now(timezone.utc)
            db_session.commit()
            with pytest.raises(Exception):
                with tc.websocket_connect(f"/api/v1/ws/queue?hospital_id={hosp.hospital_id}&ws_ticket={ticket2}"):
                    pass


def test_phase7_0c_pg17_pharmacy_inventory_concurrency_matrix() -> None:
    pg_url = os.environ.get("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set; skipping PG17 Phase 7.0.C concurrency matrix")

    from app.models import InventoryReservation
    from app.services.inventory import (
        expire_stale_reservations,
        renew_reservation_for_pharmacy_order,
    )
    from app.services.inventory_ops import issue_batch_recall
    from datetime import datetime, timezone

    engine = create_engine(pg_url, pool_size=20, max_overflow=10, pool_pre_ping=True)
    SL = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()

    # 1. Last available stock (10 units) claimed by two pharmacists concurrently (each trying to reserve 8)
    with SL() as db:
        hosp = _seed_hospital(db)
        hosp_id = hosp.hospital_id
        admin_u, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"p70c-adm-{uuid4()}@example.com")
        pharm1, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.PHARMACIST.value, email=f"p70c-1-{uuid4()}@example.com")
        pharm2, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.PHARMACIST.value, email=f"p70c-2-{uuid4()}@example.com")
        inv_mgr, _, _ = _make_staff(db, hospital_id=hosp_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"p70c-im-{uuid4()}@example.com")
        cat, _, _, prod = _setup_inventory_product_and_stock(
            db,
            hospital_id=hosp_id,
            admin_id=admin_u.user_id,
            inv_id=inv_mgr.user_id,
            batches=[("C70-A", "10", 90)],
            barcode="08909999007099",
        )
        batch_a = db.scalar(select(InventoryBatch).where(InventoryBatch.hospital_id == hosp_id, InventoryBatch.batch_number == "C70-A"))
        assert batch_a is not None
        _, _, _, _, ord1, oi1 = _setup_approved_rx_order(db, hospital_id=hosp_id, catalog_id=cat.catalog_id, med_name="Amoxicillin 500mg", qty="8")
        _, _, _, _, ord2, oi2 = _setup_approved_rx_order(db, hospital_id=hosp_id, catalog_id=cat.catalog_id, med_name="Amoxicillin 500mg", qty="8")
        verify_pharmacy_patient(
            db, hospital_id=hosp_id, order_id=ord1.pharmacy_order_id, actor_user_id=pharm1.user_id, verification_method="mrn_and_dob"
        )
        verify_pharmacy_patient(
            db, hospital_id=hosp_id, order_id=ord2.pharmacy_order_id, actor_user_id=pharm2.user_id, verification_method="mrn_and_dob"
        )
        ord1_id, ord2_id = ord1.pharmacy_order_id, ord2.pharmacy_order_id
        oi1_id, oi2_id = oi1.pharmacy_order_item_id, oi2.pharmacy_order_item_id
        p1_id, p2_id = pharm1.user_id, pharm2.user_id
        batch_a_id = batch_a.batch_id
        admin_id = admin_u.user_id
        inv_mgr_id = inv_mgr.user_id
        cat_id = cat.catalog_id

    def _reserve_worker(oid: UUID, uid: UUID) -> str:
        with SL() as s:
            try:
                reserve_inventory_for_pharmacy_order(s, hospital_id=hosp_id, order_id=oid, actor_user_id=uid)
                return "reserved"
            except HTTPException as exc:
                return f"{exc.status_code}:{exc.detail.get('code') if isinstance(exc.detail, dict) else exc.detail}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        r_res = list(pool.map(lambda args: _reserve_worker(*args), [(ord1_id, p1_id), (ord2_id, p2_id)]))
    assert r_res.count("reserved") == 1
    assert any("409:" in r for r in r_res)

    # 2. Recall vs dispensing on the reserved order
    winner_oid = ord1_id if r_res[0] == "reserved" else ord2_id
    winner_uid = p1_id if r_res[0] == "reserved" else p2_id
    win_oi_id = oi1_id if r_res[0] == "reserved" else oi2_id
    with SL() as db:
        from app.models import PharmacyOrder
        prepare_pharmacy_order(
            db,
            hospital_id=hosp_id,
            order_id=winner_oid,
            actor_user_id=winner_uid,
            mark_ready=True,
            items=[{"pharmacy_order_item_id": str(win_oi_id), "preparing_quantity": "8", "preparation_verified": True}],
        )
        o_win = db.get(PharmacyOrder, winner_oid)
        assert o_win is not None
        win_ver = o_win.record_version

    def _recall_or_dispense(is_recall: bool) -> str:
        with SL() as s:
            try:
                if is_recall:
                    issue_batch_recall(
                        s,
                        hospital_id=hosp_id,
                        batch_id=batch_a_id,
                        actor_user_id=inv_mgr_id,
                        reason="QC recall",
                    )
                    return "recalled"
                dispense_medications_atomic(
                    s,
                    settings=settings,
                    hospital_id=hosp_id,
                    order_id=winner_oid,
                    actor_user_id=winner_uid,
                    idempotency_key=f"disp-{uuid4()}",
                    expected_record_version=win_ver,
                    verification_method="mrn_and_dob",
                    confirm_handover=True,
                    items=[
                        {
                            "pharmacy_order_item_id": str(win_oi_id),
                            "supplied_quantity": "8",
                            "quantity_unit": "tablets",
                            "batch_scans": [{"batch_number": "C70-A", "scanned_barcode": "010890999900709910C70-A"}],
                        }
                    ],
                )
                return "dispensed"
            except HTTPException as exc:
                return f"{exc.status_code}:{exc.detail.get('code') if isinstance(exc.detail, dict) else exc.detail}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        rd_res = list(pool.map(_recall_or_dispense, [True, False]))
    assert "recalled" in rd_res

    # 3. Reservation expiration vs renewal
    with SL() as db:
        hosp3 = _seed_hospital(db)
        hosp3_id = hosp3.hospital_id
        admin3, _, _ = _make_staff(db, hospital_id=hosp3_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"p70c-adm3-{uuid4()}@example.com")
        inv3, _, _ = _make_staff(db, hospital_id=hosp3_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"p70c-im3-{uuid4()}@example.com")
        p3, _, _ = _make_staff(db, hospital_id=hosp3_id, role=StaffRole.PHARMACIST.value, email=f"p70c-p3-{uuid4()}@example.com")
        cat3, _, _, _ = _setup_inventory_product_and_stock(
            db,
            hospital_id=hosp3_id,
            admin_id=admin3.user_id,
            inv_id=inv3.user_id,
            batches=[("C70-B", "20", 90)],
            barcode="08909999007098",
        )
        _, _, _, _, ord3, _ = _setup_approved_rx_order(db, hospital_id=hosp3_id, catalog_id=cat3.catalog_id, med_name="Paracetamol 650mg", qty="5")
        verify_pharmacy_patient(
            db, hospital_id=hosp3_id, order_id=ord3.pharmacy_order_id, actor_user_id=p3.user_id, verification_method="mrn_and_dob"
        )
        reserve_inventory_for_pharmacy_order(
            db, hospital_id=hosp3_id, order_id=ord3.pharmacy_order_id, actor_user_id=p3.user_id
        )
        res_hdr = db.scalar(
            select(InventoryReservation).where(
                InventoryReservation.hospital_id == hosp3_id,
                InventoryReservation.pharmacy_order_id == ord3.pharmacy_order_id,
            )
        )
        assert res_hdr is not None
        res_hdr.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
        ord3_id = ord3.pharmacy_order_id
        p3_id = p3.user_id

    def _expire_or_renew(is_expire: bool) -> str:
        with SL() as s:
            try:
                if is_expire:
                    expire_stale_reservations(s, hospital_id=hosp3_id)
                    return "expired"
                renew_reservation_for_pharmacy_order(s, hospital_id=hosp3_id, order_id=ord3_id, actor_user_id=p3_id)
                return "renewed"
            except HTTPException as exc:
                return f"{exc.status_code}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        er_res = list(pool.map(_expire_or_renew, [True, False]))
    assert "expired" in er_res

    engine.dispose()
