from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import re
import secrets
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    Location,
    Patient,
    PharmacyOrder,
    VoicePendingEmail,
)
from app.schemas import (
    ActionClass,
    ActionName,
    AssistantDecision,
    AssistantLanguage,
    AssistantTurnResult,
    ActionProposal,
    AppointmentStatus,
    ExecutionStatus,
    Intent,
    LookupPlan,
    RetrievalPlan,
    SourceReference,
)
from app.services.booking import (
    BookingConflictError,
    BookingNotFoundError,
    BookingValidationError,
    ProvisionalPatientInput,
    book_appointment_atomic,
    compute_voice_confirmation_hash,
    get_eligible_available_slots,
)
from app.services.queue import get_queue_status_for_token
from app.services.voice_assistant import is_emergency_text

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
    "turn arrived",
    "status",
    "ahead of me",
    "patients ahead",
    "people ahead",
    "running late",
    "delay",
    "delayed",
    "my number",
    "when should i arrive",
    "check in",
    "check-in",
    "tracking id",
    "lost my tracking",
    "stop email",
    "email alert",
    "email notification",
    "ईमेल",
    "ઈમેલ",
    "ट्रैकिंग",
    "ટ્રેકિંગ",
    "टोकन",
    "कतार",
    "बारी",
    "नंबर",
    "मरीज",
    "देर",
    "કતાર",
    "ટોકન",
    "લાઇન",
    "વારો",
    "નંબર",
    "આગળ",
    "મોડા",
    "kyare",
    "avse",
    "aage",
    "kitne",
)

_CANCEL_TRIGGERS = ("cancel", "stop", "never mind", "रद्द", "बंद", "રદ", "બંધ")
_UNCERTAIN_WAIT_TRIGGERS = (
    "maybe",
    "wait",
    "not sure",
    "hold on",
    "hang on",
    "शायद",
    "रुको",
    "पता नहीं",
    "કદાચ",
    "ઊભા રહો",
    "ખબર નથી",
)
_REPEAT_TRIGGERS = ("repeat", "say again", "pardon", "फिर से", "दोहराएं", "ફરીથી", "ફરી કહો")
_BACK_TRIGGERS = ("go back", "previous step", "वापस", "પાછા")
_CHANGE_PHONE_TRIGGERS = ("change phone", "change my phone", "change mobile", "change number", "wrong number", "नंबर बदल", "નંબર બદલ")
_CHANGE_DOCTOR_TRIGGERS = ("change doctor", "other doctor", "another doctor", "दूसरा डॉक्टर", "બીજા ડૉક્ટર")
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

_PENDING_EMAIL_TTL = timedelta(minutes=15)


def _hash_pending_ref(ref: str) -> str:
    return hashlib.sha256(ref.encode("utf-8")).hexdigest()


def _store_pending_email(
    db: Session,
    *,
    hospital_id: UUID,
    email: str,
    voice_session_id: UUID | None = None,
    appointment_id: UUID | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    db.execute(delete(VoicePendingEmail).where(VoicePendingEmail.expires_at <= now))
    ref = secrets.token_urlsafe(16)
    db.add(
        VoicePendingEmail(
            hospital_id=hospital_id,
            voice_session_id=voice_session_id,
            appointment_id=appointment_id,
            ref_token_hash=_hash_pending_ref(ref),
            email_value=email,
            expires_at=now + _PENDING_EMAIL_TTL,
        )
    )
    db.flush()
    return ref


def _pop_pending_email(
    db: Session,
    *,
    hospital_id: UUID,
    ref: object,
    voice_session_id: UUID | None = None,
) -> str | None:
    if not isinstance(ref, str) or not ref:
        return None
    now = datetime.now(timezone.utc)
    row = db.scalar(
        select(VoicePendingEmail).where(
            VoicePendingEmail.hospital_id == hospital_id,
            VoicePendingEmail.ref_token_hash == _hash_pending_ref(ref),
            VoicePendingEmail.consumed_at.is_(None),
        )
    )
    if row is None:
        return None
    if voice_session_id is not None and row.voice_session_id is not None and row.voice_session_id != voice_session_id:
        return None
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        db.delete(row)
        db.flush()
        return None
    email_val = row.email_value
    row.consumed_at = now
    db.flush()
    return email_val


def _peek_pending_email(
    db: Session,
    *,
    hospital_id: UUID,
    ref: object,
    voice_session_id: UUID | None = None,
) -> str | None:
    if not isinstance(ref, str) or not ref:
        return None
    now = datetime.now(timezone.utc)
    row = db.scalar(
        select(VoicePendingEmail).where(
            VoicePendingEmail.hospital_id == hospital_id,
            VoicePendingEmail.ref_token_hash == _hash_pending_ref(ref),
            VoicePendingEmail.consumed_at.is_(None),
        )
    )
    if row is None:
        return None
    if voice_session_id is not None and row.voice_session_id is not None and row.voice_session_id != voice_session_id:
        return None
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        return None
    return row.email_value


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


_INTERNAL_STATE_KEYS = frozenset({"confirm_idempotency_key", "_confirm_idempotency_key"})


def _public_booking_metadata(state: dict[str, object] | None) -> dict[str, object] | None:
    if state is None:
        return None
    return {k: v for k, v in state.items() if k not in _INTERNAL_STATE_KEYS}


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
        booking_metadata=_public_booking_metadata(booking_metadata),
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
    department_id: UUID | None,
    tz_name: str,
    patient_id: UUID | None = None,
) -> list[dict[str, object]]:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    eligible_rows = get_eligible_available_slots(
        db,
        hospital_id=hospital_id,
        department_id=department_id,
        patient_id=patient_id,
        limit=100,
    )
    if not eligible_rows and department_id is not None:
        eligible_rows = get_eligible_available_slots(
            db,
            hospital_id=hospital_id,
            department_id=None,
            patient_id=patient_id,
            limit=100,
        )

    grouped: dict[UUID, dict[str, object]] = {}
    for sl, doc, _dept_name in eligible_rows:
        entry = grouped.get(doc.doctor_id)
        if entry is None:
            entry = {
                "doctor_id": str(doc.doctor_id),
                "display_name": doc.display_name,
                "specialty": doc.specialty,
                "slots": [],
            }
            grouped[doc.doctor_id] = entry
        slot_list: list[dict[str, object]] = entry["slots"]  # type: ignore[assignment]
        if len(slot_list) >= 5:
            continue
        st = sl.starts_at if sl.starts_at.tzinfo else sl.starts_at.replace(tzinfo=timezone.utc)
        local_dt = st.astimezone(tz)
        slot_list.append(
            {
                "slot_id": str(sl.slot_id),
                "starts_at": st.isoformat(),
                "label": local_dt.strftime("%d %b, %I:%M %p"),
            }
        )

    return sorted(grouped.values(), key=lambda item: str(item["display_name"]))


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
    low = text.lower().strip()
    if any(k in low for k in ("lost", "forgot", "tracking id", "खो", "भूल", "ખોવા", "ભૂલી")):
        reply = _msg(
            lang,
            "If you lost your tracking reference, open the Track page and use email recovery if you verified an email, or ask reception to reissue a fresh tracking credential.",
            "यदि आपका ट्रैकिंग आईडी खो गया है, तो ट्रैक पेज पर सत्यापित ईमेल से रिकवरी करें या रिसेप्शन से नया ट्रैकिंग क्रेडेंशियल प्राप्त करें।",
            "જો તમારું ટ્રેકિંગ આઈડી ખોવાઈ ગયું હોય, તો ટ્રેક પેજ પર ચકાસાયેલ ઈમેલથી રિકવરી કરો અથવા રિસેપ્શન પાસેથી નવું ટ્રેકિંગ ક્રેડેન્શિયલ મેળવો.",
        )
        return _make_result(lang=lang, text=reply, exec_status=ExecutionStatus.EXECUTED)

    appt_id_raw = state.get("last_appointment_id")
    session_token_num = str(state["last_token_number"]) if state.get("last_token_number") else None

    if any(k in low for k in ("stop email", "unsubscribe", "stop alert", "ईमेल बंद", "ઈમેલ બંધ")):
        if not appt_id_raw:
            reply = _msg(
                lang,
                "Please open your private tracking page to manage or stop email notifications.",
                "ईमेल सूचनाएँ बंद करने के लिए कृपया अपना निजी ट्रैकिंग पेज खोलें।",
                "ઈમેલ સૂચનાઓ બંધ કરવા માટે કૃપા કરીને તમારું ખાનગી ટ્રેકિંગ પેજ ખોલો.",
            )
            return _make_result(lang=lang, text=reply)
        from app.services.notifications import update_notification_consent

        update_notification_consent(
            db,
            hospital_id=hospital_id,
            appointment_id=UUID(str(appt_id_raw)),
            consent_enabled=False,
        )
        reply = _msg(
            lang,
            "Email alerts have been turned off for your appointment.",
            "आपके अपॉइंटमेंट के लिए ईमेल सूचनाएँ बंद कर दी गई हैं।",
            "તમારી મુલાકાત માટે ઈમેલ સૂચનાઓ બંધ કરી દેવામાં આવી છે.",
        )
        return _make_result(lang=lang, text=reply, action_class=ActionClass.TRANSACTION, exec_status=ExecutionStatus.EXECUTED)

    m = re.search(r"\b([A-Za-z]-?\d{2,4}|\d{3,4})\b", text)
    spoken_token = None
    if m:
        raw = m.group(1).upper()
        spoken_token = raw if "-" in raw else f"A-{raw}"

    # Strict session-bound authorization: a public token alone cannot authorize private details
    if spoken_token and (not appt_id_raw or (session_token_num and spoken_token != session_token_num)):
        from app.services.queue import get_public_queue_snapshot

        snap = get_public_queue_snapshot(db, hospital_id=hospital_id)
        serving = snap.get("current_serving_token") or _msg(lang, "none yet", "अभी कोई नहीं", "હજુ કોઈ નહીં")
        reply = _msg(
            lang,
            f"The waiting room is currently serving token {serving} with {snap.get('waiting_count', 0)} waiting. "
            "For privacy, please use your private tracking reference on the Track page for appointment-specific details.",
            f"वर्तमान में टोकन {serving} चल रहा है। गोपनीयता के लिए, अपने अपॉइंटमेंट की जानकारी निजी ट्रैकिंग पेज पर देखें।",
            f"હાલમાં ટોકન {serving} ચાલુ છે. ગોપનીયતા માટે, તમારી મુલાકાતની વિગત ખાનગી ટ્રેકિંગ પેજ પર જુઓ.",
        )
        return _make_result(lang=lang, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata={"public_queue": snap})

    if not appt_id_raw:
        reply = _msg(
            lang,
            "Please open your private tracking page with your tracking reference, or book an appointment here first.",
            "कृपया अपने ट्रैकिंग नंबर के साथ निजी ट्रैकिंग पेज खोलें, या पहले यहाँ अपॉइंटमेंट बुक करें।",
            "કૃપા કરીને તમારા ટ્રેકિંગ નંબર સાથે ખાનગી ટ્રેકિંગ પેજ ખોલો, અથવા પહેલા અહીં મુલાકાત બુક કરો.",
        )
        return _make_result(lang=lang, text=reply, booking_metadata={"queue_status": None})

    appt_id = UUID(str(appt_id_raw))
    if any(k in low for k in ("check in", "check-in", "चेक इन", "ચેક ઇન")):
        from app.models import QueueEntry
        from app.services.queue import evaluate_checkin_eligibility

        q_entry = db.scalar(select(QueueEntry).where(QueueEntry.hospital_id == hospital_id, QueueEntry.appointment_id == appt_id))
        if q_entry is not None:
            elig = evaluate_checkin_eligibility(
                db,
                entry=q_entry,
                window_minutes=get_settings().queue_checkin_window_minutes,
                late_grace_minutes=get_settings().queue_checkin_late_grace_minutes,
            )
            if elig["allowed"]:
                reply = _msg(
                    lang,
                    "Check-in is open for your appointment. You can check in on your tracking page or at reception.",
                    "आपके अपॉइंटमेंट के लिए चेक-इन खुला है। आप ट्रैकिंग पेज या रिसेप्शन पर चेक-इन कर सकते हैं।",
                    "તમારી મુલાકાત માટે ચેક-ઇન ખુલ્લું છે. તમે ટ્રેકિંગ પેજ અથવા રિસેપ્શન પર ચેક-ઇન કરી શકો છો.",
                )
            else:
                reply = str(elig["message"] or "Check-in is not available yet.")
            return _make_result(lang=lang, text=reply, exec_status=ExecutionStatus.EXECUTED)

    info = get_queue_status_for_token(
        db,
        hospital_id=hospital_id,
        appointment_id=appt_id,
    )
    if info is None:
        reply = _msg(
            lang,
            "I could not find your queue entry. Please check with reception.",
            "मुझे आपकी कतार जानकारी नहीं मिली। कृपया रिसेप्शन पर संपर्क करें।",
            "મને તમારી કતારની માહિતી મળી નથી. કૃપા કરીને રિસેપ્શન પર સંપર્ક કરો.",
        )
        return _make_result(lang=lang, text=reply, booking_metadata={"queue_status": None})

    serving = info["current_serving_token"] or _msg(lang, "none yet", "अभी कोई नहीं", "હજુ કોઈ નહીં")
    ahead = info["patients_ahead"]
    wait_range = info.get("estimated_wait_range") or f"{info['estimated_wait_minutes']} min"
    if info.get("queue_paused"):
        reply = _msg(
            lang,
            f"Token {info['token_number']} with {info['doctor_name']} is currently paused. Current serving token is {serving}. Patients ahead: {ahead}.",
            f"{info['doctor_name']} की कतार अभी रुकी हुई है। आपका टोकन {info['token_number']} है, आपसे आगे {ahead} मरीज़ हैं।",
            f"{info['doctor_name']} ની કતાર હાલ રોકાયેલી છે. તમારો ટોકન {info['token_number']} છે, તમારી આગળ {ahead} દર્દીઓ છે.",
        )
    else:
        delay_note_en = f" Doctor delay: {info['delay_minutes']} min." if info.get("delay_minutes") else ""
        reply = _msg(
            lang,
            f"Token {info['token_number']} with {info['doctor_name']} is currently {info['status']}. "
            f"Current serving token is {serving}. Patients ahead: {ahead}. Estimated wait: {wait_range}.{delay_note_en}",
            f"{info['doctor_name']} के लिए आपका टोकन {info['token_number']} अभी {info['status']} स्थिति में है। "
            f"वर्तमान टोकन {serving} है। आपसे आगे {ahead} मरीज़ हैं। अनुमानित प्रतीक्षा समय {wait_range} है।",
            f"{info['doctor_name']} માટે તમારો ટોકન {info['token_number']} હાલમાં {info['status']} સ્થિતિમાં છે. "
            f"હાલ ચાલુ ટોકન {serving} છે. તમારી આગળ {ahead} દર્દીઓ છે. અંદાજિત રાહ સમય {wait_range} છે.",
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
    voice_session_id: UUID | None = None,
) -> tuple[AssistantTurnResult, dict[str, object]] | None:
    """Handle voice-only appointment booking and live queue queries when active or triggered."""
    if is_emergency_text(text):
        return None

    state: dict[str, object] = dict(current_state or {})
    low = text.lower().strip()
    hospital_id = settings.hospital_id

    # Operational pharmacy questions (non-clinical, deterministic, database-backed)
    if not state.get("active") and any(
        kw in low
        for kw in (
            "medicine ready",
            "medicines ready",
            "where is the pharmacy",
            "where should i collect",
            "reached the pharmacy",
            "remaining medicine",
            "pharmacy",
            "दवा तैयार",
            "मेडिकल स्टोर",
            "बाकी दवा",
            "दवा कहाँ",
            "पर्ची फार्मेसी",
            "દવા તૈયાર",
            "ફાર્મસી",
            "બાકીની દવા",
            "દવા ક્યાંથી",
            "પ્રિસ્ક્રિપ્શન ફાર્મસી",
        )
    ):
        if "where" in low or "कहाँ" in low or "ક્યાં" in low:
            locs = db.scalars(
                select(Location).where(Location.hospital_id == hospital_id, Location.is_active.is_(True))
            ).all()
            pharm_loc = next(
                (
                    loc
                    for loc in locs
                    if any(
                        kw in f"{loc.name} {loc.kind}".lower()
                        for kw in ("pharmacy", "medical store", "dispensary", "फार्मेसी", "ફાર્મસી")
                    )
                ),
                None,
            )
            if pharm_loc is not None:
                where_str = pharm_loc.floor_name or pharm_loc.name
                reply = _msg(
                    language,
                    f"The hospital pharmacy ({pharm_loc.name}) is located at {where_str}.",
                    f"अस्पताल की फार्मेसी ({pharm_loc.name}) {where_str} पर स्थित है।",
                    f"હોસ્પિટલની ફાર્મસી ({pharm_loc.name}) {where_str} ખાતે આવેલી છે.",
                )
            else:
                reply = _msg(
                    language,
                    "I couldn't confirm the pharmacy location. Please ask the reception desk.",
                    "मैं फार्मेसी का स्थान पक्का नहीं कर सका। कृपया रिसेप्शन डेस्क पर पूछें।",
                    "હું ફાર્મસીનું સ્થાન ચોક્કસ કહી શકતો નથી. કૃપા કરીને રિસેપ્શન ડેસ્ક પર પૂછો.",
                )
        else:
            appt_id_raw = state.get("last_appointment_id")
            po = (
                db.scalar(
                    select(PharmacyOrder)
                    .where(
                        PharmacyOrder.hospital_id == hospital_id,
                        PharmacyOrder.appointment_id == UUID(str(appt_id_raw)),
                        PharmacyOrder.fulfillment_status != "superseded",
                    )
                    .order_by(PharmacyOrder.created_at.desc())
                    .limit(1)
                )
                if appt_id_raw
                else None
            )
            if po is not None:
                status_map = {
                    "ready_for_collection": (
                        "Your pharmacy order is ready for collection at the hospital pharmacy.",
                        "आपका फार्मेसी ऑर्डर अस्पताल की फार्मेसी से लेने के लिए तैयार है।",
                        "તમારો ફાર્મસી ઓર્ડર હોસ્પિટલની ફાર્મસી પરથી લેવા માટે તૈયાર છે.",
                    ),
                    "partially_dispensed": (
                        "Your order is partially collected and remaining medicines are still pending at the pharmacy.",
                        "आपकी कुछ दवाइयाँ दे दी गई हैं और बाकी दवाइयाँ अभी फार्मेसी में बाकी हैं।",
                        "તમારી કેટલીક દવાઓ મળી ગઈ છે અને બાકીની દવાઓ હજુ ફાર્મસીમાં બાકી છે.",
                    ),
                    "dispensed": (
                        "All medicines for your prescription have already been collected.",
                        "आपकी पर्ची की सभी दवाइयाँ पहले ही दी जा चुकी हैं।",
                        "તમારા પ્રિસ્ક્રિપ્શનની બધી દવાઓ પહેલેથી જ આપી દેવામાં આવી છે.",
                    ),
                    "clarification_required": (
                        "Your prescription is under review with your doctor for clarification. Please check with pharmacy staff.",
                        "आपकी पर्ची स्पष्टीकरण के लिए डॉक्टर के पास समीक्षा में है। कृपया फार्मेसी स्टाफ से पूछें।",
                        "તમારું પ્રિસ્ક્રિપ્શન સ્પષ્ટતા માટે ડૉક્ટરની સમીક્ષા હેઠળ છે. કૃપા કરીને ફાર્મસી સ્ટાફને પૂછો.",
                    ),
                    "preparing": (
                        "Your medicines are currently being prepared at the hospital pharmacy.",
                        "अस्पताल की फार्मेसी में आपकी दवाइयाँ तैयार की जा रही हैं।",
                        "હોસ્પિટલની ફાર્મસીમાં તમારી દવાઓ તૈયાર કરવામાં આવી રહી છે.",
                    ),
                }
                en_t, hi_t, gu_t = status_map.get(
                    po.fulfillment_status,
                    (
                        "Your prescription has reached the pharmacy and is awaiting review.",
                        "आपकी पर्ची फार्मेसी में पहुँच गई है और समीक्षा की प्रतीक्षा में है।",
                        "તમારું પ્રિસ્ક્રિપ્શન ફાર્મસીમાં પહોંચી ગયું છે અને સમીક્ષાની રાહ જોઈ રહ્યું છે.",
                    ),
                )
                reply = _msg(language, en_t, hi_t, gu_t)
            else:
                reply = _msg(
                    language,
                    "You can check your live medicine preparation status on your private tracking page, or ask our pharmacy counter staff with your tracking reference.",
                    "आप अपने प्राइवेट ट्रैकिंग पेज पर दवा तैयार होने की स्थिति देख सकते हैं, या अपने ट्रैकिंग नंबर के साथ फार्मेसी काउंटर पर पूछ सकते हैं।",
                    "તમે તમારા પ્રાઈવેટ ટ્રેકિંગ પેજ પર દવા તૈયાર થવાની સ્થિતિ જોઈ શકો છો, અથવા તમારા ટ્રેકિંગ નંબર સાથે ફાર્મસી કાઉન્ટર પર પૂછી શકો છો.",
                )
        return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

    # Post-booking optional email prompt response
    if state.get("email_prompt_pending") and not state.get("active"):
        state["email_prompt_pending"] = False
        if re.search(r"\b(no|skip|later|nahi)\b", low) or any(w in low for w in ("नहीं", "ना", "ના")):
            reply = _msg(
                language,
                "Of course. You can follow your turn anytime using your tracking reference.",
                "ठीक है। आप अपने ट्रैकिंग नंबर से कभी भी अपनी बारी देख सकते हैं।",
                "ઠીક છે. તમે તમારા ટ્રેકિંગ નંબર વડે ગમે ત્યારે તમારો વારો જોઈ શકો છો.",
            )
            return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state
        if re.search(r"\b(yes|yeah|sure|ok|email|haan)\b", low) or any(w in low for w in ("हाँ", "हां", "હા")):
            state["active"] = True
            state["step"] = "email_input"
            reply = _msg(
                language,
                "Please type your email address, or spell it out (for example: name at gmail dot com).",
                "कृपया अपना ईमेल पता लिखें या बोलकर बताएं।",
                "કૃપા કરીને તમારું ઈમેલ સરનામું લખો અથવા બોલીને જણાવો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

    # Active email enrollment sub-flow (never calls external LLM)
    if state.get("active") and state.get("step") in {"email_input", "email_confirm", "email_otp"}:
        from app.services.notifications import (
            build_email_provider,
            normalize_spoken_email,
            request_email_verification,
            verify_email_otp,
        )
        from app.services.tracking import _mask_email

        appt_id_str = state.get("last_appointment_id")
        if not appt_id_str:
            state["active"] = False
            state["step"] = "completed"
            return None

        if any(w in low for w in ("skip", "cancel", "later", "छोड़", "रद्द", "છોડો", "રદ")):
            state["active"] = False
            state["step"] = "completed"
            _pop_pending_email(db, hospital_id=hospital_id, ref=state.pop("pending_email_ref", None), voice_session_id=voice_session_id)
            state.pop("pending_email", None)
            reply = _msg(
                language,
                "No problem. You can add or verify your email anytime on the tracking page.",
                "कोई बात नहीं। आप ट्रैकिंग पेज पर कभी भी अपना ईमेल जोड़ सकते हैं।",
                "વાંધો નહીં. તમે ટ્રેકિંગ પેજ પર ગમે ત્યારે તમારું ઈમેલ ઉમેરી શકો છો.",
            )
            return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

        cur_step = state.get("step")
        if cur_step == "email_input":
            try:
                norm_email = normalize_spoken_email(text)
            except HTTPException:
                reply = _msg(
                    language,
                    "That did not look like a valid email address. Please type or spell it again, or say skip.",
                    "यह सही ईमेल पता नहीं लगा। कृपया फिर से लिखें या 'छोड़ें' कहें।",
                    "આ માન્ય ઈમેલ સરનામું લાગતું નથી. કૃપા કરીને ફરી લખો અથવા 'છોડો' કહો.",
                )
                return _make_result(lang=language, text=reply, booking_metadata=state), state
            ref = _store_pending_email(
                db,
                hospital_id=hospital_id,
                email=norm_email,
                voice_session_id=voice_session_id,
                appointment_id=UUID(str(appt_id_str)),
            )
            state["pending_email_ref"] = ref
            masked = _mask_email(norm_email) or "your email"
            state["masked_email"] = masked
            state["step"] = "email_confirm"
            reply = _msg(
                language,
                f"I heard {masked}. Please confirm if that is correct, or say change or skip.",
                f"मैंने {masked} सुना। क्या यह सही है? कृपया हाँ, बदलें, या छोड़ें कहें।",
                f"મેં {masked} સાંભળ્યું. શું તે સાચું છે? કૃપા કરીને હા, બદલો અથવા છોડો કહો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        if cur_step == "email_confirm":
            if any(w in low for w in ("no", "change", "wrong", "नहीं", "बदल", "ના", "બદલ")):
                state["step"] = "email_input"
                _pop_pending_email(db, hospital_id=hospital_id, ref=state.pop("pending_email_ref", None), voice_session_id=voice_session_id)
                state.pop("pending_email", None)
                reply = _msg(
                    language,
                    "Okay, please enter or spell your email address again.",
                    "ठीक है, कृपया अपना ईमेल पता फिर से बताएं।",
                    "ઠીક છે, કૃપા કરીને તમારું ઈમેલ સરનામું ફરીથી જણાવો.",
                )
                return _make_result(lang=language, text=reply, booking_metadata=state), state
            if any(w in low for w in ("yes", "correct", "ok", "confirm", "haan", "हाँ", "हां", "હા", "સાચું")):
                raw_email = _peek_pending_email(
                    db,
                    hospital_id=hospital_id,
                    ref=state.get("pending_email_ref"),
                    voice_session_id=voice_session_id,
                ) or ""
                if not raw_email:
                    state["step"] = "email_input"
                    return _make_result(
                        lang=language,
                        text=_msg(
                            language,
                            "Your pending email session expired. Please enter your email address again, or say skip.",
                            "आपका ईमेल सत्र समाप्त हो गया। कृपया अपना ईमेल पता फिर से लिखें, या 'छोड़ें' कहें।",
                            "તમારું ઈમેલ સત્ર સમાપ્ત થયું છે. કૃપા કરીને ફરી ઈમેલ દાખલ કરો અથવા 'છોડો' કહો.",
                        ),
                        booking_metadata=state,
                    ), state
                provider = build_email_provider(settings)
                await request_email_verification(
                    db,
                    hospital_id=hospital_id,
                    appointment_id=UUID(str(appt_id_str)),
                    raw_email=raw_email,
                    consent_enabled=True,
                    locale=language.value,
                    email_provider=provider,
                )
                state["step"] = "email_otp"
                reply = _msg(
                    language,
                    "I have sent a 6-digit verification code to your email. Please enter it here, or say later to verify on the tracking page.",
                    "मैंने आपके ईमेल पर 6 अंकों का सत्यापन कोड भेजा है। कृपया उसे दर्ज करें, या बाद में सत्यापित करने के लिए 'छोड़ें' कहें।",
                    "મેં તમારા ઈમેલ પર 6 અંકનો ચકાસણી કોડ મોકલ્યો છે. કૃપા કરીને તે દાખલ કરો અથવા પછીથી ચકાસવા માટે 'છોડો' કહો.",
                )
                return _make_result(lang=language, text=reply, action_class=ActionClass.TRANSACTION, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

        if cur_step == "email_otp":
            if any(w in low for w in ("resend", "send again", "दोबारा", "ફરી")):
                raw_email = _peek_pending_email(
                    db,
                    hospital_id=hospital_id,
                    ref=state.get("pending_email_ref"),
                    voice_session_id=voice_session_id,
                )
                if raw_email:
                    provider = build_email_provider(settings)
                    await request_email_verification(
                        db,
                        hospital_id=hospital_id,
                        appointment_id=UUID(str(appt_id_str)),
                        raw_email=raw_email,
                        consent_enabled=True,
                        locale=language.value,
                        email_provider=provider,
                    )
                    reply = _msg(
                        language,
                        "I have sent a new 6-digit verification code. Please enter it here.",
                        "मैंने एक नया 6 अंकों का कोड भेजा है। कृपया उसे दर्ज करें।",
                        "મેં નવો 6 અંકનો કોડ મોકલ્યો છે. કૃપા કરીને તે દાખલ કરો.",
                    )
                    return _make_result(lang=language, text=reply, booking_metadata=state), state
            digits = re.sub(r"\D", "", text)
            if len(digits) == 6:
                try:
                    verify_email_otp(
                        db,
                        hospital_id=hospital_id,
                        appointment_id=UUID(str(appt_id_str)),
                        code=digits,
                    )
                    _pop_pending_email(db, hospital_id=hospital_id, ref=state.pop("pending_email_ref", None), voice_session_id=voice_session_id)
                    state["active"] = False
                    state["step"] = "completed"
                    reply = _msg(
                        language,
                        "Your email is verified and near-turn alerts are enabled!",
                        "आपका ईमेल सत्यापित हो गया है और कतार सूचनाएँ चालू हो गई हैं!",
                        "તમારો ઈમેલ ચકાસાઈ ગયો છે અને કતાર સૂચનાઓ શરૂ થઈ ગઈ છે!",
                    )
                    return _make_result(lang=language, text=reply, action_class=ActionClass.TRANSACTION, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state
                except HTTPException:
                    reply = _msg(
                        language,
                        "That code did not match or has expired. Please try again, or say skip to verify later.",
                        "यह कोड मेल नहीं खाया या समाप्त हो गया है। कृपया पुनः प्रयास करें या 'छोड़ें' कहें।",
                        "આ કોડ મળતો નથી અથવા સમય સમાપ્ત થયો છે. કૃપા કરીને ફરી પ્રયાસ કરો અથવા 'છોડો' કહો.",
                    )
                    return _make_result(lang=language, text=reply, booking_metadata=state), state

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

    # Active booking flow: allow cancel, uncertain/wait, repeat, and field corrections anytime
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

    if any(t in low for t in _UNCERTAIN_WAIT_TRIGGERS):
        reply = _msg(
            language,
            "No problem, take your time. Say 'Yes, confirm' when ready, or tell me what you would like to change.",
            "कोई बात नहीं, आराम से सोच लें। तैयार होने पर 'हाँ, कन्फर्म' बोलें या बताएं कि क्या बदलना है।",
            "કોઈ વાંધો નહીં, શાંતિથી વિચારો. તૈયાર હોવ ત્યારે 'હા, કન્ફર્મ' બોલો અથવા શું બદલવું છે તે જણાવો.",
        )
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if any(t in low for t in _REPEAT_TRIGGERS) and state.get("last_prompt"):
        return _make_result(lang=language, text=str(state["last_prompt"]), booking_metadata=state), state

    if any(t in low for t in _CHANGE_PHONE_TRIGGERS):
        state["step"] = "mobile"
        state.pop("confirm_idempotency_key", None)
        reply = _msg(
            language,
            "Of course. What 10-digit mobile number should I use?",
            "बिल्कुल। कृपया नया 10 अंकों का मोबाइल नंबर बताएं।",
            "ચોક્કસ. કૃપા કરીને નવો 10 અંકનો મોબાઇલ નંબર જણાવો.",
        )
        state["last_prompt"] = reply
        return _make_result(lang=language, text=reply, booking_metadata=state), state

    if any(t in low for t in _CHANGE_DOCTOR_TRIGGERS) and state.get("candidate_doctors"):
        state["step"] = "doctor"
        state.pop("doctor_id", None)
        state.pop("doctor_name", None)
        state.pop("slot_id", None)
        state.pop("slot_label", None)
        state.pop("candidate_slots", None)
        state.pop("confirm_idempotency_key", None)
        docs = list(state["candidate_doctors"])  # type: ignore[arg-type]
        doc_list_text = ", ".join(
            f"{i + 1}. {d['display_name']} ({d['specialty']})" for i, d in enumerate(docs)
        )
        reply = _msg(
            language,
            f"Of course. Available doctors are: {doc_list_text}. Which doctor would you like to choose?",
            f"बिल्कुल। उपलब्ध डॉक्टर हैं: {doc_list_text}। आप किस डॉक्टर को चुनना चाहेंगे?",
            f"ચોક્કસ. ઉપલબ્ધ ડૉક્ટરો છે: {doc_list_text}. તમે કયા ડૉક્ટરને પસંદ કરશો?",
        )
        state["last_prompt"] = reply
        return _make_result(lang=language, text=reply, booking_metadata=state), state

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
        state["confirm_idempotency_key"] = str(uuid4())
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
        # Never interpret uncertain/negated responses as confirmation!
        is_negated_confirm = any(neg in low for neg in ("no", "not", "don't", "नहीं", "मत", "ના", "નથી"))
        if is_negated_confirm or not any(w in low for w in _CONFIRM_TRIGGERS):
            attempts = int(state.get("confirm_clarification_attempts") or 0) + 1
            state["confirm_clarification_attempts"] = attempts
            if attempts >= 3:
                state["active"] = False
                state["step"] = "staff_handoff"
                reply = _msg(
                    language,
                    "I am having trouble confirming this booking. Please ask our reception desk and they will complete it for you.",
                    "मुझे यह बुकिंग कन्फर्म करने में कठिनाई हो रही है। कृपया हमारे रिसेप्शन डेस्क पर संपर्क करें, वे आपकी मदद करेंगे।",
                    "મને આ બુકિંગ કન્ફર્મ કરવામાં મુશ્કેલી પડી રહી છે. કૃપા કરીને અમારા રિસેપ્શન ડેस्क પર પૂછો.",
                )
                return _make_result(lang=language, text=reply, booking_metadata=state), state
            reply = _msg(
                language,
                "Please say 'Yes, confirm' to complete the booking, or say 'Cancel' to stop.",
                "कृपया बुकिंग पूरा करने के लिए 'हाँ, कन्फर्म' बोलें, या रद्द करने के लिए 'रद्द करें' बोलें।",
                "બુકિંગ પૂર્ણ કરવા માટે 'હા, કન્ફર્મ' બોલો અથવા રદ કરવા માટે 'રદ કરો' બોલો.",
            )
            return _make_result(lang=language, text=reply, booking_metadata=state), state

        # Execute atomic booking + queue token allocation via unified booking service!
        # Resolve idempotency BEFORE creating any provisional patient record.
        slot_uuid = UUID(str(state["slot_id"]))
        doctor_uuid = UUID(str(state["doctor_id"]))
        dept_uuid = UUID(str(state["department_id"])) if state.get("department_id") else None
        if dept_uuid is None:
            doc_row = db.scalar(
                select(Doctor).where(
                    Doctor.hospital_id == hospital_id,
                    Doctor.doctor_id == doctor_uuid,
                )
            )
            dept_uuid = doc_row.department_id if doc_row else uuid4()

        hospital = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id))
        try:
            tz = ZoneInfo(hospital.timezone if hospital else "Asia/Kolkata")
        except Exception:
            tz = timezone.utc
        local_today = datetime.now(tz).date()

        patient_name = str(state["patient_name"]).strip()
        patient_age = int(state["patient_age"])
        patient_mobile = str(state["patient_mobile"])
        name_key = " ".join(patient_name.lower().split())

        verified_patient_id = UUID(str(state["patient_id"])) if state.get("patient_id") else None
        idemp_key = str(state.get("confirm_idempotency_key") or uuid4())
        state["confirm_idempotency_key"] = idemp_key

        voice_fingerprint = compute_voice_confirmation_hash(
            hospital_id=hospital_id,
            voice_session_id=voice_session_id,
            full_name_key=name_key,
            reported_age_years=patient_age,
            mobile_number=patient_mobile,
            department_id=dept_uuid,
            doctor_id=doctor_uuid,
            slot_id=slot_uuid,
        )

        provisional_input = (
            None
            if verified_patient_id is not None
            else ProvisionalPatientInput(
                full_name=patient_name,
                full_name_key=name_key,
                reported_age_years=patient_age,
                age_observed_at=local_today,
                mobile_number=patient_mobile,
            )
        )

        try:
            booking = await book_appointment_atomic(
                db,
                hospital_id=hospital_id,
                patient_id=verified_patient_id,
                provisional_patient=provisional_input,
                department_id=dept_uuid,
                doctor_id=doctor_uuid,
                slot_id=slot_uuid,
                scope="voice",
                actor_user_id=None,
                initial_status=AppointmentStatus.CONFIRMED.value,
                idempotency_key=idemp_key,
                voice_session_id=voice_session_id,
                voice_fingerprint=voice_fingerprint,
                audit_action="appointment.voice_booked",
            )
        except (BookingConflictError, BookingNotFoundError, BookingValidationError) as exc:
            if exc.code == "IDEMPOTENCY_KEY_CONFLICT":
                state.pop("confirm_idempotency_key", None)
                reply = _msg(
                    language,
                    "Your booking details changed after confirmation started. Please choose your time slot again to confirm.",
                    "पुष्टि शुरू होने के बाद आपकी बुकिंग के विवरण बदल गए हैं। कृपया पुष्टि के लिए फिर से समय चुनें।",
                    "પુષ્ટિ શરૂ થયા પછી તમારી બુકિંગની વિગતો બદલાઈ ગઈ છે. કૃપા કરીને ફરીથી સમય પસંદ કરો.",
                )
                state["step"] = "slot"
                return _make_result(lang=language, text=reply, booking_metadata=state), state

            # Discard stale slot choice and fetch fresh eligible slots from DB!
            state.pop("slot_id", None)
            state.pop("slot_label", None)
            state.pop("confirm_idempotency_key", None)
            fresh_docs = _fetch_doctors_with_slots(
                db,
                hospital_id=hospital_id,
                department_id=dept_uuid,
                tz_name=hospital.timezone if hospital else "Asia/Kolkata",
                patient_id=verified_patient_id,
            )
            matching_doc = next(
                (d for d in fresh_docs if d["doctor_id"] == str(doctor_uuid)),
                None,
            )
            if matching_doc and matching_doc.get("slots") and exc.code not in {"DOCTOR_INACTIVE", "DEPARTMENT_INACTIVE", "HOSPITAL_INACTIVE"}:
                fresh_slots = list(matching_doc["slots"])  # type: ignore[arg-type]
                state["candidate_slots"] = fresh_slots
                state["step"] = "slot"
                slot_text = ", ".join(f"{i + 1}. {s['label']}" for i, s in enumerate(fresh_slots))
                if exc.code == "PATIENT_TIME_CONFLICT":
                    reply = _msg(
                        language,
                        f"You already have an appointment overlapping that time. Fresh available times for {state['doctor_name']} are: {slot_text}. Which would you prefer?",
                        f"उस समय के आसपास आपका पहले से एक अपॉइंटमेंट है। {state['doctor_name']} के नए उपलब्ध समय हैं: {slot_text}। आप कौन-सा समय चुनना चाहेंगे?",
                        f"તે સમયે તમારી પહેલેથી જ એક મુલાકાત છે. {state['doctor_name']} માટે નવા ઉપલબ્ધ સમય છે: {slot_text}. તમે કયો સમય પસંદ કરશો?",
                    )
                else:
                    reply = _msg(
                        language,
                        f"Sorry, that slot was just booked by someone else. Fresh available times for {state['doctor_name']} are: {slot_text}. Which would you prefer?",
                        f"माफ़ कीजिए, वह समय अभी किसी और ने बुक कर लिया है। {state['doctor_name']} के नए उपलब्ध समय हैं: {slot_text}। आप कौन-सा समय चुनना चाहेंगे?",
                        f"માફ કરશો, તે સમય હમણાં જ કોઈ બીજાએ બુક કરી લીધો છે. {state['doctor_name']} માટે નવા ઉપલબ્ધ સમય છે: {slot_text}. તમે કયો સમય પસંદ કરશો?",
                    )
                return _make_result(lang=language, text=reply, booking_metadata=state), state

            if fresh_docs and exc.code != "HOSPITAL_INACTIVE":
                prev_doc_name = state.get("doctor_name", "that doctor")
                state["candidate_doctors"] = fresh_docs
                state.pop("doctor_id", None)
                state.pop("doctor_name", None)
                state.pop("candidate_slots", None)
                state["step"] = "doctor"
                doc_list_text = ", ".join(
                    f"{i + 1}. {d['display_name']} ({d['specialty']})" for i, d in enumerate(fresh_docs)
                )
                reply = _msg(
                    language,
                    f"Sorry, {prev_doc_name} is no longer available for that slot. Other available doctors are: {doc_list_text}. Which doctor would you like to choose?",
                    f"माफ़ कीजिए, {prev_doc_name} उस समय के लिए उपलब्ध नहीं हैं। अन्य उपलब्ध डॉक्टर हैं: {doc_list_text}। आप किस डॉक्टर को चुनना चाहेंगे?",
                    f"માફ કરશો, {prev_doc_name} તે સમય માટે ઉપલબ્ધ નથી. અન્ય ઉપલબ્ધ ડૉક્ટરો છે: {doc_list_text}. તમે કયા ડૉક્ટરને પસંદ કરશો?",
                )
                return _make_result(lang=language, text=reply, booking_metadata=state), state

            state["active"] = False
            state["step"] = "no_slots"
            reply = _msg(
                language,
                "Sorry, no appointment slots are available right now. Please speak with reception for assistance.",
                "माफ़ कीजिए, फिलहाल कोई अपॉइंटमेंट स्लॉट उपलब्ध नहीं है। कृपया सहायता के लिए रिसेप्शन पर संपर्क करें।",
                "માફ કરશો, હાલ કોઈ એપોઇન્ટમેન્ટ સ્લોટ ઉપલબ્ધ નથી. કૃપા કરીને મદદ માટે રિસેપ્શન પર સંપર્ક કરો.",
            )
            return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.EXECUTED, booking_metadata=state), state

        state["active"] = False
        state["step"] = "completed"
        state["patient_id"] = str(booking.patient_id)
        state["last_appointment_id"] = str(booking.appointment.appointment_id)
        state["last_token_number"] = booking.token_number
        if booking.tracking_reference:
            state["tracking_reference"] = booking.tracking_reference
        state["hospital_name"] = hospital.name if hospital else "SayVia Hospital"
        state["email_prompt_pending"] = True

        # Deliver one-time tracking_secret ONLY in the immediate turn response metadata, NEVER in persisted state!
        response_metadata = dict(state)
        if booking.tracking_secret:
            response_metadata["tracking_secret"] = booking.tracking_secret

        reply = _msg(
            language,
            f"Your appointment is confirmed! Your queue token is {booking.token_number}, "
            f"with {state['doctor_name']} on {state['slot_label']}. "
            "Would you like an email alert when two patients are ahead of you? You can say yes or skip.",
            f"आपका अपॉइंटमेंट कन्फर्म हो गया है! आपका टोकन नंबर {booking.token_number} है, "
            f"डॉक्टर {state['doctor_name']} के साथ {state['slot_label']} पर। "
            "क्या आप अपनी बारी से पहले ईमेल सूचना चाहेंगे? आप हाँ या छोड़ें कह सकते हैं।",
            f"તમારી મુલાકાત કન્ફર્મ થઈ ગઈ છે! તમારો ટોકન નંબર {booking.token_number} છે, "
            f"ડૉક્ટર {state['doctor_name']} સાથે {state['slot_label']} વાગ્યે. "
            "તમારો વારો આવતા પહેલા ઈમેલ સૂચના જોઈએ છે? તમે હા અથવા છોડો કહી શકો છો.",
        )
        return (
            _make_result(
                lang=language,
                text=reply,
                action_class=ActionClass.TRANSACTION,
                exec_status=ExecutionStatus.EXECUTED,
                booking_metadata=response_metadata,
                refs=[SourceReference(source_type="database", source_id="appointment", title="Confirmed appointment & queue token")],
            ),
            state,
        )

    return None
