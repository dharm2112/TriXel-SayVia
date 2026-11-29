from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    Patient,
)
from app.schemas import (
    ActionClass,
    ActionName,
    AssistantDecision,
    AssistantLanguage,
    AssistantTurnResult,
    ActionProposal,
    ExecutionStatus,
    Intent,
    LookupPlan,
    RetrievalPlan,
    SourceReference,
)
from app.services.audit import record_audit_event
from app.services.queue import allocate_queue_entry, get_queue_status_for_token
from app.services.voice_assistant import is_emergency_text
from app.services.ws_queue import queue_ws_manager

_BOOKING_TRIGGERS = (
    "book",
    "appointment",
    "schedule",
    "consult",
    "अपॉइंटमेंट",
    "बुक",
    "मुलाकात",
    "મુલાકાત",
    "બુક",
    "એપોઇન્ટમેન્ટ",
)

_QUEUE_TRIGGERS = (
    "queue",
    "token",
    "wait time",
    "waiting",
    "my turn",
    "status",
    "टोकन",
    "कतार",
    "बारी",
    "ટોકન",
    "લાઇન",
    "વારો",
)

_CANCEL_TRIGGERS = ("cancel", "stop", "never mind", "रद्द", "बंद", "રદ", "બંધ")
_CONFIRM_TRIGGERS = (
    "yes",
    "confirm",
    "book it",
    "ok",
    "okay",
    "sure",
    "haan",
    "ha",
    "हाँ",
    "हां",
    "कन्फर्म",
    "ठीक है",
    "હા",
    "કન્ફર્મ",
    "બરાબર",
)

_SYMPTOM_DEPT_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("heart", "cardio", "bp", "blood pressure", "palpitation", "chest discomfort", "દિલ", "હૃદય", "છાતી", "दिल", "हृदय", "सीने"),
        "Cardiology",
    ),
    (
        ("bone", "joint", "knee", "back", "fracture", "ortho", "હાડકા", "સાંધા", "ઘૂંટણ", "કમર", "हड्डी", "जोड़", "घुटने", "कमर"),
        "Orthopedics",
    ),
    (
        ("child", "baby", "kid", "pediatric", "બાળક", "બચ્ચા", "बच्चा", "बच्चे"),
        "Pediatrics",
    ),
    (
        ("skin", "rash", "itch", "derma", "allergy", "ચામડી", "ત્વચા", "ખંજવાળ", "त्वचा", "खुजली", "दाने"),
        "Dermatology",
    ),
    (
        ("headache", "migraine", "dizzy", "dizziness", "nerve", "neuro", "માથું", "ચક્કર", "सिरदर्द", "चक्कर", "नस"),
        "Neurology",
    ),
    (
        ("ear", "nose", "throat", "ent", "sinus", "tonsil", "કાન", "નાક", "ગળું", "कान", "नाक", "गला"),
        "ENT",
    ),
    (
        ("stomach", "digest", "digestion", "acidity", "gas", "abdomen", "gastro", "પેટ", "પાચન", "એસિડિટી", "पेट", "पाचन", "एसिडिटी"),
        "Gastroenterology",
    ),
    (
        ("fever", "weakness", "cold", "cough", "flu", "general", "તાવ", "નબળાઈ", "શરદી", "ઉધરસ", "बुखार", "कमजोरी", "सर्दी", "खांसी"),
        "General Medicine",
    ),
)

_ORDINAL_INDEX = {
    "1": 0,
    "one": 0,
    "first": 0,
    "पहला": 0,
    "पहले": 0,
    "પહેલા": 0,
    "પહેલો": 0,
    "2": 1,
    "two": 1,
    "second": 1,
    "दूसरा": 1,
    "दूसरे": 1,
    "બીજા": 1,
    "બીજો": 1,
    "3": 2,
    "three": 2,
    "third": 2,
    "तीसरा": 2,
    "तीसरे": 2,
    "ત્રીજા": 2,
    "ત્રીજો": 2,
}


def _msg(lang: AssistantLanguage, en: str, hi: str, gu: str) -> str:
    if lang == AssistantLanguage.HINDI:
        return hi
    if lang == AssistantLanguage.GUJARATI:
        return gu
    return en


def _make_result(
    *,
    lang: AssistantLanguage,
    text: str,
    intent: Intent = Intent.APPOINTMENT_WORKFLOW,
    action_class: ActionClass = ActionClass.READ_ONLY,
    exec_status: ExecutionStatus = ExecutionStatus.AWAITING_CLARIFICATION,
    booking_metadata: dict[str, object] | None = None,
    refs: list[SourceReference] | None = None,
) -> AssistantTurnResult:
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=lang,
            intent=intent,
            action_class=action_class,
            retrieval=RetrievalPlan(required=False, query=None),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            clarification_required=(exec_status == ExecutionStatus.AWAITING_CLARIFICATION),
            confirmation_required=False,
            response_text=text[:1000],
            safety_flags=[],
            human_escalation_required=False,
        ),
        source_references=refs or [],
        execution_status=exec_status,
        booking_metadata=booking_metadata,
    )


def _extract_mobile(text: str) -> str | None:
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in {"6", "7", "8", "9"}:
        return f"+91{digits}"
    if 10 <= len(digits) <= 13:
        return f"+{digits}"
    return None


def _extract_age(text: str) -> int | None:
    m = re.search(r"\b(\d{1,3})\b", text)
    if not m:
        return None
    age = int(m.group(1))
    if 1 <= age <= 120:
        return age
    return None


def _extract_name(text: str) -> str | None:
    cleaned = text.strip()
    for prefix in (
        "my name is",
        "i am",
        "this is",
        "name is",
        "मेरा नाम",
        "मैं",
        "મારું નામ",
        "હું",
    ):
        low = cleaned.lower()
        if low.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip(" .,:;।")
            break
    for suffix in ("हूँ", "हूं", "છે", "છું"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip(" .,:;।")
    if len(cleaned) >= 2 and not any(ch.isdigit() for ch in cleaned):
        return cleaned[:120]
    return None


def _match_department(db: Session, hospital_id: UUID, symptoms: str) -> tuple[UUID, str] | None:
    depts = db.scalars(
        select(Department)
        .where(Department.hospital_id == hospital_id, Department.is_active.is_(True))
        .order_by(Department.name.asc())
    ).all()
    if not depts:
        return None
    low = symptoms.lower()
    for dept in depts:
        if dept.name.lower() in low:
            return dept.department_id, dept.name
    for keywords, target_name in _SYMPTOM_DEPT_HINTS:
        if any(k in low for k in keywords):
            for dept in depts:
                if target_name.lower() in dept.name.lower():
                    return dept.department_id, dept.name
    for dept in depts:
        if "general" in dept.name.lower():
            return dept.department_id, dept.name
    return depts[0].department_id, depts[0].name


def _fetch_doctors_with_slots(
    db: Session,
    *,
    hospital_id: UUID,
    department_id: UUID,
    tz_name: str,
) -> list[dict[str, object]]:
    doctors = db.scalars(
        select(Doctor)
        .where(
            Doctor.hospital_id == hospital_id,
            Doctor.department_id == department_id,
            Doctor.is_active.is_(True),
        )
        .order_by(Doctor.display_name.asc())
    ).all()
    if not doctors:
        doctors = db.scalars(
            select(Doctor)
            .where(Doctor.hospital_id == hospital_id, Doctor.is_active.is_(True))
            .order_by(Doctor.display_name.asc())
        ).all()

    now_utc = datetime.now(timezone.utc)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    results: list[dict[str, object]] = []
    for doc in doctors:
        slots = db.scalars(
            select(AppointmentSlot)
            .where(
                AppointmentSlot.hospital_id == hospital_id,
                AppointmentSlot.doctor_id == doc.doctor_id,
                AppointmentSlot.status == "available",
                AppointmentSlot.starts_at >= now_utc - timedelta(minutes=5),
            )
            .order_by(AppointmentSlot.starts_at.asc())
            .limit(5)
        ).all()
        if not slots:
            continue
        slot_items = []
        for sl in slots:
            st = sl.starts_at if sl.starts_at.tzinfo else sl.starts_at.replace(tzinfo=timezone.utc)
            local_dt = st.astimezone(tz)
            slot_items.append(
                {
                    "slot_id": str(sl.slot_id),
                    "starts_at": st.isoformat(),
                    "label": local_dt.strftime("%d %b, %I:%M %p"),
                }
            )
        results.append(
            {
                "doctor_id": str(doc.doctor_id),
                "display_name": doc.display_name,
                "specialty": doc.specialty,
                "slots": slot_items,
            }
        )
    return results


def _match_doctor(text: str, candidates: list[dict[str, object]]) -> dict[str, object] | None:
    low = text.lower()
    for word, idx in _ORDINAL_INDEX.items():
        if re.search(rf"\b{re.escape(word)}\b", low) or word in low:
            if idx < len(candidates):
                return candidates[idx]
    for doc in candidates:
        name = str(doc["display_name"]).lower()
        tokens = [t for t in name.replace("dr.", "").split() if len(t) >= 3]
        if name in low or any(t in low for t in tokens):
            return doc
    if len(candidates) == 1 and any(w in low for w in ("yes", "ok", "haan", "હા", "हाँ")):
        return candidates[0]
    return None


def _match_slot(text: str, slots: list[dict[str, object]]) -> dict[str, object] | None:
    low = text.lower()
    for word, idx in _ORDINAL_INDEX.items():
        if re.search(rf"\b{re.escape(word)}\b", low) or word in low:
            if idx < len(slots):
                return slots[idx]
    for sl in slots:
        label = str(sl["label"]).lower()
        # Match hour/time e.g. "10:00", "10 am", "9:30"
        time_part = label.split(",")[-1].strip()
        hour_min = time_part.split()[0].lstrip("0")
        hour_only = hour_min.split(":")[0]
        if time_part in low or hour_min in low or re.search(rf"\b{re.escape(hour_only)}\b", low):
            return sl
    if len(slots) == 1 and any(w in low for w in ("yes", "ok", "haan", "હા", "हाँ")):
        return slots[0]
    return None


def _handle_queue_query(
    db: Session,
    *,
    hospital_id: UUID,
    text: str,
    lang: AssistantLanguage,
    state: dict[str, object],
) -> AssistantTurnResult:
    m = re.search(r"\b([A-Za-z]-?\d{2,4}|\d{3,4})\b", text)
    token_num = None
    if m:
        raw = m.group(1).upper()
        token_num = raw if "-" in raw else f"A-{raw}"
    elif state.get("last_token_number"):
        token_num = str(state["last_token_number"])

    appt_id_raw = state.get("last_appointment_id")
    appt_id = UUID(str(appt_id_raw)) if appt_id_raw and not m else None

    if not token_num and not appt_id:
        reply = _msg(
            lang,
            "Please tell me your queue token number, such as A-101, so I can check your live queue status.",
            "कृपया अपना टोकन नंबर बताएं, जैसे A-101, ताकि मैं आपकी लाइव कतार स्थिति बता सकूं।",
            "કૃપા કરીને તમારો ટોકન નંબર જણાવો, જેમ કે A-101, જેથી હું તમારી લાઇવ લાઇન સ્થિતિ જણાવી શકું.",
        )
        return _make_result(lang=lang, text=reply, booking_metadata={"queue_status": None})

    info = get_queue_status_for_token(
        db,
        hospital_id=hospital_id,
        token_number=token_num,
        appointment_id=appt_id,
    )
    if info is None:
        reply = _msg(
            lang,
            f"I could not find queue token {token_num}. Please check the token number and try again.",
            f"मुझे टोकन नंबर {token_num} नहीं मिला। कृपया सही टोकन नंबर बताएं।",
            f"મને ટોકન નંબર {token_num} મળ્યો નથી. કૃપા કરીને સાચો ટોકન નંબર જણાવો.",
        )
        return _make_result(lang=lang, text=reply, booking_metadata={"queue_status": None})

    serving = info["current_serving_token"] or _msg(lang, "none yet", "अभी कोई नहीं", "હજુ કોઈ નહીં")
    ahead = info["patients_ahead"]
    wait = info["estimated_wait_minutes"]
    reply = _msg(
        lang,
        f"Token {info['token_number']} with {info['doctor_name']} is currently {info['status']}. "
        f"Current serving token is {serving}. Patients ahead: {ahead}. Estimated wait: {wait} minutes.",
        f"{info['doctor_name']} के लिए आपका टोकन {info['token_number']} अभी {info['status']} स्थिति में है। "
        f"वर्तमान टोकन {serving} है। आपसे आगे {ahead} मरीज़ हैं। अनुमानित प्रतीक्षा समय {wait} मिनट है।",
        f"{info['doctor_name']} માટે તમારો ટોકન {info['token_number']} હાલમાં {info['status']} સ્થિતિમાં છે. "
        f"હાલ ચાલુ ટોકન {serving} છે. તમારી આગળ {ahead} દર્દીઓ છે. અંદાજિત રાહ સમય {wait} મિનિટ છે.",
    )
    return _make_result(
        lang=lang,
        text=reply,
        exec_status=ExecutionStatus.EXECUTED,
        booking_metadata={"queue_status": info},
        refs=[SourceReference(source_type="database", source_id="queue", title="Live hospital queue")],
    )


async def handle_voice_booking_or_queue_turn(
    *,
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    current_state: dict[str, object] | None,
) -> tuple[AssistantTurnResult, dict[str, object]] | None:
    """Handle voice-only appointment booking and live queue queries when active or triggered."""
    if is_emergency_text(text):
        return None

    state: dict[str, object] = dict(current_state or {})
    low = text.lower().strip()
    hospital_id = settings.hospital_id

    # Queue status query (works anytime, even outside active booking)
    if not state.get("active") and any(t in low for t in _QUEUE_TRIGGERS):
        res = _handle_queue_query(db, hospital_id=hospital_id, text=text, lang=language, state=state)
        return res, state

    # Start booking flow if triggered
    if not state.get("active"):
        if not any(t in low for t in _BOOKING_TRIGGERS):
            return None
        state = {
            "active": True,
            "step": "symptoms",
            "last_appointment_id": state.get("last_appointment_id"),
            "last_token_number": state.get("last_token_number"),
        }
        # If the user already mentioned symptoms in the opening sentence, capture them!
        if any(
            w in low
            for w in ("fever", "pain", "cough", "heart", "bone", "child", "skin", "बुखार", "दर्द", "તાવ", "દુખાવ")
        ):
            state["symptoms"] = text.strip()
            matched = _match_department(db, hospital_id, text)
            if matched:
                state["department_id"] = str(matched[0])
                state["department_name"] = matched[1]
            state["step"] = "name"
            reply = _msg(
                language,
                f"I can help you book an appointment for {state.get('department_name', 'General Medicine')}. "
                "May I have your full name, please?",
                f"मैं {state.get('department_name', 'General Medicine')} के लिए आपका अपॉइंटमेंट बुक करने में मदद कर सकता हूँ। "
                "कृपया अपना पूरा नाम बताएं।",
                f"હું {state.get('department_name', 'General Medicine')} માટે તમારી મુલાકાત બુક કરવામાં મદદ કરી શકું છું. "
                "કૃપા કરીને તમારું પૂરું નામ જણાવો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        reply = _msg(
            language,
            "I would be happy to book an appointment for you. Please tell me your health concern or symptoms.",
            "मैं आपका अपॉइंटमेंट बुक करने में खुशी से मदद करूँगा। कृपया अपनी स्वास्थ्य समस्या या लक्षण बताएं।",
            "હું તમારી મુલાકાત બુક કરવામાં મદદ કરીશ. કૃપા કરીને તમારી તકલીફ અથવા લક્ષણો જણાવો.",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    # Active booking flow: allow cancel anytime
    if any(t in low for t in _CANCEL_TRIGGERS):
        state["active"] = False
        state["step"] = "cancelled"
        reply = _msg(
            language,
            "Okay, I have cancelled this appointment booking request. How else can I help you?",
            "ठीक है, मैंने यह अपॉइंटमेंट बुकिंग प्रक्रिया रद्द कर दी है। मैं और क्या सहायता कर सकता हूँ?",
            "બરાબર, મેં આ મુલાકાત બુકિંગ પ્રક્રિયા રદ કરી છે. હું બીજી કઈ મદદ કરી શકું?",
        )
        return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

    step = str(state.get("step") or "symptoms")

    if step == "symptoms":
        state["symptoms"] = text.strip()
        matched = _match_department(db, hospital_id, text)
        if matched:
            state["department_id"] = str(matched[0])
            state["department_name"] = matched[1]
        state["step"] = "name"
        reply = _msg(
            language,
            f"Thank you. Based on what you shared, {state.get('department_name', 'General Medicine')} is suitable. "
            "What is your full name?",
            f"धन्यवाद। आपकी समस्या के अनुसार {state.get('department_name', 'General Medicine')} विभाग उपयुक्त है। "
            "कृपया अपना पूरा नाम बताएं।",
            f"આભાર. તમારી તકલીફ મુજબ {state.get('department_name', 'General Medicine')} વિભાગ યોગ્ય છે. "
            "તમારું પૂરું નામ શું છે?",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "name":
        name = _extract_name(text)
        if not name:
            reply = _msg(
                language,
                "Sorry, I didn't catch your name clearly. Please say your full name.",
                "माफ़ कीजिए, मैं आपका नाम ठीक से समझ नहीं पाया। कृपया अपना पूरा नाम बोलें।",
                "માફ કરશો, હું તમારું નામ સ્પષ્ટ સમજી શક્યો નહીં. કૃપા કરીને તમારું પૂરું નામ બોલો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state
        state["patient_name"] = name
        state["step"] = "age"
        reply = _msg(
            language,
            f"Thank you, {name}. How old are you?",
            f"धन्यवाद, {name}। आपकी उम्र क्या है?",
            f"આભાર, {name}. તમારી ઉંમર કેટલી છે?",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "age":
        age = _extract_age(text)
        if age is None:
            reply = _msg(
                language,
                "Please tell me your age in years, for example 32.",
                "कृपया अपनी उम्र वर्षों में बताएं, जैसे 32।",
                "કૃપા કરીને તમારી ઉંમર વર્ષમાં જણાવો, જેમ કે 32.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state
        state["patient_age"] = age
        state["step"] = "mobile"
        reply = _msg(
            language,
            "Please say your 10-digit mobile number.",
            "कृपया अपना 10 अंकों का मोबाइल नंबर बताएं।",
            "કૃપા કરીને તમારો 10 અંકનો મોબાઇલ નંબર જણાવો.",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "mobile":
        mobile = _extract_mobile(text)
        if mobile is None:
            reply = _msg(
                language,
                "I could not hear a valid 10-digit mobile number. Please repeat your 10-digit mobile number.",
                "मुझे 10 अंकों का सही मोबाइल नंबर नहीं मिला। कृपया अपना 10 अंकों का नंबर दोहराएं।",
                "મને 10 અંકનો માન્ય મોબાઇલ નંબર મળ્યો નથી. કૃપા કરીને તમારો 10 અંકનો નંબર ફરીથી બોલો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state
        state["patient_mobile"] = mobile

        hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
        tz_name = hospital.timezone if hospital else "Asia/Kolkata"
        dept_id = UUID(str(state["department_id"])) if state.get("department_id") else None
        if dept_id is None:
            matched = _match_department(db, hospital_id, str(state.get("symptoms", "")))
            dept_id = matched[0] if matched else uuid4()
        docs = _fetch_doctors_with_slots(db, hospital_id=hospital_id, department_id=dept_id, tz_name=tz_name)
        if not docs:
            state["active"] = False
            reply = _msg(
                language,
                "There are currently no open appointment slots in the database. Please speak with reception for walk-in assistance.",
                "फिलहाल डेटाबेस में कोई खाली अपॉइंटमेंट स्लॉट उपलब्ध नहीं है। कृपया वॉक-इन सहायता के लिए रिसेप्शन पर संपर्क करें।",
                "હાલમાં ડેટાબેઝમાં કોઈ ખાલી એપોઇન્ટમેન્ટ સ્લોટ ઉપલબ્ધ નથી. કૃપા કરીને રિસેપ્શનનો સંપર્ક કરો.",
            )
            return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

        state["candidate_doctors"] = docs
        state["step"] = "doctor"
        doc_list_text = ", ".join(
            f"{i + 1}. {d['display_name']} ({d['specialty']})" for i, d in enumerate(docs)
        )
        reply = _msg(
            language,
            f"Available doctors are: {doc_list_text}. Which doctor would you like to choose?",
            f"उपलब्ध डॉक्टर हैं: {doc_list_text}। आप किस डॉक्टर को चुनना चाहेंगे?",
            f"ઉપલબ્ધ ડૉક્ટરો છે: {doc_list_text}. તમે કયા ડૉક્ટરને પસંદ કરવા માંગો છો?",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "doctor":
        candidates = list(state.get("candidate_doctors") or [])
        chosen = _match_doctor(text, candidates)
        if chosen is None:
            names = ", ".join(str(d["display_name"]) for d in candidates)
            reply = _msg(
                language,
                f"Please say the name or number of one of the available doctors: {names}.",
                f"कृपया उपलब्ध डॉक्टरों में से किसी एक का नाम या नंबर बोलें: {names}।",
                f"કૃપા કરીને ઉપલબ્ધ ડૉક્ટરોમાંથી કોઈ એકનું નામ અથવા નંબર બોલો: {names}.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        state["doctor_id"] = chosen["doctor_id"]
        state["doctor_name"] = chosen["display_name"]
        state["doctor_specialty"] = chosen["specialty"]
        slots = list(chosen.get("slots") or [])
        state["candidate_slots"] = slots
        state["step"] = "slot"
        slot_text = ", ".join(f"{i + 1}. {s['label']}" for i, s in enumerate(slots))
        reply = _msg(
            language,
            f"Available slots for {chosen['display_name']} are: {slot_text}. Which date and time would you prefer?",
            f"{chosen['display_name']} के उपलब्ध समय हैं: {slot_text}। आप कौन-सा समय चुनना चाहेंगे?",
            f"{chosen['display_name']} માટે ઉપલબ્ધ સમય છે: {slot_text}. તમે કયો સમય પસંદ કરશો?",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "slot":
        slots = list(state.get("candidate_slots") or [])
        chosen_slot = _match_slot(text, slots)
        if chosen_slot is None:
            slot_text = ", ".join(f"{i + 1}. {s['label']}" for i, s in enumerate(slots))
            reply = _msg(
                language,
                f"Please select one of the available slots by saying its number or time: {slot_text}.",
                f"कृपया उपलब्ध समय का नंबर या समय बोलें: {slot_text}।",
                f"કૃપા કરીને ઉપલબ્ધ સમયમાંથી નંબર અથવા સમય બોલો: {slot_text}.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        state["slot_id"] = chosen_slot["slot_id"]
        state["slot_label"] = chosen_slot["label"]
        state["step"] = "confirm"
        reply = _msg(
            language,
            f"Please confirm your booking: Patient {state['patient_name']}, age {state['patient_age']}, "
            f"mobile {state['patient_mobile']}, with {state['doctor_name']} at {state['slot_label']}. "
            "Should I confirm this appointment?",
            f"कृपया अपनी बुकिंग की पुष्टि करें: मरीज़ {state['patient_name']}, उम्र {state['patient_age']}, "
            f"मोबाइल {state['patient_mobile']}, डॉक्टर {state['doctor_name']}, समय {state['slot_label']}। "
            "क्या मैं यह अपॉइंटमेंट कन्फर्म कर दूँ?",
            f"કૃપા કરીને તમારી બુકિંગની પુષ્ટિ કરો: દર્દી {state['patient_name']}, ઉંમર {state['patient_age']}, "
            f"મોબાઇલ {state['patient_mobile']}, ડૉક્ટર {state['doctor_name']}, સમય {state['slot_label']}. "
            "શું હું આ મુલાકાત કન્ફર્મ કરું?",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if step == "confirm":
        if not any(w in low for w in _CONFIRM_TRIGGERS):
            reply = _msg(
                language,
                "Please say 'Yes, confirm' to complete the booking, or say 'Cancel' to stop.",
                "कृपया बुकिंग पूरा करने के लिए 'हाँ, कन्फर्म' बोलें, या रद्द करने के लिए 'रद्द करें' बोलें।",
                "બુકિંગ પૂર્ણ કરવા માટે 'હા, કન્ફર્મ' બોલો અથવા રદ કરવા માટે 'રદ કરો' બોલો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        # Execute atomic booking + queue token allocation!
        slot_uuid = UUID(str(state["slot_id"]))
        doctor_uuid = UUID(str(state["doctor_id"]))
        patient_name = str(state["patient_name"]).strip()
        patient_age = int(state["patient_age"])
        patient_mobile = str(state["patient_mobile"])
        dob_year = max(1900, datetime.now(timezone.utc).year - patient_age)
        dob = date(dob_year, 1, 1)
        name_key = " ".join(patient_name.lower().split())

        claimed = db.execute(
            update(AppointmentSlot)
            .where(
                AppointmentSlot.hospital_id == hospital_id,
                AppointmentSlot.slot_id == slot_uuid,
                AppointmentSlot.doctor_id == doctor_uuid,
                AppointmentSlot.status == "available",
            )
            .values(status="booked")
        )
        if claimed.rowcount != 1:
            db.rollback()
            state["step"] = "slot"
            reply = _msg(
                language,
                "Sorry, that slot was just booked by someone else. Please choose another available time.",
                "माफ़ कीजिए, वह समय अभी-अभी बुक हो गया है। कृपया कोई अन्य उपलब्ध समय चुनें।",
                "માફ કરશો, તે સમય હમણાં જ બુક થઈ ગયો છે. કૃપા કરીને બીજો ઉપલબ્ધ સમય પસંદ કરો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        slot = db.scalar(select(AppointmentSlot).where(AppointmentSlot.slot_id == slot_uuid))
        patient = db.scalar(
            select(Patient).where(
                Patient.hospital_id == hospital_id,
                Patient.full_name_key == name_key,
                Patient.date_of_birth == dob,
                Patient.mobile_number == patient_mobile,
            )
        )
        if patient is None:
            patient = Patient(
                patient_id=uuid4(),
                hospital_id=hospital_id,
                full_name=patient_name,
                full_name_key=name_key,
                date_of_birth=dob,
                gender="prefer_not_to_say",
                mobile_number=patient_mobile,
                status="active",
            )
            db.add(patient)
            db.flush()

        appointment = Appointment(
            appointment_id=uuid4(),
            hospital_id=hospital_id,
            patient_id=patient.patient_id,
            doctor_id=doctor_uuid,
            slot_id=slot_uuid,
            starts_at=slot.starts_at,
            ends_at=slot.ends_at,
            status="confirmed",
            created_by_user_id=None,
        )
        db.add(appointment)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            state["step"] = "slot"
            reply = _msg(
                language,
                "That slot is no longer available. Please choose another time.",
                "यह समय अब उपलब्ध नहीं है। कृपया कोई अन्य समय चुनें।",
                "આ સમય હવે ઉપલબ્ધ નથી. કૃપા કરીને બીજો સમય પસંદ કરો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
        try:
            tz = ZoneInfo(hospital.timezone if hospital else "Asia/Kolkata")
        except Exception:
            tz = timezone.utc
        starts_utc = slot.starts_at if slot.starts_at.tzinfo else slot.starts_at.replace(tzinfo=timezone.utc)
        queue_date = starts_utc.astimezone(tz).date()

        queue_entry = allocate_queue_entry(
            db,
            hospital_id=hospital_id,
            appointment_id=appointment.appointment_id,
            doctor_id=doctor_uuid,
            patient_id=patient.patient_id,
            queue_date=queue_date,
        )
        record_audit_event(
            db,
            "appointment.voice_booked",
            "success",
            hospital_id=hospital_id,
            actor_user_id=None,
            target_type="appointment",
            target_id=appointment.appointment_id,
            details={"token_number": queue_entry.token_number},
            commit=False,
        )
        db.commit()

        from app.services.queue import get_public_queue_snapshot

        await queue_ws_manager.broadcast(
            hospital_id,
            get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=queue_date),
        )

        state["active"] = False
        state["step"] = "completed"
        state["last_appointment_id"] = str(appointment.appointment_id)
        state["last_token_number"] = queue_entry.token_number

        reply = _msg(
            language,
            f"Your appointment is confirmed! Your queue token is {queue_entry.token_number}, "
            f"with {state['doctor_name']} on {state['slot_label']}.",
            f"आपका अपॉइंटमेंट कन्फर्म हो गया है! आपका टोकन नंबर {queue_entry.token_number} है, "
            f"डॉक्टर {state['doctor_name']} के साथ {state['slot_label']} पर।",
            f"તમારી મુલાકાત કન્ફર્મ થઈ ગઈ છે! તમારો ટોકન નંબર {queue_entry.token_number} છે, "
            f"ડૉક્ટર {state['doctor_name']} સાથે {state['slot_label']} વાગ્યે.",
        )
        return (
            _make_result(
                lang=language,
                text=reply,
                action_class=ActionClass.TRANSACTION,
                exec_status=ExecutionStatus.EXECUTED,
                booking_metadata=state,
                refs=[SourceReference(source_type="database", source_id="appointment", title="Confirmed appointment & queue token")],
            ),
            state,
        )

    return None
