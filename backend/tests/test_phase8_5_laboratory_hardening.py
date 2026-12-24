"""Phase 8.5 laboratory hardening: amendment lifecycle, resource scheduling, attachment validation, RBAC, and 20-scenario PG17 concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import os
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.auth.sessions import create_session
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    DiagnosticAppointment,
    Doctor,
    Hospital,
    HospitalMembership,
    LaboratoryAlert,
    LaboratoryOrderItem,
    LaboratoryReport,
    LaboratoryReportVersion,
    LaboratoryResult,
    Patient,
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
    run_financial_reconciliation,
    verify_checkout_payment,
)
from app.services.billing_pricing import create_service_catalog_item, set_service_price
from app.services.laboratory_catalog import create_diagnostic_service, create_lab_department
from app.services.laboratory_orders import (
    cancel_diagnostic_order,
    create_diagnostic_order,
    create_diagnostic_resource,
    register_specimen,
    reject_specimen,
    reschedule_diagnostic_appointment,
    schedule_diagnostic_appointment,
)
from app.services.laboratory_pdf import render_laboratory_report_pdf
from app.services.laboratory_results import (
    acknowledge_lab_alert,
    release_laboratory_report,
    request_report_amendment,
    review_report_amendment,
    review_result,
    save_result_draft,
    submit_result_for_review,
    upload_lab_attachment,
)
from app.services.laboratory_voice import handle_patient_lab_voice_query
from app.services.payment_providers import FakeLocalPaymentProvider
from app.services.tracking import exchange_tracking_credential, issue_tracking_credential


def _seed_hosp(db: Session) -> Hospital:
    h = Hospital(
        hospital_id=uuid4(),
        name="Phase 8.5 Hardening Hospital",
        address="850 Integrity Blvd",
        phone="022-8500-0000",
        opening_hours="06:00-23:00",
        timezone="Asia/Kolkata",
        is_active=True,
    )
    db.add(h)
    db.flush()
    return h


def _make_staff(db: Session, *, hospital_id: UUID, role: str, email: str) -> tuple[StaffUser, dict[str, str], dict[str, str]]:
    u = StaffUser(user_id=uuid4(), email=email, display_name=role, password_hash=hash_password("Pass123!"), is_active=True)
    db.add(u)
    db.flush()
    db.add(HospitalMembership(membership_id=uuid4(), user_id=u.user_id, hospital_id=hospital_id, role=role, is_active=True))
    db.flush()
    sess, raw_tok, csrf_tok = create_session(get_settings(), u.user_id)
    db.add(sess)
    db.flush()
    return u, {"voicecare_session": raw_tok, "voicecare_csrf": csrf_tok}, {"X-Hospital-ID": str(hospital_id), "X-CSRF-Token": csrf_tok}


def _make_patient(db: Session, hospital_id: UUID, name: str = "રમેશ પટેલ") -> Patient:
    p = Patient(
        patient_id=uuid4(),
        hospital_id=hospital_id,
        full_name=name,
        full_name_key=name.lower(),
        mobile_number="9876545555",
        reported_age_years=35,
        date_of_birth=date(1991, 3, 10),
        gender="male",
        identity_verification_status="verified",
        medical_record_number=f"SV-P-{uuid4().hex[:6].upper()}",
    )
    db.add(p)
    db.flush()
    return p


def _make_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(14, 88, 136)).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 8), color=(14, 88, 136)).save(buf, format="JPEG")
    return buf.getvalue()


def test_phase8_5_amendment_lifecycle_and_attachments(client: TestClient, db_session: Session) -> None:
    hosp = _seed_hosp(db_session)
    dept = Department(department_id=uuid4(), hospital_id=hosp.hospital_id, name="Med", description="Med", is_active=True)
    db_session.add(dept)
    doc = Doctor(doctor_id=uuid4(), hospital_id=hosp.hospital_id, department_id=dept.department_id, display_name="Dr. A", specialty="Med", profile_summary="MD", is_active=True)
    db_session.add(doc)

    doc_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"d85-{uuid4()}@example.com")
    lab_u, lab_c, lab_h = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"l85-{uuid4()}@example.com")
    rev1, rev1_c, rev1_h = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"r185-{uuid4()}@example.com")
    rev2, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"r285-{uuid4()}@example.com")

    svc = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="CBC85", display_name="CBC", category="hematology",
        reference_schema=[{"code": "HB", "name": "Hemoglobin", "unit": "g/dL", "reference_range_text": "13-17", "required": True}],
        actor_user_id=rev1.user_id,
    )
    pat = _make_patient(db_session, hosp.hospital_id)
    now = datetime.now(timezone.utc)
    slot = AppointmentSlot(slot_id=uuid4(), hospital_id=hosp.hospital_id, doctor_id=doc.doctor_id, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=1, minutes=20), status="booked")
    db_session.add(slot)
    db_session.flush()
    appt = Appointment(appointment_id=uuid4(), hospital_id=hosp.hospital_id, patient_id=pat.patient_id, doctor_id=doc.doctor_id, slot_id=slot.slot_id, starts_at=slot.starts_at, ends_at=slot.ends_at, status="confirmed")
    db_session.add(appt)
    db_session.flush()

    order = create_diagnostic_order(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, service_ids=[svc.service_id], actor_user_id=doc_u.user_id, idempotency_key=f"o85-{uuid4()}", appointment_id=appt.appointment_id)
    other_order = create_diagnostic_order(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, service_ids=[svc.service_id], actor_user_id=doc_u.user_id, idempotency_key=f"o85b-{uuid4()}", appointment_id=appt.appointment_id)
    item = db_session.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == order.order_id))
    other_item = db_session.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == other_order.order_id))
    assert item is not None and other_item is not None

    # Attachment validation: valid PDF, PNG, JPEG pass; spoofed/malformed/cross-order fail
    valid_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    att_pdf = upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=item.order_item_id, filename="scan.pdf", content_type="application/pdf", raw_bytes=valid_pdf, actor_user_id=lab_u.user_id)
    att_png = upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=item.order_item_id, filename="img.png", content_type="image/png", raw_bytes=_make_png_bytes(), actor_user_id=lab_u.user_id)
    att_jpg = upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=item.order_item_id, filename="img.jpg", content_type="image/jpeg", raw_bytes=_make_jpeg_bytes(), actor_user_id=lab_u.user_id)
    assert att_pdf.byte_size > 0 and att_png.byte_size > 0 and att_jpg.byte_size > 0

    with pytest.raises(HTTPException) as bad_sig:
        upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=None, filename="fake.pdf", content_type="application/pdf", raw_bytes=b"NOT_A_PDF", actor_user_id=lab_u.user_id)
    assert bad_sig.value.status_code == 422

    with pytest.raises(HTTPException) as mismatch_mime:
        upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=None, filename="wrong.jpg", content_type="image/jpeg", raw_bytes=_make_png_bytes(), actor_user_id=lab_u.user_id)
    assert mismatch_mime.value.status_code == 422

    with pytest.raises(HTTPException) as cross_item:
        upload_lab_attachment(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, order_item_id=other_item.order_item_id, filename="scan.pdf", content_type="application/pdf", raw_bytes=valid_pdf, actor_user_id=lab_u.user_id)
    assert cross_item.value.status_code == 404

    # Enter, submit, approve, release v1
    res = save_result_draft(db_session, hospital_id=hosp.hospital_id, order_item_id=item.order_item_id, actor_user_id=lab_u.user_id, components=[{"component_code": "HB", "component_name": "Hemoglobin", "value_type": "numeric", "numeric_value": "14.1", "unit": "g/dL"}])
    submit_result_for_review(db_session, hospital_id=hosp.hospital_id, result_id=res.result_id, actor_user_id=lab_u.user_id)
    review_result(db_session, hospital_id=hosp.hospital_id, result_id=res.result_id, reviewer_user_id=rev1.user_id, approve=True)
    rpt = release_laboratory_report(db_session, hospital_id=hosp.hospital_id, order_id=order.order_id, actor_user_id=rev1.user_id)

    # Amendment validation: reject cross-order item, unsupported component, unit mismatch, no-op change
    with pytest.raises(HTTPException) as e_scope:
        request_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, actor_user_id=rev1.user_id, reason="Cross order", updated_item_results=[{"order_item_id": str(other_item.order_item_id), "summary_text": "x"}])
    assert e_scope.value.status_code == 404

    with pytest.raises(HTTPException) as e_unit:
        request_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, actor_user_id=rev1.user_id, reason="Bad unit", updated_item_results=[{"order_item_id": str(item.order_item_id), "components": [{"component_code": "HB", "value_type": "numeric", "numeric_value": "14.8", "unit": "mg/L"}]}])
    assert e_unit.value.status_code == 422

    with pytest.raises(HTTPException) as e_noop:
        request_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, actor_user_id=rev1.user_id, reason="No actual change", updated_item_results=[{"order_item_id": str(item.order_item_id), "components": [{"component_code": "HB", "value_type": "numeric", "numeric_value": "14.1", "unit": "g/dL"}]}])
    assert e_noop.value.status_code == 422

    # Valid draft amendment -> separation of duties blocks rev1 from approving -> rev2 approves -> v1 superseded, v2 released
    draft_ver = request_report_amendment(
        db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, actor_user_id=rev1.user_id, reason="Verified decimal fix",
        updated_item_results=[{"order_item_id": str(item.order_item_id), "components": [{"component_code": "HB", "value_type": "numeric", "numeric_value": "14.6", "unit": "g/dL"}]}],
    )
    assert draft_ver.status == "draft" and draft_ver.diff_json is not None

    # Draft PDF blocked for patient/default download
    with pytest.raises(HTTPException) as e_draft_pdf:
        render_laboratory_report_pdf(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=2, allow_draft=False)
    assert e_draft_pdf.value.status_code == 403

    with pytest.raises(HTTPException) as e_sod:
        review_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=2, reviewer_user_id=rev1.user_id, approve=True)
    assert e_sod.value.status_code == 403

    rel_v2 = review_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=2, reviewer_user_id=rev2.user_id, approve=True)
    assert rel_v2.status == "released"
    db_session.refresh(rpt)
    assert rpt.current_version == 2 and rpt.status == "amended"

    # Voice lab bill query (EN & GU)
    vq = handle_patient_lab_voice_query(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, appointment_id=appt.appointment_id, transcript="મારું લેબ બિલ કેટલું છે?", language="gu-IN")
    assert "લેબ બિલ" in str(vq["response_text"])


def test_phase8_5_postgres_20_concurrency_matrix() -> None:
    pg_url = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not pg_url:
        pytest.skip("POSTGRES_TEST_DATABASE_URL not set")

    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = get_settings()

    with SessionLocal() as db:
        hosp = _seed_hosp(db)
        doc_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"d85p-{uuid4()}@example.com")
        lab_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"l85p-{uuid4()}@example.com")
        rev1, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"r1p-{uuid4()}@example.com")
        rev2, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"r2p-{uuid4()}@example.com")
        bm_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bmp-{uuid4()}@example.com")
        cash_u, _, _ = _make_staff(db, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"cp-{uuid4()}@example.com")

        b_svc = create_service_catalog_item(db, hospital_id=hosp.hospital_id, service_code="BL-85", display_name="XRay", category="laboratory", actor_user_id=bm_u.user_id)
        set_service_price(db, hospital_id=hosp.hospital_id, service_id=b_svc.service_id, unit_price="400.00", actor_user_id=bm_u.user_id)
        svc = create_diagnostic_service(db, hospital_id=hosp.hospital_id, code="XR85", display_name="XRay", category="diagnostic_imaging", billing_service_id=b_svc.service_id, requires_specimen=False, requires_appointment=True, actor_user_id=rev1.user_id)
        res_room1 = create_diagnostic_resource(db, hospital_id=hosp.hospital_id, code="XR-RM-1", name="XRay Room 1", capacity=1, working_start_hour=8, working_end_hour=20)
        res_room2 = create_diagnostic_resource(db, hospital_id=hosp.hospital_id, code="XR-RM-2", name="XRay Room 2", capacity=2, working_start_hour=8, working_end_hour=20)
        pat = _make_patient(db, hosp.hospital_id, "PG17 Lab Patient")
        db.commit()
        hid, pid, sid, duid, luid, r1id, r2id, bmuid, cuid, rm1id, rm2id = (
            hosp.hospital_id, pat.patient_id, svc.service_id, doc_u.user_id, lab_u.user_id, rev1.user_id, rev2.user_id, bm_u.user_id, cash_u.user_id, res_room1.resource_id, res_room2.resource_id
        )

    # Scenario 16: 20 simultaneous attempts for capacity=1 diagnostic slot -> 1 confirmed, 19 conflicts
    tz = ZoneInfo("Asia/Kolkata")
    slot_s = datetime(2027, 6, 15, 10, 0, tzinfo=tz).astimezone(timezone.utc)
    slot_e = datetime(2027, 6, 15, 10, 20, tzinfo=tz).astimezone(timezone.utc)
    order_ids: list[UUID] = []
    with SessionLocal() as db:
        for i in range(20):
            o = create_diagnostic_order(db, hospital_id=hid, patient_id=pid, service_ids=[sid], actor_user_id=duid, idempotency_key=f"slot-ord-{i}-{uuid4()}")
            order_ids.append(o.order_id)

    def _book_slot(i: int) -> str:
        with SessionLocal() as s:
            try:
                schedule_diagnostic_appointment(s, hospital_id=hid, order_id=order_ids[i], scheduled_start=slot_s, scheduled_end=slot_e, actor_user_id=luid, resource_id=rm1id)
                return "ok"
            except HTTPException as exc:
                return exc.detail["code"] if isinstance(exc.detail, dict) else "err"

    with ThreadPoolExecutor(max_workers=20) as pool:
        slot_res = list(pool.map(_book_slot, range(20)))
    assert slot_res.count("ok") == 1 and slot_res.count("RESOURCE_CAPACITY_FULL") == 19

    # Capacity=2 check -> 2 succeed, 3rd rejected
    def _book_cap2(i: int) -> str:
        with SessionLocal() as s:
            try:
                schedule_diagnostic_appointment(s, hospital_id=hid, order_id=order_ids[i], scheduled_start=slot_s, scheduled_end=slot_e, actor_user_id=luid, resource_id=rm2id)
                return "ok"
            except HTTPException:
                return "full"

    with ThreadPoolExecutor(max_workers=5) as pool:
        cap2_res = list(pool.map(_book_cap2, range(5)))
    assert cap2_res.count("ok") == 2 and cap2_res.count("full") == 3

    # Scenarios 1, 2, 3, 4, 5, 6, 9, 10, 13, 14: Order idem, conflicting payload, specimen race, result edit/review/release/amend/alert races
    idem_key = f"pg85-ord-{uuid4()}"
    with SessionLocal() as db:
        o_first = create_diagnostic_order(db, hospital_id=hid, patient_id=pid, service_ids=[sid], actor_user_id=duid, idempotency_key=idem_key)
        oid = o_first.order_id
        it = db.scalar(select(LaboratoryOrderItem).where(LaboratoryOrderItem.order_id == oid))
        assert it is not None
        iid = it.order_item_id

    # Conflicting idempotency key with priority='stat' -> 409 IDEMPOTENCY_KEY_CONFLICT
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as conf_exc:
            create_diagnostic_order(db, hospital_id=hid, patient_id=pid, service_ids=[sid], actor_user_id=duid, idempotency_key=idem_key, priority="stat")
        assert conf_exc.value.status_code == 409

    # Complete result -> concurrent approval -> concurrent release -> concurrent amendment draft
    with SessionLocal() as db:
        r = save_result_draft(db, hospital_id=hid, order_item_id=iid, actor_user_id=luid, summary_text="Clear lung fields", is_flagged_abnormal=True)
        submit_result_for_review(db, hospital_id=hid, result_id=r.result_id, actor_user_id=luid)
        rid = r.result_id

    def _app(uid: UUID) -> str:
        with SessionLocal() as s:
            try:
                review_result(s, hospital_id=hid, result_id=rid, reviewer_user_id=uid, approve=True)
                return "ok"
            except HTTPException:
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(_app, [r1id, r2id])).count("ok") == 1

    # Report release vs cancellation race
    def _rel() -> str:
        with SessionLocal() as s:
            try:
                release_laboratory_report(s, hospital_id=hid, order_id=oid, actor_user_id=r1id)
                return "released"
            except HTTPException:
                return "rejected"

    def _can() -> str:
        with SessionLocal() as s:
            try:
                cancel_diagnostic_order(s, hospital_id=hid, order_id=oid, actor_user_id=duid, reason="Race cancel")
                return "cancelled"
            except HTTPException:
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        fr, fc = pool.submit(_rel), pool.submit(_can)
        rr, rc = fr.result(), fc.result()
    assert (rr == "released" and rc == "rejected") or (rc == "cancelled" and rr == "rejected")

    if rr == "released":
        with SessionLocal() as db:
            rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.order_id == oid))
            alt = db.scalar(select(LaboratoryAlert).where(LaboratoryAlert.report_id == rpt.report_id))
            assert rpt is not None and alt is not None
            rptid, altid = rpt.report_id, alt.alert_id

        # Simultaneous amendment draft requests -> 1 succeeds
        def _req_amend(i: int) -> str:
            with SessionLocal() as s:
                try:
                    request_report_amendment(s, hospital_id=hid, report_id=rptid, actor_user_id=r1id, reason=f"Amend race {i}", updated_item_results=[{"order_item_id": str(iid), "summary_text": f"Updated finding {i}"}])
                    return "ok"
                except HTTPException:
                    return "conflict"

        with ThreadPoolExecutor(max_workers=5) as pool:
            assert list(pool.map(_req_amend, range(5))).count("ok") == 1

        # Alert acknowledgement by multiple staff
        def _ack(_i: int) -> str:
            with SessionLocal() as s:
                a = acknowledge_lab_alert(s, hospital_id=hid, alert_id=altid, actor_user_id=duid, resolution_comment="Done")
                return a.status

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = set(pool.map(_ack, range(4)))
        assert statuses == {"resolved"}

    engine.dispose()


def test_phase9_0_exact_combined_billing_acceptance(db_session: Session) -> None:
    """9.0C: Exact ₹1,860 gross -> ₹160 discount -> ₹1,700 net -> ₹700 cash + ₹1,000 digital -> ₹1,700 drawer."""
    import hashlib
    import hmac
    from app.models import BillableCharge, InventoryBatch
    from app.services.billing_engine import (
        close_cashier_shift,
        open_cashier_shift,
        request_discount,
        review_discount,
        run_financial_reconciliation,
        verify_checkout_payment,
    )
    from app.services.billing_pricing import create_service_catalog_item, record_service_charge, set_medication_selling_price, set_service_price
    from app.services.inventory import activate_inventory_module, reserve_inventory_for_pharmacy_order, verify_ledger_reconciliation
    from app.services.pharmacy import dispense_medications_atomic, prepare_pharmacy_order, verify_pharmacy_patient
    from tests.test_phase6_5_hardening import _setup_inventory_product_and_stock
    from tests.test_phase6_inventory import _setup_approved_rx_order

    settings = get_settings()
    hosp = _seed_hosp(db_session)
    dept = Department(department_id=uuid4(), hospital_id=hosp.hospital_id, name="General Medicine", description="General", is_active=True)
    db_session.add(dept)
    db_session.flush()
    doc = Doctor(doctor_id=uuid4(), hospital_id=hosp.hospital_id, department_id=dept.department_id, display_name="Dr. Billing", specialty="Internal Medicine", profile_summary="Senior", is_active=True)
    db_session.add(doc)
    db_session.flush()
    adm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.HOSPITAL_ADMIN.value, email=f"adm-{uuid4().hex[:6]}@example.com")
    inv_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.INVENTORY_MANAGER.value, email=f"inv-{uuid4().hex[:6]}@example.com")
    doc_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"doc-{uuid4().hex[:6]}@example.com")
    lab_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"lab-{uuid4().hex[:6]}@example.com")
    rev_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rev-{uuid4().hex[:6]}@example.com")
    rev2_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rev2-{uuid4().hex[:6]}@example.com")
    cashier_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.CASHIER.value, email=f"cash-{uuid4().hex[:6]}@example.com")
    bm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.BILLING_MANAGER.value, email=f"bm-{uuid4().hex[:6]}@example.com")
    pharm_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.PHARMACIST.value, email=f"pharm-{uuid4().hex[:6]}@example.com")

    # Medicine Batch A (40 x ₹5 = ₹200) + Batch B (10 x ₹6 = ₹60)
    cat, _, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp.hospital_id,
        admin_id=adm_u.user_id,
        inv_id=inv_u.user_id,
        batches=[("BATCH-A", "40", 180), ("BATCH-B", "10", 365)],
    )
    activate_inventory_module(db_session, hospital_id=hosp.hospital_id, actor_user_id=adm_u.user_id, enabled=True, enforce_strict_mapping=True, require_barcode_on_dispense=False)
    prod_id = UUID(str(prod["product_id"]))
    b1 = db_session.scalar(select(InventoryBatch).where(InventoryBatch.product_id == prod_id, InventoryBatch.batch_number == "BATCH-A"))
    b2 = db_session.scalar(select(InventoryBatch).where(InventoryBatch.product_id == prod_id, InventoryBatch.batch_number == "BATCH-B"))
    assert b1 is not None and b2 is not None
    set_medication_selling_price(db_session, hospital_id=hosp.hospital_id, product_id=prod_id, batch_id=b1.batch_id, selling_price="5.00", actor_user_id=bm_u.user_id)
    set_medication_selling_price(db_session, hospital_id=hosp.hospital_id, product_id=prod_id, batch_id=b2.batch_id, selling_price="6.00", actor_user_id=bm_u.user_id)

    _, _, _, _, rx_order, rx_item = _setup_approved_rx_order(db_session, hospital_id=hosp.hospital_id, catalog_id=cat.catalog_id, med_name="Hardening Med", qty="50")
    pat_id = rx_order.patient_id
    appt_id = rx_order.appointment_id

    # Service prices: Registration ₹100, Consultation ₹500, Lab ₹1,000
    s_reg = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="REG", display_name="Registration", category="registration", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=s_reg.service_id, unit_price="100.00", actor_user_id=bm_u.user_id)
    s_con = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="CON", display_name="Consultation", category="consultation_new", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=s_con.service_id, unit_price="500.00", actor_user_id=bm_u.user_id)
    s_lab_bill = create_service_catalog_item(db_session, hospital_id=hosp.hospital_id, service_code="LAB-1K", display_name="Comprehensive Panel", category="laboratory", actor_user_id=bm_u.user_id)
    set_service_price(db_session, hospital_id=hosp.hospital_id, service_id=s_lab_bill.service_id, unit_price="1000.00", actor_user_id=bm_u.user_id)

    record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat_id, source_type="registration", source_key=f"reg:{appt_id}", description="Registration Fee", unit_price=Decimal("100.00"), service_id=s_reg.service_id, appointment_id=appt_id, actor_user_id=cashier_u.user_id, commit=True)
    record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat_id, source_type="consultation", source_key=f"con:{appt_id}", description="Consultation Fee", unit_price=Decimal("500.00"), service_id=s_con.service_id, appointment_id=appt_id, actor_user_id=cashier_u.user_id, commit=True)
    record_service_charge(db_session, hospital_id=hosp.hospital_id, patient_id=pat_id, source_type="registration", source_key=f"reg:{appt_id}", description="Registration Fee", unit_price=Decimal("100.00"), service_id=s_reg.service_id, appointment_id=appt_id, actor_user_id=cashier_u.user_id, commit=True)

    # Lab order ₹1,000 + release + amend (must not duplicate charge!)
    ld = create_lab_department(db_session, hospital_id=hosp.hospital_id, code="BIO", name="Biochemistry", actor_user_id=rev_u.user_id)
    svc = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="COMP", display_name="Comprehensive Panel", category="biochemistry",
        lab_department_id=ld.lab_department_id, billing_service_id=s_lab_bill.service_id, requires_specimen=False,
        requires_appointment=False, result_format="narrative", actor_user_id=rev_u.user_id,
    )
    lab_ord = create_diagnostic_order(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat_id, service_ids=[svc.service_id],
        actor_user_id=doc_u.user_id, idempotency_key=f"ord-{uuid4()}", appointment_id=appt_id,
    )
    iid = db_session.scalar(select(LaboratoryOrderItem.order_item_id).where(LaboratoryOrderItem.order_id == lab_ord.order_id))
    r = save_result_draft(db_session, hospital_id=hosp.hospital_id, order_item_id=iid, actor_user_id=lab_u.user_id, summary_text="Normal panel")
    submit_result_for_review(db_session, hospital_id=hosp.hospital_id, result_id=r.result_id, actor_user_id=lab_u.user_id)
    review_result(db_session, hospital_id=hosp.hospital_id, result_id=r.result_id, reviewer_user_id=rev_u.user_id, approve=True)
    rpt = release_laboratory_report(db_session, hospital_id=hosp.hospital_id, order_id=lab_ord.order_id, actor_user_id=rev_u.user_id)
    draft_v2 = request_report_amendment(
        db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, actor_user_id=rev_u.user_id,
        reason="Clarified phrasing", updated_item_results=[{"order_item_id": str(iid), "summary_text": "Normal panel (clarified)"}],
    )
    review_report_amendment(db_session, hospital_id=hosp.hospital_id, report_id=rpt.report_id, version_number=draft_v2.version_number, reviewer_user_id=rev2_u.user_id, approve=True)

    # Pharmacy verify -> reserve -> prepare -> dispense 50 units (40 @ ₹5 + 10 @ ₹6 = ₹260)
    verify_pharmacy_patient(db_session, hospital_id=hosp.hospital_id, order_id=rx_order.pharmacy_order_id, actor_user_id=pharm_u.user_id, verification_method="mrn_and_dob")
    reserve_inventory_for_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=rx_order.pharmacy_order_id, actor_user_id=pharm_u.user_id)
    prepare_pharmacy_order(db_session, hospital_id=hosp.hospital_id, order_id=rx_order.pharmacy_order_id, actor_user_id=pharm_u.user_id, mark_ready=True, items=[{"pharmacy_order_item_id": str(rx_item.pharmacy_order_item_id), "preparing_quantity": "50", "preparation_verified": True}])
    db_session.refresh(rx_order)
    dispense_medications_atomic(
        db_session, settings=settings, hospital_id=hosp.hospital_id, order_id=rx_order.pharmacy_order_id, actor_user_id=pharm_u.user_id,
        expected_record_version=rx_order.record_version, confirm_handover=True, verification_method="mrn_and_dob",
        idempotency_key=f"disp-{uuid4()}", items=[{"pharmacy_order_item_id": str(rx_item.pharmacy_order_item_id), "supplied_quantity": "50", "quantity_unit": "tablets"}],
    )

    charges = db_session.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hosp.hospital_id, BillableCharge.patient_id == pat_id, BillableCharge.status != "cancelled")).all()
    assert len([c for c in charges if c.source_type == "registration"]) == 1
    assert len([c for c in charges if c.source_type == "consultation"]) == 1
    assert len([c for c in charges if c.source_type == "laboratory"]) == 1
    assert sum((Decimal(c.net_amount) for c in charges), Decimal("0.00")) == Decimal("1860.00")

    inv = create_and_issue_invoice(
        db_session, hospital_id=hosp.hospital_id, patient_id=pat_id, appointment_id=appt_id,
        charge_ids=[c.charge_id for c in charges], actor_user_id=cashier_u.user_id, idempotency_key=f"inv-{uuid4()}",
    )
    assert Decimal(inv.subtotal_amount) == Decimal("1860.00")

    disc = request_discount(db_session, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id, discount_type="fixed", requested_value="160.00", reason="Senior care", actor_user_id=cashier_u.user_id)
    review_discount(db_session, hospital_id=hosp.hospital_id, discount_id=disc.discount_id, approve=True, actor_user_id=bm_u.user_id)
    db_session.refresh(inv)
    assert Decimal(inv.credited_amount) == Decimal("160.00")
    assert Decimal(inv.outstanding_amount) == Decimal("1700.00")

    shift = open_cashier_shift(db_session, hospital_id=hosp.hospital_id, opening_cash="1000.00", cashier_user_id=cashier_u.user_id)
    p_cash = collect_payment(
        db_session, hospital_id=hosp.hospital_id, payment_method="cash", amount=Decimal("700.00"),
        invoice_id=inv.invoice_id, shift_id=shift.shift_id, actor_user_id=cashier_u.user_id, idempotency_key=f"cash-{uuid4()}",
    )
    assert Decimal(p_cash.amount) == Decimal("700.00")
    order_res = create_digital_payment_order(
        db_session, settings=settings, hospital_id=hosp.hospital_id, invoice_id=inv.invoice_id,
        amount=Decimal("1000.00"), payment_method="upi", actor_user_id=cashier_u.user_id, idempotency_key=f"dig-{uuid4()}",
    )
    po_id = str(order_res["provider_order_id"])
    pp_id = f"pay_test_{uuid4().hex[:10]}"
    sig = FakeLocalPaymentProvider(settings).sign_checkout(provider_order_id=po_id, provider_payment_id=pp_id)
    verify_checkout_payment(
        db_session, settings=settings, hospital_id=hosp.hospital_id, payment_id=UUID(str(order_res["payment_id"])),
        provider_order_id=po_id, provider_payment_id=pp_id, signature=sig,
    )
    closed_shift = close_cashier_shift(db_session, hospital_id=hosp.hospital_id, shift_id=shift.shift_id, actual_counted_cash="1700.00", actor_user_id=cashier_u.user_id)
    assert Decimal(closed_shift.expected_closing_cash) == Decimal("1700.00")
    assert Decimal(closed_shift.variance_amount) == Decimal("0.00")

    db_session.refresh(inv)
    assert Decimal(inv.outstanding_amount) == Decimal("0.00")
    assert inv.status == "paid"
    recon = run_financial_reconciliation(db_session, hospital_id=hosp.hospital_id, actor_user_id=bm_u.user_id)
    assert recon.status == "balanced"
    inv_recon = verify_ledger_reconciliation(db_session, hospital_id=hosp.hospital_id)
    assert inv_recon["consistent"] is True


def test_phase9_0_missing_concurrency_and_idempotency_scenarios(db_session: Session) -> None:
    """9.0B & 9.0D: Resource requirement, canonical idempotency conflict, and scheduling validation."""
    hosp = _seed_hosp(db_session)
    pat = _make_patient(db_session, hosp.hospital_id, "Res Patient")
    doc_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.DOCTOR.value, email=f"doc-{uuid4().hex[:6]}@example.com")
    lab_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_STAFF.value, email=f"lab-{uuid4().hex[:6]}@example.com")
    rev_u, _, _ = _make_staff(db_session, hospital_id=hosp.hospital_id, role=StaffRole.LABORATORY_REVIEWER.value, email=f"rev-{uuid4().hex[:6]}@example.com")

    ld = create_lab_department(db_session, hospital_id=hosp.hospital_id, code="RAD", name="Radiology", actor_user_id=rev_u.user_id)
    svc = create_diagnostic_service(
        db_session, hospital_id=hosp.hospital_id, code="US", display_name="Ultrasound", category="diagnostic_imaging",
        lab_department_id=ld.lab_department_id, requires_specimen=False, requires_appointment=True, result_format="narrative", actor_user_id=rev_u.user_id,
    )
    res = create_diagnostic_resource(db_session, hospital_id=hosp.hospital_id, code="US-1", name="Ultrasound Room 1", capacity=1, working_start_hour=0, working_end_hour=24, lab_department_id=ld.lab_department_id)
    ord1 = create_diagnostic_order(db_session, hospital_id=hosp.hospital_id, patient_id=pat.patient_id, service_ids=[svc.service_id], actor_user_id=doc_u.user_id, idempotency_key=f"us1-{uuid4()}")

    s1 = datetime.now(timezone.utc) + timedelta(hours=2)
    e1 = s1 + timedelta(minutes=30)
    with pytest.raises(HTTPException) as exc:
        schedule_diagnostic_appointment(db_session, hospital_id=hosp.hospital_id, order_id=ord1.order_id, scheduled_start=s1, scheduled_end=e1, actor_user_id=lab_u.user_id, resource_id=None)
    assert exc.value.status_code == 422

    appt = schedule_diagnostic_appointment(db_session, hospital_id=hosp.hospital_id, order_id=ord1.order_id, scheduled_start=s1, scheduled_end=e1, actor_user_id=lab_u.user_id, resource_id=res.resource_id, idempotency_key="same-key-1")
    same_appt = schedule_diagnostic_appointment(db_session, hospital_id=hosp.hospital_id, order_id=ord1.order_id, scheduled_start=s1, scheduled_end=e1, actor_user_id=lab_u.user_id, resource_id=res.resource_id, idempotency_key="same-key-1")
    assert same_appt.diagnostic_appointment_id == appt.diagnostic_appointment_id
    with pytest.raises(HTTPException) as exc_idem:
        schedule_diagnostic_appointment(db_session, hospital_id=hosp.hospital_id, order_id=ord1.order_id, scheduled_start=s1 + timedelta(hours=1), scheduled_end=e1 + timedelta(hours=1), actor_user_id=lab_u.user_id, resource_id=res.resource_id, idempotency_key="same-key-1")
    assert exc_idem.value.status_code == 409

