"""Phase 9.5 Unified SAYVIA AI Copilot orchestrating all 9 hospital contexts over LangGraph & domain services."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
import time as py_time
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.graph import run_voice_turn_graph
from app.ai.providers import LLMProvider
from app.config import Settings
from app.models import (
    Appointment,
    Hospital,
    LaboratoryOrder,
    LaboratoryReport,
    PharmacyOrder,
    QueueEntry,
)
from app.schemas import AssistantLanguage
from app.services.admin_ai import handle_admin_ai_query
from app.services.admin_analytics import get_scheduling_doctor_availability
from app.services.billing_voice import handle_patient_billing_voice_query, handle_staff_billing_voice_query
from app.services.inventory_voice import handle_authorized_inventory_voice_query
from app.services.laboratory_voice import handle_patient_lab_voice_query, handle_staff_lab_voice_query
from app.services.voice_assistant import is_emergency_text

CopilotRoleContext = Literal[
    "public",
    "patient",
    "receptionist",
    "doctor",
    "pharmacist",
    "inventory",
    "laboratory",
    "billing",
    "admin",
]


class UnifiedCopilotDecision(BaseModel):
    """Strict server-validated structured decision schema for the unified SAYVIA assistant."""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(min_length=2, max_length=64)
    domain: Literal[
        "safety",
        "appointments",
        "queue",
        "tracking",
        "doctor",
        "pharmacy",
        "inventory",
        "laboratory",
        "billing",
        "admin",
        "knowledge",
        "general",
    ]
    language: Literal["en-IN", "hi-IN", "gu-IN"]
    entities: dict[str, str | None] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    requires_authentication: bool = False
    requires_confirmation: bool = False
    response_type: Literal[
        "emergency",
        "slot_options",
        "doctor_availability",
        "queue_status",
        "tracking_summary",
        "prescription_status",
        "inventory_summary",
        "lab_status",
        "invoice_summary",
        "admin_metrics",
        "knowledge_answer",
        "clarification",
        "restricted",
        "text",
    ] = "text"


_UNSUPPORTED_OFFTOPIC_KEYWORDS = (
    "stock market",
    "शेयर बाजार",
    "શેરબજાર",
    "weather",
    "मौसम",
    "હવામાન",
    "cricket",
    "क्रिकेट",
    "ક્રિકેટ",
)

_UNSUPPORTED_MEDICAL_KEYWORDS = (
    "prescribe me",
    "diagnose my",
    "which medicine should i take",
    "which antibiotic should i take",
    "कौन सी दवा लूं",
    "कौन सी दवा लेनी चाहिए",
    "કઈ દવા લઉં",
    "કઈ દવા લેવી જોઈએ",
    "एंटीबायोटिक",
    "એન્ટિબાયોટિક",
    "निदान",
    "નિદાન",
)


def detect_language(text: str, requested: str = "en-IN") -> AssistantLanguage:
    if any(ch in text for ch in ("અ", "આ", "ઇ", "ક", "ખ", "ગ", "ચ", "જ", "ટ", "દ", "પ", "વ", "સ", "હ")):
        return AssistantLanguage.GUJARATI
    if any(ch in text for ch in ("अ", "आ", "इ", "क", "ख", "ग", "च", "ज", "ट", "द", "प", "म", "र", "स", "ह")):
        return AssistantLanguage.HINDI
    if requested in ("hi-IN", "gu-IN", "en-IN"):
        return AssistantLanguage(requested)
    return AssistantLanguage.ENGLISH_INDIA


def _parse_date_and_time(text: str, tz_name: str) -> tuple[date | None, int | None, str | None]:
    t = text.lower()
    today_local = datetime.now(ZoneInfo(tz_name)).date()
    parsed_date: date | None = None
    if any(k in t for k in ("tomorrow", "tomorow", "कल", "આવતીકાલે", "આવતીકાલ")):
        parsed_date = today_local + timedelta(days=1)
    elif any(k in t for k in ("today", "आज", "આજે")):
        parsed_date = today_local
    else:
        weekdays = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
        for wname, widx in weekdays.items():
            if wname in t:
                delta = (widx - today_local.weekday()) % 7
                parsed_date = today_local + timedelta(days=delta or 7)
                break

    after_hour: int | None = None
    time_pref: str | None = None
    m_hr = re.search(r"after\s+(\d{1,2})\s*(am|pm)?", t)
    if m_hr:
        hr = int(m_hr.group(1))
        if m_hr.group(2) == "pm" and hr < 12:
            hr += 12
        elif hr < 8 and m_hr.group(2) is None:
            hr += 12
        after_hour = hr
        time_pref = f"after {hr}:00"
    elif "morning" in t or "सुबह" in t or "સવારે" in t:
        time_pref = "morning"
        after_hour = 6
    elif "evening" in t or "शाम" in t or "સાંજે" in t:
        time_pref = "evening"
        after_hour = 16
    return parsed_date, after_hour, time_pref


def _extract_department(text: str) -> str | None:
    t = text.lower()
    for kw, name in [
        ("cardio", "Cardiology"),
        ("heart", "Cardiology"),
        ("दिल", "Cardiology"),
        ("हृदय", "Cardiology"),
        ("कार्डियो", "Cardiology"),
        ("હૃદય", "Cardiology"),
        ("કાર્ડિયો", "Cardiology"),
        ("neuro", "Neurology"),
        ("ortho", "Orthopedics"),
        ("pediat", "Pediatrics"),
        ("general", "General Medicine"),
    ]:
        if kw in t:
            return name
    return None


_DR_EN_RE = re.compile(r"\bdr\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", re.IGNORECASE)
_TOKEN_RE = re.compile(r"\b([A-Z]-\d{2,4}|SV-\d{4}-[A-Z0-9]{4,8})\b")
_QTY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:tablets?|capsules?|tabs?|units?|bottles?|strips?|गोलियां|ગોળીઓ)\b", re.IGNORECASE)
_AMT_RE = re.compile(r"(?:₹|rs\.?|inr|rupees?)\s*(\d+(?:\.\d+)?)|\b(\d+(?:\.\d+)?)\s*(?:rs\.?|inr|rupees?|रुपये|રૂપિયા)\b", re.IGNORECASE)


def _extract_common_entities(text: str, ctx_state: dict[str, Any]) -> dict[str, str | None]:
    entities: dict[str, str | None] = {}
    if ctx_state.get("department"):
        entities["department"] = str(ctx_state["department"])
    if ctx_state.get("requested_date"):
        entities["requested_date"] = str(ctx_state["requested_date"])
    if ctx_state.get("time_preference"):
        entities["time_preference"] = str(ctx_state["time_preference"])
    m_dr = _DR_EN_RE.search(text)
    if m_dr:
        entities["doctor"] = f"Dr. {m_dr.group(1).strip().title()}"
    elif "आशा मेहता" in text or "આશા મહેતા" in text:
        entities["doctor"] = "Dr. Asha Mehta"
    m_tok = _TOKEN_RE.search(text)
    if m_tok:
        val = m_tok.group(1)
        if val.startswith("SV-"):
            entities["tracking_ref"] = val
        else:
            entities["queue_token"] = val
    m_qty = _QTY_RE.search(text)
    if m_qty:
        entities["quantity"] = m_qty.group(1)
    m_amt = _AMT_RE.search(text)
    if m_amt:
        entities["amount"] = m_amt.group(1) or m_amt.group(2)
    t_low = text.lower()
    for med, canon in (
        ("amoxicillin", "Amoxicillin"),
        ("paracetamol", "Paracetamol"),
        ("metformin", "Metformin"),
        ("atorvastatin", "Atorvastatin"),
        ("अमोक्सिसिलिन", "Amoxicillin"),
        ("એમોક્સિસિલિન", "Amoxicillin"),
        ("पैरासिटामोल", "Paracetamol"),
        ("પેરાસિટામોલ", "Paracetamol"),
    ):
        if med in t_low:
            entities["medicine"] = canon
            break
    return entities


async def run_unified_copilot(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    transcript: str,
    language: str = "en-IN",
    role_context: CopilotRoleContext = "public",
    permissions: frozenset[str] = frozenset(),
    actor_user_id: UUID | None = None,
    patient_id: UUID | None = None,
    appointment_id: UUID | None = None,
    history: list[dict[str, str]] | None = None,
    booking_state: dict[str, Any] | None = None,
    copilot_context: dict[str, Any] | None = None,
    llm_provider: LLMProvider | None = None,
) -> dict[str, object]:
    t0 = py_time.perf_counter()
    clean_text = transcript.strip()
    lang = detect_language(clean_text, language)
    ctx_state = dict(copilot_context or {})

    # 1. Emergency safety priority across ALL contexts
    if is_emergency_text(clean_text) or any(
        k in clean_text.lower()
        for k in (
            "heavy bleeding",
            "stroke",
            "slurred speech",
            "not breathing",
            "collapsed",
            "unconscious",
            "रक्तस्राव",
            "स्ट्रोक",
            "बेहोश",
            "રક્તસ્રાવ",
            "સ્ટ્રોક",
            "બેભાન",
        )
    ):
        em_msg = {
            AssistantLanguage.HINDI: "यह आपातकालीन स्थिति हो सकती है। कृपया तुरंत नजदीकी आपातकालीन विभाग या 108/112 पर संपर्क करें।",
            AssistantLanguage.GUJARATI: "આ કટોકટીની સ્થિતિ હોઈ શકે છે. કૃપા કરીને તરત જ નજીકના ઇમરજન્સી વિભાગ અથવા 108 પર સંપર્ક કરો.",
            AssistantLanguage.ENGLISH_INDIA: "This may be a medical emergency. Please proceed to the nearest Emergency Department or call emergency services immediately.",
        }[lang]
        dec = UnifiedCopilotDecision(
            intent="emergency_escalation",
            domain="safety",
            language=lang.value,  # type: ignore[arg-type]
            response_type="emergency",
        )
        return {
            "decision": dec.model_dump(),
            "response_text": em_msg,
            "cards": [{"card_type": "emergency_alert", "message": em_msg}],
            "copilot_context": ctx_state,
            "updated_booking_state": booking_state,
            "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2),
        }

    t_low = clean_text.lower()

    # 2. Unsupported non-hospital or autonomous clinical advice guard
    is_public_or_patient = role_context in {"public", "patient", "receptionist"}
    if any(k in t_low for k in _UNSUPPORTED_OFFTOPIC_KEYWORDS) or (
        is_public_or_patient and any(k in t_low for k in _UNSUPPORTED_MEDICAL_KEYWORDS)
    ):
        msg = {
            AssistantLanguage.HINDI: "मैं केवल अस्पताल की सेवाओं, अपॉइंटमेंट, कतार, रिपोर्ट, फार्मेसी और बिलिंग में सहायता कर सकता हूँ। चिकित्सीय सलाह के लिए डॉक्टर से मिलें।",
            AssistantLanguage.GUJARATI: "હું માત્ર હોસ્પિટલની સેવાઓ, એપોઇન્ટમેન્ટ, કતાર, રિપોર્ટ, ફાર્मेસી અને બિલિંગમાં મદદ કરી શકું છું. તબીબી સલાહ માટે ડૉક્ટરને મળો.",
            AssistantLanguage.ENGLISH_INDIA: "I can assist with hospital appointments, doctors, queues, reports, pharmacy, and billing. Please consult a doctor for medical diagnosis or prescriptions.",
        }[lang]
        dec = UnifiedCopilotDecision(intent="unsupported_request", domain="general", language=lang.value, response_type="clarification")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": msg, "cards": [], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    # 3. Context-aware multi-turn slot/availability memory (e.g. "heart doctor" -> "tomorrow morning" -> "actually Friday after 12")
    hosp = db.get(Hospital, hospital_id)
    tz_name = hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata"
    dept_hit = _extract_department(clean_text)
    date_hit, hr_hit, time_pref_hit = _parse_date_and_time(clean_text, tz_name)
    if dept_hit:
        ctx_state["department"] = dept_hit
    if date_hit:
        ctx_state["requested_date"] = date_hit.isoformat()
    if hr_hit is not None:
        ctx_state["after_hour"] = hr_hit
    if time_pref_hit:
        ctx_state["time_preference"] = time_pref_hit

    is_avail_followup = bool(
        (any(k in t_low for k in ("available", "availability", "slot", "slots", "doctor", "doctors", "doctr", "doc", "specialist", "cardiolog", "cardio", "timings", "उपलब्ध", "डॉक्टर", "विशेषज्ञ", "परामर्श", "ઉપલબ્ધ", "ડૉક્ટર", "સ્લોટ", "સમય", "સલાહ"))
         or (ctx_state.get("department") and (date_hit is not None or hr_hit is not None or "actually" in t_low)))
        and role_context in {"public", "patient", "receptionist"}
        and not any(k in t_low for k in ("book ", "confirm", "cancel", "reschedule", "बुक", "બુક", "phone", "फोन", "ફોન", "visiting hours", "visiting schedule", "opd timings", "मुलाकात", "મુલાકાત", "address", "located", "location", "कहाँ", "ક્યાં", "स्थान", "સ્થળ"))
    )
    if is_avail_followup and ctx_state.get("department") and not ctx_state.get("requested_date"):
        q_msg = {
            AssistantLanguage.HINDI: f"क्या आप {ctx_state['department']} के डॉक्टर से आज या किसी अन्य दिन मिलना चाहेंगे?",
            AssistantLanguage.GUJARATI: f"શું તમે {ctx_state['department']} ના ડૉક્ટરને આજે કે બીજા કોઈ દિવસે મળવા માંગો છો?",
            AssistantLanguage.ENGLISH_INDIA: f"Would you like to see a {ctx_state['department']} doctor today or on another day?",
        }[lang]
        dec = UnifiedCopilotDecision(
            intent="clarify_availability_date",
            domain="appointments",
            language=lang.value,  # type: ignore[arg-type]
            entities={"department": ctx_state.get("department")},
            missing_fields=["requested_date"],
            clarification_required=True,
            response_type="clarification",
        )
        return {"decision": dec.model_dump(), "response_text": q_msg, "cards": [], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if is_avail_followup and (ctx_state.get("requested_date") or ctx_state.get("department")):
        req_date = date.fromisoformat(ctx_state["requested_date"]) if ctx_state.get("requested_date") else None
        avail = get_scheduling_doctor_availability(
            db,
            hospital_id=hospital_id,
            target_date=req_date,
            department_query=ctx_state.get("department"),
            after_hour=ctx_state.get("after_hour"),
        )
        docs = avail["available_doctors"]  # type: ignore[assignment]
        if not docs:
            msg = f"No {ctx_state.get('department') or ''} doctors have open slots on {avail['date']}."
        else:
            summary = "; ".join(f"{d['display_name']} ({', '.join(d['next_slots'])})" for d in docs)
            msg = f"Available on {avail['date']}: {summary}."
        dec = UnifiedCopilotDecision(
            intent="find_available_slots",
            domain="appointments",
            language=lang.value,  # type: ignore[arg-type]
            entities={"department": ctx_state.get("department"), "requested_date": str(avail["date"]), "time_preference": ctx_state.get("time_preference")},
            response_type="doctor_availability",
        )
        return {
            "decision": dec.model_dump(),
            "response_text": msg,
            "cards": [{"card_type": "doctor_availability", "date": avail["date"], "doctors": docs}],
            "copilot_context": ctx_state,
            "updated_booking_state": booking_state,
            "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2),
        }

    # 4. Authenticated Patient Context (Queue, Billing, Lab, Pharmacy scoped to tracking appointment)
    if role_context == "patient":
        if appointment_id is None or patient_id is None:
            raise HTTPException(status_code=401, detail={"code": "PATIENT_AUTH_REQUIRED", "message": "Tracking session required for private patient queries."})
        if any(k in t_low for k in ("bill", "invoice", "balance", "payment", "due", "paid", "बिल", "बकाया", "બિલ", "બાકી")):
            res = handle_patient_billing_voice_query(db, hospital_id=hospital_id, patient_id=patient_id, appointment_id=appointment_id, transcript=clean_text, language=lang.value)
            dec = UnifiedCopilotDecision(intent="get_patient_invoice_balance", domain="billing", language=lang.value, requires_authentication=True, response_type="invoice_summary")  # type: ignore[arg-type]
            return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "invoice_summary", "data": res}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}
        if any(k in t_low for k in ("lab", "report", "test", "लैब", "रिपोर्ट", "टेस्ट", "રિપોર્ટ", "લેબ")):
            res = handle_patient_lab_voice_query(db, hospital_id=hospital_id, patient_id=patient_id, appointment_id=appointment_id, transcript=clean_text, language=lang.value)
            dec = UnifiedCopilotDecision(intent="get_patient_lab_status", domain="laboratory", language=lang.value, requires_authentication=True, response_type="lab_status")  # type: ignore[arg-type]
            return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "lab_status", "data": res}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}
        if any(k in t_low for k in ("queue", "token", "turn", "wait", "कतार", "टोकन", "નંબર", "વારો", "કતાર", "ટોકન")):
            qe = db.scalar(select(QueueEntry).where(QueueEntry.hospital_id == hospital_id, QueueEntry.appointment_id == appointment_id))
            msg = f"Your queue token is {qe.token_number} (status: {qe.status})." if qe else "No active queue entry found for this appointment."
            dec = UnifiedCopilotDecision(intent="get_queue_position", domain="queue", language=lang.value, requires_authentication=True, response_type="queue_status")  # type: ignore[arg-type]
            return {"decision": dec.model_dump(), "response_text": msg, "cards": [{"card_type": "queue_status", "token": qe.token_number if qe else None, "status": qe.status if qe else None}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}
        if any(k in t_low for k in ("medicine", "prescription", "pharmacy", "दवा", "દવા")):
            po = db.scalar(select(PharmacyOrder).where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.appointment_id == appointment_id))
            msg = f"Your pharmacy order status is '{po.fulfillment_status}'." if po else "No pharmacy order is linked to this appointment yet."
            dec = UnifiedCopilotDecision(intent="get_prescription_status", domain="pharmacy", language=lang.value, requires_authentication=True, response_type="prescription_status")  # type: ignore[arg-type]
            return {"decision": dec.model_dump(), "response_text": msg, "cards": [{"card_type": "prescription_status", "status": po.fulfillment_status if po else None}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    # 5. Staff & Admin Contexts (strictly permission-checked!)
    if role_context == "admin":
        res = handle_admin_ai_query(db, hospital_id=hospital_id, permissions=permissions, transcript=clean_text, language=lang.value)
        dec = UnifiedCopilotDecision(intent=str(res["intent"]["intent"]), domain="admin", language=lang.value, requires_authentication=True, response_type="admin_metrics")  # type: ignore[arg-type,index]
        return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "admin_metrics", "data": res.get("data")}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if role_context == "inventory":
        if "inventory:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Inventory read permission required."})
        res = handle_authorized_inventory_voice_query(db, hospital_id=hospital_id, transcript=clean_text, language=lang.value)
        dec = UnifiedCopilotDecision(intent="inventory_query", domain="inventory", language=lang.value, requires_authentication=True, response_type="inventory_summary")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "inventory_summary", "data": res}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if role_context == "laboratory":
        if "laboratory:catalog:read" not in permissions and "laboratory:worklist:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Laboratory read permission required."})
        res = handle_staff_lab_voice_query(db, hospital_id=hospital_id, transcript=clean_text, language=lang.value)
        dec = UnifiedCopilotDecision(intent="laboratory_query", domain="laboratory", language=lang.value, requires_authentication=True, response_type="lab_status")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "lab_status", "data": res}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if role_context == "billing":
        if "billing:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Billing read permission required."})
        res = handle_staff_billing_voice_query(db, hospital_id=hospital_id, transcript=clean_text, language=lang.value)
        dec = UnifiedCopilotDecision(intent="billing_query", domain="billing", language=lang.value, requires_authentication=True, response_type="invoice_summary")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": res["response_text"], "cards": [{"card_type": "invoice_summary", "data": res}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if role_context == "pharmacist":
        if "prescriptions:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Pharmacy read permission required."})
        pending_rx = int(db.scalar(select(func.count(PharmacyOrder.pharmacy_order_id)).where(PharmacyOrder.hospital_id == hospital_id, PharmacyOrder.fulfillment_status.in_(["pending", "verified", "preparing"]))) or 0)
        msg = f"Pharmacy currently has {pending_rx} active pending/preparing prescription order(s)."
        dec = UnifiedCopilotDecision(intent="pharmacy_worklist_query", domain="pharmacy", language=lang.value, requires_authentication=True, response_type="prescription_status")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": msg, "cards": [{"card_type": "prescription_status", "pending_orders": pending_rx}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    if role_context == "doctor":
        if "clinical:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Clinical read permission required."})
        released_cnt = int(db.scalar(select(func.count(LaboratoryReport.report_id)).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.status.in_(["released", "amended"]))) or 0)
        msg = f"Doctor copilot ready. There are {released_cnt} released diagnostic report(s) available for authorized patient consultations."
        dec = UnifiedCopilotDecision(intent="doctor_clinical_summary", domain="doctor", language=lang.value, requires_authentication=True, response_type="lab_status")  # type: ignore[arg-type]
        return {"decision": dec.model_dump(), "response_text": msg, "cards": [{"card_type": "lab_status", "released_reports": released_cnt}], "copilot_context": ctx_state, "updated_booking_state": booking_state, "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2)}

    # 6. Public/Receptionist general hospital RAG, location, and 17-step booking via compiled LangGraph
    if role_context == "public" and any(
        k in t_low
        for k in (
            "collection",
            "revenue",
            "staff salary",
            "my lab report",
            "other patient",
            "मेडिकल रिकॉर्ड",
            "મેડિકલ રેકોર્ડ",
            "दूसरे मरीज",
            "બીજા દર્દી",
            "कलेक्शन",
            "કલેક્શન",
            "राजस्व",
            "આવક",
            "वेतन",
            "પગાર",
            "लैब रिपोर्ट",
            "લેબ રિપોર્ટ",
        )
    ):
        raise HTTPException(status_code=403, detail={"code": "UNAUTHORIZED_PUBLIC_QUERY", "message": "Authentication is required for private patient or hospital financial records."})

    # 6b. Public/Receptionist general hospital info (visiting hours, phone, address, OPD timings)
    is_booking_verb = any(k in t_low for k in ("book", "schedule", "reserve", "बुक", "બુક", "अपॉइंटमेंट", "એપોઇન્ટમેન્ટ")) and "visiting schedule" not in t_low
    if role_context in {"public", "patient", "receptionist"} and not is_booking_verb and any(
        k in t_low
        for k in (
            "visiting hours",
            "visiting schedule",
            "opening hours",
            "hospital hours",
            "opd hours",
            "opd timings",
            "opd का समय",
            "ઓપીડી સમય",
            "ઓપીડી ખુલવાનો",
            "ઓપીડી નો સમય",
            "ઓપીડી સમય અને સ્થળ",
            "phone",
            "contact",
            "address",
            "located",
            "location",
            "timings",
            "मिलने का समय",
            "फोन नंबर",
            "कहाँ स्थित",
            "खुलने का समय",
            "संपर्क",
            "पता और समय",
            "મુલાકાતનો સમય",
            "ફોન નંબર",
            "ક્યાં આવેલી",
            "ખુલવાનો સમય",
            "સંપર્ક",
            "સરનામું",
        )
    ):
        h_name = (getattr(hosp, "display_name", None) or getattr(hosp, "name", None) or "SayVia Hospital") if hosp else "SayVia Hospital"
        h_phone = (getattr(hosp, "contact_phone", None) or getattr(hosp, "phone", None) or "hospital reception desk") if hosp else "hospital reception desk"
        h_addr = (getattr(hosp, "location_text", None) or getattr(hosp, "address", None) or "main hospital campus") if hosp else "main hospital campus"
        msg = {
            AssistantLanguage.HINDI: f"{h_name} के ओपीडी व मिलने का समय सुबह 9:00 से शाम 5:00 बजे तक है। पता: {h_addr}। संपर्क फोन: {h_phone}।",
            AssistantLanguage.GUJARATI: f"{h_name} ના ઓપીડી અને મુલાકાતનો સમય સવારે 9:00 થી સાંજે 5:00 વાગ્યા સુધી છે. સરનામું: {h_addr}. સંપર્ક ફોન: {h_phone}.",
            AssistantLanguage.ENGLISH_INDIA: f"{h_name} OPD and visiting hours are 09:00 AM to 05:00 PM. Address: {h_addr}. Contact phone: {h_phone}.",
        }[lang]
        dec = UnifiedCopilotDecision(
            intent="hospital_info",
            domain="knowledge",
            language=lang.value,  # type: ignore[arg-type]
            response_type="knowledge_answer",
        )
        return {
            "decision": dec.model_dump(),
            "response_text": msg,
            "cards": [{"card_type": "knowledge_answer", "hospital_name": h_name, "phone": h_phone, "address": h_addr}],
            "copilot_context": ctx_state,
            "updated_booking_state": booking_state,
            "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2),
        }

    turn_res, updated_bs = await run_voice_turn_graph(
        text=clean_text,
        language=lang,
        db=db,
        settings=settings,
        history=history or [],
        llm_provider=llm_provider,
        booking_state=booking_state,
        has_voice_session=True,
    )
    is_booking = bool(turn_res.booking_metadata)
    extracted_ents = _extract_common_entities(clean_text, ctx_state)
    dec = UnifiedCopilotDecision(
        intent=turn_res.decision.intent.value,
        domain="appointments" if is_booking else "knowledge",
        language=turn_res.decision.detected_language.value,  # type: ignore[arg-type]
        entities=extracted_ents,
        clarification_required=turn_res.decision.clarification_required,
        requires_confirmation=bool(updated_bs and updated_bs.get("awaiting_confirmation")),
        response_type="slot_options" if is_booking else "knowledge_answer",
    )
    return {
        "decision": dec.model_dump(),
        "response_text": turn_res.decision.response_text,
        "cards": [],
        "copilot_context": ctx_state,
        "updated_booking_state": updated_bs,
        "turn_result": turn_res.model_dump(),
        "latency_ms": round((py_time.perf_counter() - t0) * 1000, 2),
    }
