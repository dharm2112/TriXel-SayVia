"""Phase 9 multilingual (EN/HI/GU) AI Administration Assistant grounded in deterministic analytics tools."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Hospital, Refund
from app.services.admin_analytics import (
    METRIC_DEFINITIONS,
    get_financial_analytics,
    get_laboratory_analytics,
    get_operations_analytics,
    get_pharmacy_inventory_analytics,
    get_scheduling_doctor_availability,
)


class AdminVoiceIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: str
    language: str = "en-IN"
    date_range: str = "today"
    department_id: str | None = None
    comparison_period: str | None = None
    requires_authentication: bool = True
    clarification_needed: bool = False
    clarification_prompt: str | None = None


_FORBIDDEN_MUTATION_KEYWORDS = (
    "disable employee",
    "suspend staff",
    "change role",
    "approve refund",
    "release report",
    "approve po",
    "approve purchase",
    "delete audit",
)


def extract_admin_intent(transcript: str, language: str = "en-IN") -> AdminVoiceIntent:
    t = transcript.strip().lower()
    lang = language or "en-IN"
    if any(ch in transcript for ch in ("અ", "આ", "ઇ", "ક", "ખ", "ગ", "ચ", "જ", "ટ", "દ", "પ", "વ", "સ", "હ")):
        lang = "gu-IN"
    elif any(ch in transcript for ch in ("अ", "आ", "इ", "क", "ख", "ग", "च", "ज", "ट", "द", "प", "म", "र", "स", "ह")):
        lang = "hi-IN"

    date_range = "today"
    comparison: str | None = None
    if any(k in t for k in ("yesterday", "कल", "ગઈકાલે")):
        date_range = "yesterday"
    elif any(k in t for k in ("last month", "previous month", "पिछले महीने", "ગયા મહિને")):
        date_range = "previous_month"
    elif any(k in t for k in ("this month", "current month", "इस महीने", "આ મહિને")):
        date_range = "current_month"
        if any(k in t for k in ("compare", "तुलना", "સરખામણી")):
            comparison = "previous_month"
    elif any(k in t for k in ("last 7", "week", "सप्ताह", "અઠવાડિયા")):
        date_range = "last_7_days"

    if any(k in t for k in _FORBIDDEN_MUTATION_KEYWORDS):
        return AdminVoiceIntent(intent="restricted_mutation", language=lang, date_range=date_range, comparison_period=comparison)
    if any(k in t for k in ("cash", "collection", "collections", "payment", "revenue", "invoice", "भुगतान", "कैश", "कलेक्शन", "राजस्व", "કલેક્શન", "ચુકવણી")):
        return AdminVoiceIntent(intent="get_hospital_collections", language=lang, date_range=date_range, comparison_period=comparison)
    if any(k in t for k in ("refund", "रिफंड", "રિફંડ")):
        return AdminVoiceIntent(intent="get_pending_refunds", language=lang, date_range=date_range)
    if any(k in t for k in ("wait", "waiting", "longest", "queue", "प्रतीक्षा", "इंतजार", "કતાર", "રાહ", "વિભાગ")):
        return AdminVoiceIntent(intent="get_department_wait_times", language=lang, date_range=date_range)
    if any(k in t for k in ("doctor", "doctors", "available", "डॉक्टर", "ડૉક્ટર")):
        return AdminVoiceIntent(intent="get_available_doctors", language=lang, date_range=date_range)
    if any(k in t for k in ("stock", "medicine", "inventory", "pharmacy", "दवा", "દવા", "સ્ટોક")):
        return AdminVoiceIntent(intent="get_low_stock_medicines", language=lang, date_range=date_range)
    if any(k in t for k in ("lab", "laboratory", "report", "reports", "प्रयोगशाला", "रिपोर्ट", "લેબોરેટરી", "રિપોર્ટ")):
        return AdminVoiceIntent(intent="get_pending_lab_reports", language=lang, date_range=date_range)
    if any(k in t for k in ("patient", "patients", "visited", "visits", "मरीज", "દર્દી", "દર્દીઓ")):
        return AdminVoiceIntent(intent="get_patient_visit_count", language=lang, date_range=date_range)
    if any(k in t for k in ("definition", "metric", "meaning", "formula")):
        return AdminVoiceIntent(intent="explain_metric_definition", language=lang, date_range=date_range)

    prompts = {
        "hi-IN": "कृपया स्पष्ट करें: क्या आप मरीजों की संख्या, प्रतीक्षा समय, भुगतान संग्रह, डॉक्टर उपलब्धता, स्टॉक या लैब रिपोर्ट के बारे में पूछ रहे हैं?",
        "gu-IN": "કૃપા કરીને સ્પષ્ટ કરો: શું તમે દર્દીઓની સંખ્યા, રાહ જોવાનો સમય, કલેક્શન, ડૉક્ટરની ઉપલબ્ધતા, સ્ટોક કે લેબ રિપોર્ટ વિશે પૂછી રહ્યા છો?",
        "en-IN": "Please clarify whether you would like patient visits, wait times, collections, doctor availability, low stock, or laboratory report counts.",
    }
    return AdminVoiceIntent(
        intent="clarification_required",
        language=lang,
        date_range=date_range,
        clarification_needed=True,
        clarification_prompt=prompts.get(lang, prompts["en-IN"]),
    )


def handle_admin_ai_query(
    db: Session,
    *,
    hospital_id: UUID,
    permissions: frozenset[str],
    transcript: str,
    language: str = "en-IN",
) -> dict[str, object]:
    intent_obj = extract_admin_intent(transcript, language=language)
    lang = intent_obj.language
    intent = intent_obj.intent

    if intent == "restricted_mutation":
        raise HTTPException(
            status_code=403,
            detail={"code": "AI_MUTATION_FORBIDDEN", "message": "Administrative mutations (staff, roles, refunds, POs, reports) require explicit UI confirmation, not AI execution."},
        )

    if intent == "clarification_required":
        return {"intent": intent_obj.model_dump(), "response_text": intent_obj.clarification_prompt, "data": None}

    if intent == "get_hospital_collections":
        if "analytics:financial:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Financial analytics permission required."})
        fin = get_financial_analytics(db, hospital_id=hospital_id, date_range=intent_obj.date_range)
        msg = {
            "hi-IN": f"अवधि ({fin['range']['start_date']} से {fin['range']['end_date']}): कुल बाहरी संग्रह ₹{fin['external_collections']} (नकद ₹{fin['cash_collections']}, डिजिटल ₹{fin['digital_collections']})।",
            "gu-IN": f"સમયગાળો ({fin['range']['start_date']} થી {fin['range']['end_date']}): કુલ બાહ્ય કલેક્શન ₹{fin['external_collections']} (રોકડ ₹{fin['cash_collections']}, ડિજિટલ ₹{fin['digital_collections']}).",
            "en-IN": f"For {fin['range']['start_date']} to {fin['range']['end_date']}: external collections ₹{fin['external_collections']} (cash ₹{fin['cash_collections']}, digital ₹{fin['digital_collections']}).",
        }
        return {"intent": intent_obj.model_dump(), "response_text": msg.get(lang, msg["en-IN"]), "data": fin}

    if intent == "get_pending_refunds":
        if "analytics:financial:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Financial analytics permission required."})
        cnt = int(db.scalar(select(func.count(Refund.refund_id)).where(Refund.hospital_id == hospital_id, Refund.status.in_(["requested", "approved"]))) or 0)
        return {"intent": intent_obj.model_dump(), "response_text": f"There are {cnt} pending refund request(s).", "data": {"pending_refunds": cnt}}

    if intent in {"get_patient_visit_count", "get_department_wait_times"}:
        if "analytics:operations:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Operations analytics permission required."})
        ops = get_operations_analytics(db, hospital_id=hospital_id, date_range=intent_obj.date_range)
        pats = ops["patients"]  # type: ignore[assignment]
        ap = ops["appointments"]  # type: ignore[assignment]
        qw = ops["queue_and_wait"]  # type: ignore[assignment]
        if intent == "get_department_wait_times":
            d_waits = [d for d in ops.get("department_wait_times", []) if d["avg_wait_minutes"] is not None]  # type: ignore[attr-defined]
            if d_waits:
                top = d_waits[0]
                top_name = str(top["department_name"])
                top_avg = str(top["avg_wait_minutes"])
            else:
                top_name, top_avg = "N/A", "N/A"
            avg_all = qw["avg_wait_minutes"] if qw["avg_wait_minutes"] is not None else "N/A"
            med_all = qw["median_wait_minutes"] if qw["median_wait_minutes"] is not None else "N/A"
            msg = {
                "gu-IN": f"સૌથી વધુ સરેરાશ રાહ જોવાનો સમય ધરાવતો વિભાગ: {top_name} ({top_avg} મિનિટ). એકંદર સરેરાશ: {avg_all} મિનિટ.",
                "hi-IN": f"सबसे अधिक औसत प्रतीक्षा समय वाला विभाग: {top_name} ({top_avg} मिनट)। कुल औसत: {avg_all} मिनट।",
                "en-IN": f"Longest average wait time: {top_name} at {top_avg} minutes (overall avg {avg_all} min, median {med_all} min).",
            }
            return {"intent": intent_obj.model_dump(), "response_text": msg.get(lang, msg["en-IN"]), "data": ops}
        msg = {
            "hi-IN": f"अवधि ({ops['range']['start_date']} से {ops['range']['end_date']}): {pats['unique_patients']} अद्वितीय मरीज और {ap['total_scheduled']} निर्धारित अपॉइंटमेंट।",
            "gu-IN": f"સમયગાળો ({ops['range']['start_date']} થી {ops['range']['end_date']}): {pats['unique_patients']} અનન્ય દર્દીઓ અને {ap['total_scheduled']} નિર્ધારિત એપોઇન્ટમેન્ટ.",
            "en-IN": f"For {ops['range']['start_date']} to {ops['range']['end_date']}: {pats['unique_patients']} unique patients and {ap['total_scheduled']} scheduled appointments.",
        }
        return {"intent": intent_obj.model_dump(), "response_text": msg.get(lang, msg["en-IN"]), "data": ops}

    if intent == "get_available_doctors":
        if "analytics:operations:read" not in permissions and "appointments:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Operations or appointments read permission required."})
        hosp = db.get(Hospital, hospital_id)
        tz = ZoneInfo(hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata")
        today_local = datetime.now(tz).date()
        t_low = transcript.lower()
        target_date = today_local
        if any(k in t_low for k in ("tomorrow", "कल", "આવતીકાલે")):
            target_date = today_local + timedelta(days=1)
        else:
            weekdays = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
            for wname, widx in weekdays.items():
                if wname in t_low:
                    delta = (widx - today_local.weekday()) % 7
                    target_date = today_local + timedelta(days=delta or 7)
                    break
        after_hr: int | None = None
        m_hr = re.search(r"after\s+(\d{1,2})\s*(am|pm)?", t_low)
        if m_hr:
            hr = int(m_hr.group(1))
            if m_hr.group(2) == "pm" and hr < 12:
                hr += 12
            after_hr = hr
        dept_q: str | None = None
        for kw, mapped in [("cardio", "cardio"), ("neuro", "neuro"), ("ortho", "ortho"), ("pediat", "pediat"), ("general", "general")]:
            if kw in t_low:
                dept_q = mapped
                break
        avail = get_scheduling_doctor_availability(db, hospital_id=hospital_id, target_date=target_date, department_query=dept_q, after_hour=after_hr)
        docs = avail["available_doctors"]  # type: ignore[assignment]
        if avail.get("is_holiday"):
            resp = f"{avail['date']} is a hospital holiday ({avail.get('holiday_name')}); no doctors are scheduled."
        elif not docs:
            resp = {
                "gu-IN": f"{avail['date']} ના રોજ કોઈ ડૉક્ટરના ઉપલબ્ધ સ્લોટ નથી.",
                "hi-IN": f"{avail['date']} को कोई डॉक्टर स्लॉट उपलब्ध नहीं है।",
                "en-IN": f"No doctors have available appointment slots on {avail['date']}.",
            }.get(lang, f"No doctors have available appointment slots on {avail['date']}.")
        else:
            summary = ", ".join(f"{d['display_name']} ({d['available_slots_count']} slots: {', '.join(d['next_slots'])})" for d in docs)
            resp = {
                "gu-IN": f"{avail['date']} ના રોજ ઉપલબ્ધ ડૉક્ટરો: {summary}.",
                "hi-IN": f"{avail['date']} को उपलब्ध डॉक्टर: {summary}।",
                "en-IN": f"Available doctors on {avail['date']}: {summary}.",
            }.get(lang, f"Available doctors on {avail['date']}: {summary}.")
        return {"intent": intent_obj.model_dump(), "response_text": resp, "data": avail}

    if intent == "get_low_stock_medicines":
        if "analytics:pharmacy:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Pharmacy/inventory analytics permission required."})
        pi = get_pharmacy_inventory_analytics(db, hospital_id=hospital_id)
        inv = pi["inventory"]  # type: ignore[assignment]
        return {
            "intent": intent_obj.model_dump(),
            "response_text": f"Inventory has {inv['low_stock_products']} low-stock product(s) and {inv['out_of_stock_products']} out-of-stock product(s).",
            "data": pi,
        }

    if intent == "get_pending_lab_reports":
        if "analytics:laboratory:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Laboratory analytics permission required."})
        lab = get_laboratory_analytics(db, hospital_id=hospital_id)
        return {
            "intent": intent_obj.model_dump(),
            "response_text": f"Laboratory has {lab['pending_review']} result(s) pending review and {lab['amendments_pending']} pending amendment(s).",
            "data": lab,
        }

    return {"intent": intent_obj.model_dump(), "response_text": "Metric definitions returned.", "data": METRIC_DEFINITIONS}
