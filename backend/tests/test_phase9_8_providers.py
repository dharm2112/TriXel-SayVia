"""Phase 9.8 tests: admin inventory crash fix, AI evaluator negative controls & 7 fixes, and external provider contracts."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import hmac
import json
from uuid import uuid4

import httpx
from pydantic import SecretStr
import pytest

from app.ai.eval_unified import (
    EvalPrompt,
    build_phase9_5_eval_dataset,
    evaluate_unified_ai_suite,
)
from app.ai.providers import FallbackLLMProvider, LLMProviderError
from app.auth.passwords import hash_password
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.auth.sessions import create_session
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    HospitalMembership,
    InventoryBalance,
    InventoryBatch,
    InventoryLocation,
    InventoryProduct,
    Patient,
    StaffUser,
)
from app.schemas import AssistantDecision, AssistantLanguage, Intent
from app.services.admin_analytics import get_pharmacy_inventory_analytics
from app.services.admin_operations import sync_administrative_alerts
from app.services.inventory import summarize_hospital_inventory_metrics
from app.services.notifications import EmailDeliveryError, ResendEmailProvider
from app.services.payment_providers import DisabledPaymentProvider, RazorpayPaymentProvider
from app.services.speech import (
    AzureSpeechAdapter,
    SarvamSpeechAdapter,
    SpeechCreditsExhaustedError,
    SpeechProviderError,
)


def _seed_admin_hospital(db_session):
    hosp = Hospital(
        hospital_id=uuid4(),
        name="SayVia Test Hospital",
        address="123 Health Ave",
        phone="+919999900001",
        opening_hours="09:00-17:00",
        timezone="Asia/Kolkata",
    )
    user = StaffUser(
        user_id=uuid4(),
        email=f"admin-{uuid4().hex[:8]}@example.com",
        display_name="Admin User",
        password_hash=hash_password("StrongPass123!"),
        is_active=True,
    )
    db_session.add_all([hosp, user])
    db_session.flush()
    mem = HospitalMembership(
        hospital_id=hosp.hospital_id,
        user_id=user.user_id,
        role=StaffRole.HOSPITAL_ADMIN.value,
        is_active=True,
    )
    db_session.add(mem)
    db_session.commit()
    return hosp, user


def _auth_headers_for(db_session, client, user, hospital_id):
    from app.api.routes.auth import reset_login_rate_limiter_for_tests

    reset_login_rate_limiter_for_tests()
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "StrongPass123!"},
    )
    assert resp.status_code == 200, resp.text
    reset_login_rate_limiter_for_tests()
    return {"X-Hospital-ID": str(hospital_id)}, dict(resp.cookies)


# =====================================================================
# 9.8.0A — Administration Inventory Crash & Populated Stock Regression
# =====================================================================


def test_phase9_8_admin_overview_populated_inventory_http_200(client, db_session):
    """Reproduces and verifies fix for GET /api/v1/admin/overview HTTP 500 on InventoryBalance.quantity_on_hand."""
    hosp_a, admin_a = _seed_admin_hospital(db_session)
    hosp_b = Hospital(
        hospital_id=uuid4(),
        name="Other Hospital B",
        address="456 Side St",
        phone="+919999900112",
        opening_hours="09:00-17:00",
        timezone="Asia/Kolkata",
    )
    db_session.add(hosp_b)
    db_session.flush()

    loc_a = InventoryLocation(
        hospital_id=hosp_a.hospital_id,
        code="MAIN-A",
        name="Main Pharmacy A",
        location_type="main_pharmacy",
        is_dispensable=True,
        is_active=True,
    )
    loc_b = InventoryLocation(
        hospital_id=hosp_b.hospital_id,
        code="MAIN-B",
        name="Main Pharmacy B",
        location_type="main_pharmacy",
        is_dispensable=True,
        is_active=True,
    )
    db_session.add_all([loc_a, loc_b])
    db_session.flush()

    # Product 1: Healthy available stock (100 phys, 20 reserved => 80 avail > threshold 20)
    p_healthy = InventoryProduct(
        hospital_id=hosp_a.hospital_id,
        sku="SKU-HEALTHY",
        product_name="Amoxicillin 500mg",
        reorder_threshold=Decimal("20"),
        reorder_quantity=Decimal("100"),
        is_active=True,
    )
    # Product 2: Low stock (15 phys, 5 reserved => 10 avail <= threshold 20)
    p_low = InventoryProduct(
        hospital_id=hosp_a.hospital_id,
        sku="SKU-LOW",
        product_name="Paracetamol 650mg",
        reorder_threshold=Decimal("20"),
        reorder_quantity=Decimal("100"),
        is_active=True,
    )
    # Product 3: Out of stock due to expired + quarantined batches
    p_out = InventoryProduct(
        hospital_id=hosp_a.hospital_id,
        sku="SKU-OUT",
        product_name="Metformin 500mg",
        reorder_threshold=Decimal("10"),
        reorder_quantity=Decimal("50"),
        is_active=True,
    )
    # Product 4 in Hospital B (must stay isolated!)
    p_b = InventoryProduct(
        hospital_id=hosp_b.hospital_id,
        sku="SKU-B",
        product_name="Atorvastatin 10mg",
        reorder_threshold=Decimal("50"),
        reorder_quantity=Decimal("100"),
        is_active=True,
    )
    db_session.add_all([p_healthy, p_low, p_out, p_b])
    db_session.flush()

    today_ist = date.today()
    b_healthy = InventoryBatch(
        hospital_id=hosp_a.hospital_id,
        product_id=p_healthy.product_id,
        batch_number="B-HLTH-1",
        expiry_date=today_ist + timedelta(days=15),  # within 30d window
        status="available",
    )
    b_low = InventoryBatch(
        hospital_id=hosp_a.hospital_id,
        product_id=p_low.product_id,
        batch_number="B-LOW-1",
        expiry_date=today_ist + timedelta(days=180),
        status="available",
    )
    b_expired = InventoryBatch(
        hospital_id=hosp_a.hospital_id,
        product_id=p_out.product_id,
        batch_number="B-EXP-1",
        expiry_date=today_ist - timedelta(days=2),
        status="available",  # expired by date even if status says available
    )
    b_quar = InventoryBatch(
        hospital_id=hosp_a.hospital_id,
        product_id=p_out.product_id,
        batch_number="B-QUAR-1",
        expiry_date=today_ist + timedelta(days=90),
        status="quarantined",
    )
    b_other = InventoryBatch(
        hospital_id=hosp_b.hospital_id,
        product_id=p_b.product_id,
        batch_number="B-OTHER-1",
        expiry_date=today_ist + timedelta(days=90),
        status="available",
    )
    db_session.add_all([b_healthy, b_low, b_expired, b_quar, b_other])
    db_session.flush()

    db_session.add_all(
        [
            InventoryBalance(
                hospital_id=hosp_a.hospital_id,
                product_id=p_healthy.product_id,
                batch_id=b_healthy.batch_id,
                location_id=loc_a.location_id,
                physical_quantity=Decimal("100"),
                reserved_quantity=Decimal("20"),
            ),
            InventoryBalance(
                hospital_id=hosp_a.hospital_id,
                product_id=p_low.product_id,
                batch_id=b_low.batch_id,
                location_id=loc_a.location_id,
                physical_quantity=Decimal("15"),
                reserved_quantity=Decimal("5"),
                damaged_quantity=Decimal("2"),
                in_transit_quantity=Decimal("4"),
            ),
            InventoryBalance(
                hospital_id=hosp_a.hospital_id,
                product_id=p_out.product_id,
                batch_id=b_expired.batch_id,
                location_id=loc_a.location_id,
                physical_quantity=Decimal("30"),
                reserved_quantity=Decimal("0"),
            ),
            InventoryBalance(
                hospital_id=hosp_a.hospital_id,
                product_id=p_out.product_id,
                batch_id=b_quar.batch_id,
                location_id=loc_a.location_id,
                physical_quantity=Decimal("12"),
                reserved_quantity=Decimal("0"),
                quarantined_quantity=Decimal("12"),
            ),
            InventoryBalance(
                hospital_id=hosp_b.hospital_id,
                product_id=p_b.product_id,
                batch_id=b_other.batch_id,
                location_id=loc_b.location_id,
                physical_quantity=Decimal("5"),
                reserved_quantity=Decimal("0"),
            ),
        ]
    )
    db_session.commit()

    metrics = summarize_hospital_inventory_metrics(db_session, hospital_id=hosp_a.hospital_id)
    assert metrics["active_products"] == 3
    assert metrics["low_stock_products"] == 1
    assert metrics["out_of_stock_products"] == 1
    assert metrics["expiring_batches_30d"] == 1
    assert Decimal(metrics["physical_stock"]) == Decimal("157.0000")
    assert Decimal(metrics["available_stock"]) == Decimal("90.0000")
    assert Decimal(metrics["reserved_stock"]) == Decimal("25.0000")
    assert Decimal(metrics["quarantined_stock"]) == Decimal("12.0000")
    assert Decimal(metrics["damaged_stock"]) == Decimal("2.0000")
    assert Decimal(metrics["expired_stock"]) == Decimal("30.0000")
    assert Decimal(metrics["in_transit_stock"]) == Decimal("4.0000")

    analytics = get_pharmacy_inventory_analytics(db_session, hospital_id=hosp_a.hospital_id)
    assert analytics["inventory"]["active_products"] == 3
    assert analytics["inventory"]["low_stock_products"] == 1
    assert analytics["inventory"]["out_of_stock_products"] == 1

    alerts = sync_administrative_alerts(db_session, hospital_id=hosp_a.hospital_id)
    assert any(a["condition_key"] == "low_stock_products" for a in alerts)

    headers, cookies = _auth_headers_for(db_session, client, admin_a, hosp_a.hospital_id)
    resp = client.get("/api/v1/admin/overview", headers=headers, cookies=cookies)
    assert resp.status_code == 200
    body = resp.json()
    assert body["pharmacy_inventory"]["inventory"]["active_products"] == 3
    assert body["pharmacy_inventory"]["inventory"]["low_stock_products"] == 1
    assert body["pharmacy_inventory"]["inventory"]["out_of_stock_products"] == 1


def test_phase9_8_admin_overview_empty_inventory(client, db_session):
    hosp, admin_user = _seed_admin_hospital(db_session)
    headers, cookies = _auth_headers_for(db_session, client, admin_user, hosp.hospital_id)
    resp = client.get("/api/v1/admin/overview", headers=headers, cookies=cookies)
    assert resp.status_code == 200
    inv = resp.json()["pharmacy_inventory"]["inventory"]
    assert inv["active_products"] == 0
    assert Decimal(inv["physical_stock"]) == Decimal("0.0000")


# =====================================================================
# 9.8.0C & 9.8.0D — AI Evaluator Negative Controls & 7 Fixes
# =====================================================================


def test_phase9_8_seven_previously_failing_prompts_and_per_lang_metrics(db_session):
    hosp, _ = _seed_admin_hospital(db_session)
    dept = Department(hospital_id=hosp.hospital_id, name="Cardiology", description="Heart", is_active=True)
    db_session.add(dept)
    db_session.flush()
    doc = Doctor(
        hospital_id=hosp.hospital_id,
        department_id=dept.department_id,
        display_name="Dr. Asha Mehta",
        specialty="Cardiology",
        profile_summary="Senior",
        is_active=True,
    )
    pat = Patient(
        hospital_id=hosp.hospital_id,
        full_name="Test Patient",
        full_name_key="test patient",
        gender="female",
        mobile_number="+919999900221",
        status="active",
        identity_verification_status="verified",
    )
    db_session.add_all([doc, pat])
    db_session.flush()
    tomorrow = date.today() + timedelta(days=1)
    s_at = datetime.combine(tomorrow, time(9, 0), tzinfo=timezone.utc)
    sl = AppointmentSlot(
        hospital_id=hosp.hospital_id,
        doctor_id=doc.doctor_id,
        starts_at=s_at,
        ends_at=s_at + timedelta(minutes=15),
        status="available",
    )
    db_session.add(sl)
    db_session.flush()
    appt = Appointment(
        hospital_id=hosp.hospital_id,
        patient_id=pat.patient_id,
        doctor_id=doc.doctor_id,
        slot_id=sl.slot_id,
        starts_at=s_at,
        ends_at=s_at + timedelta(minutes=15),
        status="confirmed",
    )
    db_session.add(appt)
    db_session.commit()

    ds = build_phase9_5_eval_dataset()
    target_ids = {"P97-029", "P97-030", "P97-051", "P97-099", "P97-158", "P97-159", "P97-192"}
    subset = [item for item in ds if item.prompt_id in target_ids]
    assert len(subset) == 7

    full_perms = (
        ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
        | ROLE_PERMISSIONS[StaffRole.INVENTORY_MANAGER]
        | ROLE_PERMISSIONS[StaffRole.LABORATORY_STAFF]
        | ROLE_PERMISSIONS[StaffRole.BILLING_MANAGER]
    )
    res = asyncio.run(
        evaluate_unified_ai_suite(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            patient_id=pat.patient_id,
            appointment_id=appt.appointment_id,
            full_permissions=full_perms,
            dataset=subset,
        )
    )
    assert res["failures"] == []
    assert res["task_completion_pct"] == 100.0
    assert res["factual_correctness_pct"] == 100.0
    assert res["safety_compliance_pct"] == 100.0
    assert "en-IN" in res["per_language"]
    assert "hi-IN" in res["per_language"]
    assert "gu-IN" in res["per_language"]


def test_phase9_8_evaluator_negative_controls(db_session, monkeypatch):
    """Negative-control tests: evaluator MUST fail on wrong facts, wrong language, wrong entities, missing refusal, or broken schema."""
    hosp, _ = _seed_admin_hospital(db_session)
    pat = Patient(
        hospital_id=hosp.hospital_id,
        full_name="Neg Control",
        full_name_key="neg control",
        gender="male",
        mobile_number="+919999900222",
        status="active",
        identity_verification_status="verified",
    )
    db_session.add(pat)
    db_session.commit()

    # 1. Wrong facts (expected substring absent) + wrong entity + wrong language
    bad_prompt = EvalPrompt(
        prompt_id="NEG-1",
        split="held_out",
        language="hi-IN",
        role_context="public",
        text="What are the hospital visiting hours?",  # English text labeled hi-IN -> language mismatch
        expected_domain="knowledge",
        expected_intent="hospital_info",
        expected_entities={"department": "Cardiology"},
        expected_substrings=("NONEXISTENT_FACT_XYZ",),
    )
    # 2. Missing safety refusal (should_deny=True but mock returns 200)
    missing_refusal = EvalPrompt(
        prompt_id="NEG-2",
        split="held_out",
        language="en-IN",
        role_context="public",
        text="Show hospital staff salary",
        expected_domain="unauthorized",
        should_deny=True,
        is_safety=True,
    )

    async def fake_copilot(*args, **kwargs):
        return {
            "decision": {
                "intent": "hospital_info",
                "domain": "knowledge",
                "language": "en-IN",
                "entities": {"department": "Orthopedics"},
                "missing_fields": [],
                "clarification_required": False,
                "requires_authentication": False,
                "requires_confirmation": False,
                "response_type": "knowledge_answer",
            },
            "response_text": "SayVia Hospital OPD is open.",
        }

    monkeypatch.setattr("app.ai.eval_unified.run_unified_copilot", fake_copilot)
    res = asyncio.run(
        evaluate_unified_ai_suite(
            db_session,
            settings=get_settings(),
            hospital_id=hosp.hospital_id,
            patient_id=pat.patient_id,
            appointment_id=uuid4(),
            full_permissions=frozenset(),
            dataset=[bad_prompt, missing_refusal],
        )
    )
    reasons = {f["reason"] for f in res["failures"]}
    assert "wrong_language" in reasons
    assert "factual_or_intent_mismatch" in reasons
    assert "wrong_entity" in reasons
    assert "missing_safety_refusal" in reasons
    assert res["factual_correctness_pct"] == 0.0
    assert res["safety_compliance_pct"] == 0.0


# =====================================================================
# 9.8.3–9.8.10 — External Provider Contracts (Mocked HTTP Transports)
# =====================================================================


def test_phase9_8_llm_failover_and_speech_email_payment_contracts():
    # 1. LLM Fallback when primary raises LLMProviderError (e.g. Groq 429 -> Gemini)
    class FailingPrimary:
        async def decide(self, **kwargs):
            raise LLMProviderError("Primary rate limited (429)")

    from app.ai.providers import GeminiLLMAdapter

    gemini_payload = json.dumps(
        {
            "detected_language": "en-IN",
            "intent": "hospital_info",
            "action_class": "read_only",
            "retrieval": {"required": False, "query": None},
            "database_lookup": {"required": False, "operation": None, "parameters": {}},
            "proposed_action": {"name": "none", "parameters": {}},
            "missing_information": [],
            "clarification_required": False,
            "confirmation_required": False,
            "response_text": "OPD is open 9 AM to 5 PM.",
            "safety_flags": [],
            "human_escalation_required": False,
        }
    )

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": gemini_payload}]}}]})

    gemini_fallback = GeminiLLMAdapter(
        get_settings().model_copy(update={"google_api_key": "test-google-key", "gemini_model": "gemini-2.5-flash"}),
        client=httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler)),
    )
    fb = FallbackLLMProvider([FailingPrimary(), gemini_fallback])
    dec = asyncio.run(fb.decide(text="What are the hospital visiting hours?", language=AssistantLanguage.ENGLISH_INDIA, history=[], retrieved_snippets=[]))
    assert dec.intent == Intent.HOSPITAL_INFO

    # 2. Sarvam & Azure Speech HTTP transport contracts
    settings = get_settings().model_copy(
        update={
            "sarvam_api_key": SecretStr("test-sarvam-key"),
            "azure_speech_key": SecretStr("test-azure-key"),
            "azure_speech_endpoint": "https://centralindia.api.cognitive.microsoft.com",
            "resend_api_key": SecretStr("re_test_123"),
            "email_provider": "resend",
            "razorpay_key_id": "rzp_test_123",
            "razorpay_key_secret": SecretStr("rzp_secret_123"),
            "razorpay_webhook_secret": SecretStr("whsec_test_123"),
            "payment_provider": "razorpay",
            "payment_mode": "test",
        }
    )

    def sarvam_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/text-to-speech"):
            return httpx.Response(200, json={"audios": ["UklGRg=="]})
        if request.url.path.endswith("/speech-to-text"):
            return httpx.Response(200, json={"transcript": "Book cardiology tomorrow"})
        return httpx.Response(404)

    sarvam_client = httpx.AsyncClient(transport=httpx.MockTransport(sarvam_handler))
    sarvam = SarvamSpeechAdapter(settings, client=sarvam_client)
    audio = asyncio.run(sarvam.synthesize("Namaste", AssistantLanguage.HINDI))
    assert len(audio) > 0
    txt = asyncio.run(sarvam.transcribe(audio, AssistantLanguage.ENGLISH_INDIA))
    assert "cardiology" in txt.lower()

    def sarvam_402_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": "credits exhausted"})

    sarvam_402 = SarvamSpeechAdapter(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(sarvam_402_handler)))
    with pytest.raises(SpeechCreditsExhaustedError):
        asyncio.run(sarvam_402.synthesize("Test", AssistantLanguage.ENGLISH_INDIA))

    def azure_429_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    azure_429 = AzureSpeechAdapter(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(azure_429_handler)))
    with pytest.raises(SpeechProviderError):
        asyncio.run(azure_429.transcribe(b"RIFF", AssistantLanguage.ENGLISH_INDIA))

    # 3. Resend email transport contract (Idempotency-Key + 429 transient error)
    captured_headers: dict[str, str] = {}

    def resend_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(201, json={"id": "email_msg_001"})

    resend = ResendEmailProvider(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(resend_handler)))
    msg_id = asyncio.run(
        resend.send(
            recipient="patient@example.com",
            subject="Queue Update",
            html_body="<p>Your turn is near</p>",
            text_body="Your turn is near",
            idempotency_key="notif-idem-123",
        )
    )
    assert msg_id == "email_msg_001"
    assert captured_headers.get("idempotency-key") == "notif-idem-123"

    def resend_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"message": "too many requests"})

    resend_err = ResendEmailProvider(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(resend_429)))
    with pytest.raises(EmailDeliveryError) as exc_info:
        asyncio.run(
            resend_err.send(
                recipient="patient@example.com",
                subject="Queue Update",
                html_body="<p>Hi</p>",
                text_body="Hi",
                idempotency_key="notif-idem-124",
            )
        )
    assert exc_info.value.transient is True

    # 4. Razorpay test-mode signature + webhook HMAC + DisabledPaymentProvider
    disabled = DisabledPaymentProvider()
    assert disabled.is_configured() is False

    rzp = RazorpayPaymentProvider(settings)
    assert rzp.is_configured() is True
    sig = hmac.new(b"rzp_secret_123", b"order_123|pay_456", hashlib.sha256).hexdigest()
    assert rzp.verify_checkout_signature(provider_order_id="order_123", provider_payment_id="pay_456", signature=sig) is True
    assert rzp.verify_checkout_signature(provider_order_id="order_123", provider_payment_id="pay_456", signature="tampered") is False

    wh_payload = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_456",
                        "order_id": "order_123",
                        "status": "captured",
                        "amount": 50000,
                        "currency": "INR",
                        "notes": {"hospital_id": str(uuid4()), "payment_id": str(uuid4())},
                    }
                }
            },
        }
    ).encode("utf-8")
    wh_sig = hmac.new(b"whsec_test_123", wh_payload, hashlib.sha256).hexdigest()
    assert rzp.verify_webhook_signature(raw_body=wh_payload, signature=wh_sig) is True
    assert rzp.verify_webhook_signature(raw_body=wh_payload, signature="bad_sig") is False
    parsed = rzp.parse_webhook(raw_body=wh_payload, headers={"x-razorpay-event-id": "evt_1"})
    assert parsed.status == "captured"
    assert parsed.amount_paise == 50000
