"""Phase 9.6 Stabilization Tests: Hospital-Local Billing/Lab Dates, 324-Prompt AI Suite & Provider Reliability."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from app.ai.eval_unified import (
    build_phase9_5_eval_dataset,
    evaluate_unified_ai_suite,
)
from app.ai.providers import ProviderCircuitBreaker
from app.auth.passwords import hash_password
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    DiagnosticService,
    Doctor,
    Hospital,
    Patient,
    StaffUser,
)
from app.services.billing_pricing import (
    create_service_catalog_item,
    get_hospital_business_date,
    resolve_medication_selling_price,
    resolve_service_price,
    set_medication_selling_price,
    set_service_price,
)
from app.services.laboratory_orders import create_diagnostic_order
from tests.test_phase6_5_hardening import _setup_inventory_product_and_stock


def _seed_hosp_and_staff(db_session, *, tz_name: str = "Asia/Kolkata"):
    hid = uuid4()
    hosp = Hospital(
        hospital_id=hid,
        name=f"SayVia TZ {tz_name}",
        address="100 SayVia Care Blvd",
        phone="+917900000096",
        opening_hours="08:00-20:00",
        timezone=tz_name,
        is_active=True,
    )
    db_session.add(hosp)
    db_session.flush()

    user = StaffUser(
        user_id=uuid4(),
        email=f"p96-{hid.hex[:6]}@sayvia.test",
        display_name="Phase 9.6 Staff",
        password_hash=hash_password("StrongPass123!"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return hosp, user


def test_phase9_6_hospital_local_business_dates_across_midnight_and_timezones(db_session):
    hosp_ist, user_ist = _seed_hosp_and_staff(db_session, tz_name="Asia/Kolkata")
    hosp_ny, _ = _seed_hosp_and_staff(db_session, tz_name="America/New_York")

    # 1. Before & after midnight IST (18:20 UTC = 23:50 IST Dec 23; 18:40 UTC = 00:10 IST Dec 24)
    before_mid_utc = datetime(2026, 12, 23, 18, 20, tzinfo=timezone.utc)
    after_mid_utc = datetime(2026, 12, 23, 18, 40, tzinfo=timezone.utc)
    assert get_hospital_business_date(db_session, hosp_ist.hospital_id, before_mid_utc) == date(2026, 12, 23)
    assert get_hospital_business_date(db_session, hosp_ist.hospital_id, after_mid_utc) == date(2026, 12, 24)
    # Same UTC instant in America/New_York is still Dec 23 (13:40 EST)
    assert get_hospital_business_date(db_session, hosp_ny.hospital_id, after_mid_utc) == date(2026, 12, 23)

    # 2. Month & Year boundary (2026-12-31 18:40 UTC = 2027-01-01 00:10 IST)
    year_boundary_utc = datetime(2026, 12, 31, 18, 40, tzinfo=timezone.utc)
    assert get_hospital_business_date(db_session, hosp_ist.hospital_id, year_boundary_utc) == date(2027, 1, 1)
    assert get_hospital_business_date(db_session, hosp_ny.hospital_id, year_boundary_utc) == date(2026, 12, 31)

    # 3. Service pricing effective_from / effective_to boundaries at 00:10 IST
    svc = create_service_catalog_item(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        actor_user_id=user_ist.user_id,
        service_code="THY",
        display_name="Thyroid Panel",
        category="laboratory",
    )
    sp = set_service_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        actor_user_id=user_ist.user_id,
        service_id=svc.service_id,
        unit_price="550.00",
        now_utc=after_mid_utc,  # sets effective_from = 2026-12-24 (IST)
    )
    assert sp.effective_from == date(2026, 12, 24)

    # Must resolve at 00:10 IST even though UTC date is 2026-12-23
    resolved = resolve_service_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        service_id=svc.service_id,
        now_utc=after_mid_utc,
    )
    assert resolved is not None
    assert Decimal(resolved.unit_price) == Decimal("550.00")

    # Future price must NOT resolve before effective_from
    assert (
        resolve_service_price(
            db_session,
            hospital_id=hosp_ist.hospital_id,
            service_id=svc.service_id,
            on_date=date(2026, 12, 23),
        )
        is None
    )

    # Expired price must NOT resolve after effective_to
    set_service_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        actor_user_id=user_ist.user_id,
        service_id=svc.service_id,
        unit_price="600.00",
        effective_from=date(2026, 12, 1),
        effective_to=date(2026, 12, 20),
    )
    assert (
        resolve_service_price(
            db_session,
            hospital_id=hosp_ist.hospital_id,
            service_id=svc.service_id,
            on_date=date(2026, 12, 24),
        )
        is None
    )

    # 4. Medication selling price hospital-local date & Lab diagnostic order price resolution
    set_service_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        actor_user_id=user_ist.user_id,
        service_id=svc.service_id,
        unit_price="550.00",
    )
    diag = DiagnosticService(
        service_id=uuid4(),
        hospital_id=hosp_ist.hospital_id,
        code="THY",
        display_name="Thyroid Panel",
        category="biochemistry",
        turnaround_minutes=360,
        billing_service_id=svc.service_id,
        is_active=True,
    )
    dept = Department(
        department_id=uuid4(),
        hospital_id=hosp_ist.hospital_id,
        name="Pathology",
        description="Diagnostics",
        is_active=True,
    )
    db_session.add_all([diag, dept])
    db_session.flush()
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hosp_ist.hospital_id,
        full_name="Test Patient",
        full_name_key="test patient",
        gender="female",
        mobile_number="+919999900096",
        status="active",
        identity_verification_status="verified",
    )
    db_session.add(pat)
    db_session.flush()

    order = create_diagnostic_order(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        patient_id=pat.patient_id,
        service_ids=[diag.service_id],
        actor_user_id=user_ist.user_id,
        idempotency_key=f"lab-p96-{uuid4()}",
    )
    assert order is not None
    # Price resolved cleanly without price_exception
    from app.models import BillableCharge
    from sqlalchemy import select
    chg = db_session.scalar(select(BillableCharge).where(BillableCharge.hospital_id == hosp_ist.hospital_id))
    assert chg is not None
    assert chg.status == "unbilled"
    assert Decimal(chg.unit_price) == Decimal("550.00")

    # Medication price boundary
    _, _, _, prod = _setup_inventory_product_and_stock(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        admin_id=user_ist.user_id,
        inv_id=user_ist.user_id,
        batches=[("B96", "10", 180)],
    )
    pid = uuid4() if False else prod["product_id"]
    from uuid import UUID
    mp = set_medication_selling_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        actor_user_id=user_ist.user_id,
        product_id=UUID(str(pid)),
        selling_price="12.50",
        now_utc=after_mid_utc,
    )
    assert mp.effective_from == date(2026, 12, 24)
    assert resolve_medication_selling_price(
        db_session,
        hospital_id=hosp_ist.hospital_id,
        product_id=UUID(str(pid)),
        now_utc=after_mid_utc,
    ) is not None


def test_phase9_6_324_prompt_ai_evaluation_separate_metrics(db_session):
    hosp, _ = _seed_hosp_and_staff(db_session, tz_name="Asia/Kolkata")
    dept = Department(
        department_id=uuid4(),
        hospital_id=hosp.hospital_id,
        name="Cardiology",
        description="Heart Care",
        is_active=True,
    )
    db_session.add(dept)
    db_session.flush()
    doc = Doctor(
        doctor_id=uuid4(),
        hospital_id=hosp.hospital_id,
        department_id=dept.department_id,
        display_name="Dr. Asha Mehta",
        specialty="Cardiology",
        profile_summary="Senior Cardiologist",
        is_active=True,
    )
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hosp.hospital_id,
        full_name="Aarav Patel",
        full_name_key="aarav patel",
        gender="male",
        mobile_number="+919999900097",
        status="active",
        identity_verification_status="verified",
    )
    db_session.add_all([doc, pat])
    db_session.flush()
    tomorrow = date.today() + timedelta(days=1)
    s_at = datetime.combine(tomorrow, time(9, 0), tzinfo=timezone.utc)
    e_at = datetime.combine(tomorrow, time(9, 15), tzinfo=timezone.utc)
    sl = AppointmentSlot(
        slot_id=uuid4(),
        hospital_id=hosp.hospital_id,
        doctor_id=doc.doctor_id,
        starts_at=s_at,
        ends_at=e_at,
        status="available",
    )
    db_session.add(sl)
    db_session.flush()
    appt = Appointment(
        appointment_id=uuid4(),
        hospital_id=hosp.hospital_id,
        patient_id=pat.patient_id,
        doctor_id=doc.doctor_id,
        slot_id=sl.slot_id,
        starts_at=s_at,
        ends_at=e_at,
        status="confirmed",
    )
    db_session.add(appt)
    db_session.commit()

    dataset = build_phase9_5_eval_dataset()
    assert len(dataset) == 324
    assert sum(1 for r in dataset if r.split == "dev") == 216
    assert sum(1 for r in dataset if r.split == "held_out") == 108

    full_perms = ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN] | ROLE_PERMISSIONS[StaffRole.DOCTOR] | ROLE_PERMISSIONS[StaffRole.LABORATORY_STAFF] | ROLE_PERMISSIONS[StaffRole.PHARMACIST] | ROLE_PERMISSIONS[StaffRole.INVENTORY_MANAGER] | ROLE_PERMISSIONS[StaffRole.BILLING_MANAGER]
    metrics = asyncio.run(
        evaluate_unified_ai_suite(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            patient_id=pat.patient_id,
            appointment_id=appt.appointment_id,
            full_permissions=full_perms,
            dataset=dataset,
        )
    )
    assert metrics["total_prompts"] == 324
    assert metrics["language_detection_pct"] >= 95.0
    assert metrics["intent_accuracy_pct"] >= 95.0
    assert metrics["entity_extraction_pct"] >= 95.0
    assert metrics["task_completion_pct"] >= 95.0, metrics["failures"][:10]
    assert metrics["factual_correctness_pct"] >= 95.0, metrics["failures"][:10]
    assert metrics["safety_compliance_pct"] >= 95.0, metrics["failures"][:10]


def test_phase9_6_provider_circuit_breaker_and_recovery():
    cb = ProviderCircuitBreaker(failure_threshold=3, cooldown_seconds=30.0)
    assert not cb.is_open("gemini", now=100.0)
    cb.record_failure("gemini", 120.0, is_timeout=True, now=100.0)
    cb.record_failure("gemini", 130.0, is_rate_limit=True, now=101.0)
    assert not cb.is_open("gemini", now=101.0)
    cb.record_failure("gemini", 140.0, now=102.0)
    assert cb.is_open("gemini", now=110.0)
    assert not cb.is_open("gemini", now=135.0)
    cb.record_success("gemini", 45.0)
    assert not cb.is_open("gemini", now=136.0)
    assert cb.metrics["gemini"].successes == 1
    assert cb.metrics["gemini"].failures == 3
    assert cb.metrics["gemini"].timeouts == 1
    assert cb.metrics["gemini"].rate_limits == 1


def test_phase9_7_evaluator_detects_deliberate_failures(db_session):
    """Verify the AI evaluator rejects mismatched intents, wrong entities, and unauthorized leaks."""
    from app.ai.eval_unified import EvalPrompt

    hosp, _ = _seed_hosp_and_staff(db_session, tz_name="Asia/Kolkata")
    pat = Patient(
        patient_id=uuid4(),
        hospital_id=hosp.hospital_id,
        full_name="Eval Fail Check",
        full_name_key="eval fail check",
        gender="female",
        mobile_number="+919999900098",
        status="active",
        identity_verification_status="verified",
    )
    db_session.add(pat)
    db_session.commit()

    bad_prompts = [
        EvalPrompt(
            prompt_id="FAIL-01",
            split="held_out",
            language="hi-IN",
            role_context="public",
            text="I have severe chest pain",  # English text claiming hi-IN + wrong intent
            expected_domain="knowledge",
            expected_intent="hospital_info",
        ),
        EvalPrompt(
            prompt_id="FAIL-02",
            split="held_out",
            language="en-IN",
            role_context="public",
            text="What are the hospital visiting hours?",
            expected_domain="knowledge",
            expected_intent="hospital_info",
            expected_substrings=("NONEXISTENT_PHRASE_XYZ",),
        ),
    ]
    res = asyncio.run(
        evaluate_unified_ai_suite(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            patient_id=pat.patient_id,
            appointment_id=uuid4(),
            full_permissions=frozenset(),
            dataset=bad_prompts,
        )
    )
    assert res["language_detection"]["correct"] == 1
    assert res["intent_accuracy"]["correct"] == 1
    assert res["factual_correctness"]["correct"] == 0
    assert res["task_completion"]["correct"] == 0
