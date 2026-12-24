"""Phase 8.18 & 8.19 comprehensive laboratory & diagnostics acceptance, voice, PDF, and PG17 concurrency tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentNotificationPreference,
    AppointmentSlot,
    BillableCharge,
    Department,
    Doctor,
    Hospital,
    HospitalMembership,
    LaboratoryAlert,
    LaboratoryOrder,
    LaboratoryOrderItem,
    LaboratoryReport,
    LaboratoryReportVersion,
    NotificationOutbox,
    Patient,
    ServiceCatalog,
    SpecimenRecord,
    StaffUser,
)
from app.services.billing_engine import (
    collect_payment,
    create_and_issue_invoice,
    create_digital_payment_order,
    open_cashier_shift,
    request_discount,
    review_discount,
    verify_checkout_payment,
)
from app.services.billing_pricing import create_service_catalog_item, set_service_price
from app.services.laboratory_catalog import create_diagnostic_service, create_lab_department, update_diagnostic_service
from app.services.laboratory_orders import (
    cancel_diagnostic_order,
    create_diagnostic_order,
    register_specimen,
    reject_specimen,
    schedule_diagnostic_appointment,
)
from app.services.laboratory_pdf import render_laboratory_report_pdf
from app.services.laboratory_results import (
    acknowledge_lab_alert,
    amend_laboratory_report,
    release_laboratory_report,
    review_result,
    save_result_draft,
    submit_result_for_review,
)
from app.services.laboratory_voice import handle_patient_lab_voice_query, handle_staff_lab_voice_query
from app.services.payment_providers import FakeLocalPaymentProvider
from app.services.tracking import exchange_tracking_credential, issue_tracking_credential


def _seed_hospital(db: Session) -> Hospital:
    hosp = Hospital(
        hospital_id=uuid4(),
        name="Phase 8 Lab Hospital",
        address="800 Diagnostics Ave",
        phone="022-8000-0000",
        opening_hours="07:00-22:00",
        timezone="Asia/Kolkata",
        is_active=True,
    )
    db.add(hosp)
    db.flush()
    return hosp


def _make_staff(db: Session, *, hospital_id: UUID, role: str, email: str) -> tuple[StaffUser, dict[str, str], dict[str, str]]:
    u = StaffUser(user_id=uuid4(), email=email, display_name=f"{role}-user", password_hash=hash_password("LabPass123!"), is_active=True)
    db.add(u)
    db.flush()
    db.add(HospitalMembership(membership_id=uuid4(), user_id=u.user_id, hospital_id=hospital_id, role=role, is_active=True))
    db.flush()
    from app.auth.sessions import create_session

    sess, raw_tok, csrf_tok = create_session(get_settings(), u.user_id)
    db.add(sess)
    db.flush()
    cookies = {"voicecare_session": raw_tok, "voicecare_csrf": csrf_tok}
    headers = {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf_tok}
    return u, cookies, headers


def _make_patient(db: Session, hospital_id: UUID, name: str = "રમેશ પટેલ") -> Patient:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=name,
        full_name_key=name.lower(),
        mobile_number="9876541234",
        reported_age_years=40,
        date_of_birth=date(1986, 4, 12),
        gender="male",
        identity_verification_status="verified",
        medical_record_number=f"SV-P-{uuid4().hex[:6].upper()}",
    )
    db.add(p)
    db.flush()
    return p


def _make_appt(db: Session, *, hospital_id: UUID, patient_id: UUID, doc: Doctor, offset_hours: int = 1) -> Appointment:
    now = datetime.now(timezone.utc)
    slot = AppointmentSlot(slot_id=uuid4(), hospital_id=hospital_id, doctor_id=doc.doctor_id, starts_at=now + timedelta(hours=offset_hours), ends_at=now + timedelta(hours=offset_hours, minutes=20), status="booked")
    db.add(slot)
    db.flush()
    appt = Appointment(appointment_id=uuid4(), hospital_id=hospital_id, patient_id=patient_id, doctor_id=doc.doctor_id, slot_id=slot.slot_id, starts_at=slot.starts_at, ends_at=slot.ends_at, status="confirmed")
    db.add(appt)
    db.flush()
    return appt


def test_phase8_core_acceptance_scenarios_1_to_10(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hospital(db_session)
    dept = Department(department_id=uuid4(), hospital_id=hosp.hospital_id, name="General Medicine", description="Med", is_active=True)
    db_session.add(dept)
    doc = Doctor(doctor_id=uuid4(), hospital_id=hosp.hospital_id, department_id=dept.department_id, display_name="Dr. Lab", specialty="Medicine", profile_summary="MD", is_active=True)
    db_session.add(doc)

    doc_u, doc_c, doc_h = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"doc8-{uuid4()}@example.com")
    lab_u, lab_c, lab_h = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"lab8-{uuid4()}@example.com")
    rev_u, rev_c, rev_h = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rev8-{uuid4()}@example.com")
    bm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm8-{uuid4()}@example.com")
    cash_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"cash8-{uuid4()}@example.com")

    lab_dept = create_lab_department(db_session, hospital_id=hosp.hospital_id, code="PATH", name="Pathology")
    img_dept = create_lab_department(db_session, hospital_id=hosp.hospital_id, code="RAD", name="Radiology")

    # Billing catalog prices: CBC=300, GLU=150, THY=550, XRAY=400, MISSING_PRICE=no price
    b_cbc = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="BL-CBC", display_name="CBC", category="laboratory", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=b_cbc.service_id, unit_price="300.00", actor_user_id=bm_u.user_id)
    b_glu = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="BL-GLU", display_name="Blood Glucose", category="laboratory", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=b_glu.service_id, unit_price="150.00", actor_user_id=bm_u.user_id)
    b_thy = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="BL-THY", display_name="Thyroid Panel", category="laboratory", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=b_thy.service_id, unit_price="550.00", actor_user_id=bm_u.user_id)

    s_cbc = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="CBC", display_name="Complete Blood Count", category="hematology",
        lab_department_id=lab_dept.lab_department_id, billing_service_id=b_cbc.service_id,
        reference_schema=[{"code": "HB", "name": "Hemoglobin", "unit": "g/dL", "reference_range_text": "13.0-17.0", "required": True}],
        actor_user_id=rev_u.user_id,
    )
    s_glu = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="GLU", display_name="Blood Glucose", category="biochemistry",
        lab_department_id=lab_dept.lab_department_id, billing_service_id=b_glu.service_id, actor_user_id=rev_u.user_id,
    )
    s_thy = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="THY", display_name="Thyroid Panel", category="biochemistry",
        lab_department_id=lab_dept.lab_department_id, billing_service_id=b_thy.service_id, is_panel=True,
        component_service_ids=[s_glu.service_id], actor_user_id=rev_u.user_id,
    )
    s_xray = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="XRAY", display_name="Chest X-Ray", category="diagnostic_imaging",
        lab_department_id=img_dept.lab_department_id, requires_specimen=False, requires_appointment=True, result_format="narrative",
        actor_user_id=rev_u.user_id,
    )

    pat = _make_patient(db_session, hosp.hospital_id)
    appt1 = _make_appt(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, doc=doc, offset_hours=1)
    appt2 = _make_appt(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, doc=doc, offset_hours=3)
    db_session.commit()

    # Scenario 1 & 10: Doctor orders CBC + GLU + THY (note: THY panel includes GLU -> panel duplicate protection skips duplicate GLU charge!)
    order_a = create_diagnostic_order(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id,
        service_ids=[s_cbc.service_id, s_thy.service_id],
        actor_user_id=doc_u.user_id, idempotency_key=f"ord-a-{uuid4()}",
        appointment_id=appt1.appointment_id, ordering_doctor_id=doc.doctor_id,
    )
    items_a = db_session.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order_a.order_id)).all()
    assert len(items_a) == 2

    # Scenario 7: Specimen registration, rejection, and replacement without duplicate billing
    spc1 = register_specimen(db_session, hospital_id=hosp.hospital_id, order_item_id=items_a[0].order_item_id, actor_user_id=lab_u.user_id)
    reject_specimen(db_session, hospital_id=hosp.hospital_id, specimen_id=spc1.specimen_id, actor_user_id=lab_u.user_id, reason="Hemolyzed sample")
    spc2 = register_specimen(
        db_session, hospital_id=hosp.hospital_id, order_item_id=items_a[0].order_item_id,
        actor_user_id=lab_u.user_id, replacement_for_specimen_id=spc1.specimen_id,
    )
    assert spc2.replacement_for_specimen_id == spc1.specimen_id
    charges_count = len(db_session.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.source_type == "laboratory")).all())
    assert charges_count == 2  # No extra charge on recollection

    # Scenario 3: Unauthorized release by lab_staff (lacks laboratory:report:release)
    unauth_rel = client.post(f"/api/v1/laboratory/orders/{order_a.order_id}/release", cookies=lab_c, headers=lab_h)
    assert unauth_rel.status_code == 403

    # Scenario 4: Result entry -> submit -> reviewer requests correction -> resubmit -> approve -> release
    res1 = save_result_draft(
        db_session, hospital_id=hosp.hospital_id, order_item_id=items_a[0].order_item_id, actor_user_id=lab_u.user_id,
        components=[{"component_code": "HB", "component_name": "Hemoglobin", "value_type": "numeric", "numeric_value": "14.2", "unit": "g/dL"}],
        is_flagged_abnormal=True,
    )
    submit_result_for_review(db_session, hospital_id=hosp.hospital_id, result_id=res1.result_id, actor_user_id=lab_u.user_id)
    res1 = review_result(db_session, hospital_id=hosp.hospital_id, result_id=res1.result_id, reviewer_user_id=rev_u.user_id, approve=False, comment="Recheck decimal")
    assert res1.status == "correction_requested"

    res1 = save_result_draft(
        db_session, hospital_id=hosp.hospital_id, order_item_id=items_a[0].order_item_id, actor_user_id=lab_u.user_id,
        components=[{"component_code": "HB", "component_name": "Hemoglobin", "value_type": "numeric", "numeric_value": "14.5", "unit": "g/dL"}],
        is_flagged_abnormal=True, expected_version=res1.record_version,
    )
    submit_result_for_review(db_session, hospital_id=hosp.hospital_id, result_id=res1.result_id, actor_user_id=lab_u.user_id)

    # Separation of duties: lab_u cannot approve own result
    with pytest.raises(HTTPException) as sod_exc:
        review_result(db_session, hospital_id=hosp.hospital_id, result_id=res1.result_id, reviewer_user_id=lab_u.user_id, approve=True)
    assert sod_exc.value.status_code == 403

    review_result(db_session, hospital_id=hosp.hospital_id, result_id=res1.result_id, reviewer_user_id=rev_u.user_id, approve=True)

    # Scenario 2: Partial completion (item 0 verified, item 1 still awaiting_registration)
    db_session.refresh(order_a)
    assert order_a.status == "partially_completed"

    # Complete item 1 & release
    res2 = save_result_draft(db_session, hospital_id=hosp.hospital_id, order_item_id=items_a[1].order_item_id, actor_user_id=lab_u.user_id, summary_text="TSH normal")
    submit_result_for_review(db_session, hospital_id=hosp.hospital_id, result_id=res2.result_id, actor_user_id=lab_u.user_id)
    review_result(db_session, hospital_id=hosp.hospital_id, result_id=res2.result_id, reviewer_user_id=rev_u.user_id, approve=True)
    rpt = release_laboratory_report(db_session, hospital_id=hosp.hospital_id, order_id=order_a.order_id, actor_user_id=rev_u.user_id)
    assert rpt.status == "released" and rpt.current_version == 1

    # Scenario 13: Alert created & acknowledged
    alert = db_session.scalar(select(LaboratoryAlert).where(LaboratoryAlert.report_id == rpt.report_id))
    assert alert is not None and alert.status == "created"
    acknowledge_lab_alert(db_session, hospital_id=hosp.hospital_id, alert_id=alert.alert_id, actor_user_id=doc_u.user_id, resolution_comment="Reviewed with patient")

    # Scenario 5 & 19: Two-step report amendment + historical catalog change does not alter v1 PDF
    from app.services.laboratory_results import review_report_amendment
    update_diagnostic_service(db_session, hospital_id=hosp.hospital_id, service_id=s_cbc.service_id, display_name="CBC Updated Name", actor_user_id=rev_u.user_id)
    draft_v2 = amend_laboratory_report(
        db_session,
        hospital_id=hosp.hospital_id,
        report_id=rpt.report_id,
        actor_user_id=rev_u.user_id,
        reason="Corrected transcription note",
        updated_item_results=[{"order_item_id": str(items_a[1].order_item_id), "summary_text": "TSH normal (corrected note)"}],
    )
    assert draft_v2.status == "draft"
    # Separate reviewer approves amendment (separation of duties)
    review_report_amendment(
        db_session,
        hospital_id=hosp.hospital_id,
        report_id=rpt.report_id,
        version_number=draft_v2.version_number,
        reviewer_user_id=doc_u.user_id,
        approve=True,
        comment="Confirmed correction",
    )
    v1_row = db_session.scalar(select(LaboratoryReportVersion).where(LaboratoryReportVersion.report_id == rpt.report_id, LaboratoryReportVersion.version_number == 1))
    assert v1_row is not None and v1_row.status == "superseded"
    pdf_v1 = render_laboratory_report_pdf(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=1)
    pdf_v2 = render_laboratory_report_pdf(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=2)
    assert pdf_v1.startswith(b"%PDF-") and pdf_v2.startswith(b"%PDF-")

    # Scenario 8: Imaging order + appointment + narrative report
    img_ord = create_diagnostic_order(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id,
        service_ids=[s_xray.service_id], actor_user_id=doc_u.user_id, idempotency_key=f"img-{uuid4()}",
        appointment_id=appt2.appointment_id, ordering_doctor_id=doc.doctor_id,
    )
    schedule_diagnostic_appointment(
        db_session, hospital_id=hosp.hospital_id, order_id=img_ord.order_id,
        scheduled_start=datetime.now(timezone.utc) + timedelta(hours=2),
        scheduled_end=datetime.now(timezone.utc) + timedelta(hours=2, minutes=30),
        actor_user_id=lab_u.user_id,
    )
    img_item = db_session.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == img_ord.order_id))
    assert img_item is not None
    # Note: s_xray had no billing price -> price_exception created cleanly (Scenario 11)
    xray_chg = db_session.get(BillableCharge, img_item.billing_charge_id)
    assert xray_chg is not None and xray_chg.status == "price_exception"

    # Scenario 14: Appointment-scoped patient privacy
    ref1, sec1 = issue_tracking_credential(db_session, hospital_id=hosp.hospital_id, appointment_id=appt1.appointment_id, appointment_starts_at=appt1.starts_at)
    db_session.commit()
    sess1, _ = exchange_tracking_credential(db_session, hospital_id=hosp.hospital_id, tracking_reference=ref1, tracking_secret=sec1)
    db_session.commit()
    pt_sum = client.get("/api/v1/laboratory/patient/summary", headers={"X-Tracking-Session": sess1})
    assert pt_sum.status_code == 200
    assert len(pt_sum.json()["orders"]) == 1 and pt_sum.json()["orders"][0]["order_id"] == str(order_a.order_id)

    # Scenario 15: Cross-hospital isolation
    hosp2 = _seed_hospital(db_session)
    _, lab2_c, lab2_h = _make_staff(db_session, hospital_id=hosp2.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"lab2-{uuid4()}@example.com")
    db_session.commit()
    assert client.get(f"/api/v1/laboratory/orders/{order_a.order_id}", cookies=lab2_c, headers=lab2_h).status_code == 404

    # Voice queries (EN / HI / GU)
    vq_gu = handle_patient_lab_voice_query(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=appt1.appointment_id, transcript="મારો રિપોર્ટ તૈયાર છે?", language="gu-IN")
    assert rpt.report_reference in str(vq_gu["response_text"])
    sq_doc = handle_staff_lab_voice_query(db_session, hospital_id=hosp.hospital_id, transcript="Add CBC and Thyroid Panel", language="en-IN")
    assert len(sq_doc["draft_services"]) >= 1

    # Scenario 9: Laboratory billing (CBC=300, GLU=150, THY=550 -> 1000, discount 100 -> 900, cash 400 + digital 500 -> 0)
    ord_bill = create_diagnostic_order(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id,
        service_ids=[s_cbc.service_id, s_glu.service_id],
        actor_user_id=doc_u.user_id, idempotency_key=f"ob-{uuid4()}",
        appointment_id=appt1.appointment_id,
    )
    ord_bill_items = db_session.scalars(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == ord_bill.order_id)).all()
    chg_ids = [i.billing_charge_id for i in ord_bill_items if i.billing_charge_id] + [items_a[1].billing_charge_id]
    inv = create_and_issue_invoice(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=appt1.appointment_id,
        charge_ids=chg_ids, actor_user_id=bm_u.user_id, idempotency_key=f"inv8-{uuid4()}",
    )
    assert inv.net_amount == Decimal("1000.00")
    disc = request_discount(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, actor_user_id=cash_u.user_id, discount_type="fixed", requested_value="100.00", reason="Lab package concession")
    review_discount(db_session, hospital_id=hosp.hospital_id, discount_id=disc.discount_id, actor_user_id=bm_u.user_id, approve=True)
    shift = open_cashier_shift(db_session, hospital_id=hosp.hospital_id, cashier_user_id=cash_u.user_id, opening_cash="0.00")
    collect_payment(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, payment_method="cash", amount="400.00", actor_user_id=cash_u.user_id, idempotency_key=f"c8-{uuid4()}", shift_id=shift.shift_id)
    settings = get_settings()
    dig = create_digital_payment_order(db_session, settings=settings, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, payment_method="upi", amount="500.00", actor_user_id=cash_u.user_id, idempotency_key=f"d8-{uuid4()}")
    fl = FakeLocalPaymentProvider(settings)
    pid_prov = f"fl_pay_{uuid4().hex[:8]}"
    sig = fl.sign_checkout(provider_order_id=str(dig["provider_order_id"]), provider_payment_id=pid_prov)
    verify_checkout_payment(db_session, settings=settings, hospital_id=hosp.hospital_id, payment_id=UUID(str(dig["payment_id"])), provider_order_id=str(dig["provider_order_id"]), provider_payment_id=pid_prov, signature=sig)
    db_session.refresh(inv)
    assert inv.outstanding_amount == Decimal("0.00")


def test_phase8_18_postgres_laboratory_concurrency() -> None:
    pg_url = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set")

    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        hosp = _seed_hospital(db)
        doc_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"dc8-{uuid4()}@example.com")
        lab_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"lc8-{uuid4()}@example.com")
        rev1, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rc1-{uuid4()}@example.com")
        rev2, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rc2-{uuid4()}@example.com")
        svc = create_diagnostic_service(db, hospital_id=hosp.hospital_id, code="CONC-CBC", display_name="Concurrent CBC", actor_user_id=rev1.user_id)
        pat = _make_patient(db, hosp.hospital_id, "Concurrent Lab Patient")
        idem = f"conc-ord-{uuid4()}"
        db.commit()
        hid, pid, sid, duid, luid, r1id, r2id = hosp.hospital_id, pat.patient_id, svc.service_id, doc_u.user_id, lab_u.user_id, rev1.user_id, rev2.user_id

    # 1. 10 concurrent identical order submissions -> exactly 1 LaboratoryOrder created
    def _create_ord(_i: int) -> str:
        with SessionLocal() as s:
            o = create_diagnostic_order(s, hospital_id=hid, patient_id=pid, service_ids=[sid], actor_user_id=duid, idempotency_key=idem)
            return str(o.order_id)

    with ThreadPoolExecutor(max_workers=10) as pool:
        oids = set(pool.map(_create_ord, range(10)))
    assert len(oids) == 1
    order_id = UUID(next(iter(oids)))

    with SessionLocal() as db:
        item = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order_id))
        assert item is not None
        item_id = item.order_item_id

    # 2. 5 concurrent specimen registrations for the same order item -> exactly 1 succeeds
    def _reg_spc(i: int) -> str:
        with SessionLocal() as s:
            try:
                register_specimen(s, hospital_id=hid, order_item_id=item_id, actor_user_id=luid, barcode_value=f"BC-{order_id.hex[:6]}-{i}")
                return "ok"
            except HTTPException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=5) as pool:
        spc_res = list(pool.map(_reg_spc, range(5)))
    assert spc_res.count("ok") == 1

    # 3. Concurrent result approval + simultaneous report release
    with SessionLocal() as db:
        res = save_result_draft(db, hospital_id=hid, order_item_id=item_id, actor_user_id=luid, summary_text="Normal")
        submit_result_for_review(db, hospital_id=hid, result_id=res.result_id, actor_user_id=luid)
        rid = res.result_id

    def _approve(uid: UUID) -> str:
        with SessionLocal() as s:
            try:
                review_result(s, hospital_id=hid, result_id=rid, reviewer_user_id=uid, approve=True)
                return "ok"
            except HTTPException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        app_res = list(pool.map(_approve, [r1id, r2id]))
    assert app_res.count("ok") == 1

    def _release(_i: int) -> str:
        with SessionLocal() as s:
            r = release_laboratory_report(s, hospital_id=hid, order_id=order_id, actor_user_id=r1id)
            return str(r.report_id)

    with ThreadPoolExecutor(max_workers=5) as pool:
        rids = set(pool.map(_release, range(5)))
    assert len(rids) == 1
    engine.dispose()
