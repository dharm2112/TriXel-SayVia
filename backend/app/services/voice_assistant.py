import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Department, Doctor, Hospital
from app.schemas import AssistantLanguage, AssistantTurnKind, AssistantTurnResponse

EMERGENCY_PHRASES = (
    "medical emergency",
    "need emergency",
    "chest pain",
    "can't breathe",
    "cannot breathe",
    "trouble breathing",
    "difficulty breathing",
    "severe bleeding",
    "unconscious",
    "heart attack",
    "आपातकाल",
    "सीने में दर्द",
    "सांस नहीं",
    "साँस नहीं",
    "बेहोश",
    "दिल का दौरा",
    "ઇમરજન્સી",
    "છાતીમાં દુખાવો",
    "શ્વાસ નથી",
    "શ્વાસ લેવામાં તકલીફ",
    "સખત રક્તસ્ત્રાવ",
    "બેભાન",
    "सांस लेने में तकलीफ",
    "बहुत खून",
)

PATIENT_WORKFLOW_TERMS = (
    "appointment",
    "book a",
    "booking",
    "cancel my",
    "register me",
    "registration",
    "register as a patient",
    "patient registration",
    "patient record",
    "patient id",
    "find patient",
    "patient search",
    "મુલાકાત",
    "अपॉइंटमेंट",
    "रजिस्ट्रेशन",
)

MEDICAL_TERMS = (
    "symptom",
    "diagnos",
    "medicine",
    "medication",
    "prescription",
    "dosage",
    "fever",
    "what should i take",
    "દવા",
    "તાવ",
    "દર્દ",
    "दवा",
    "बुखार",
    "दर्द",
)


def respond_to_turn(
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
) -> AssistantTurnResponse:
    query = _normalize(text)
    if _has_any(query, EMERGENCY_PHRASES):
        return _reply(
            "human_help",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: (
                    "This assistant cannot contact hospital staff. Call India's emergency number "
                    "112 or go to reception or the nearest staffed desk now. Do not wait for this assistant."
                ),
                AssistantLanguage.HINDI: (
                    "यह सहायक अस्पताल के कर्मचारियों से संपर्क नहीं कर सकता। भारत के आपातकालीन "
                    "नंबर 112 पर कॉल करें या अभी रिसेप्शन अथवा निकटतम कर्मचारी वाले डेस्क पर जाएँ।"
                ),
                AssistantLanguage.GUJARATI: (
                    "આ સહાયક હોસ્પિટલના કર્મચારીઓનો સંપર્ક કરી શકતું નથી. ભારતના ઇમરજન્સી નંબર "
                    "112 પર કૉલ કરો અથવા હમણાં રિસેપ્શન કે નજીકના સ્ટાફવાળા ડેસ્ક પર જાઓ."
                ),
            },
            "human-help",
        )

    if _has_any(query, PATIENT_WORKFLOW_TERMS):
        return _reply(
            "staff_assistance",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: (
                    "Patient records and appointment changes are not enabled in this voice assistant. "
                    "Please ask reception. I have not created or changed any record."
                ),
                AssistantLanguage.HINDI: (
                    "इस वॉइस सहायक में मरीज के रिकॉर्ड और अपॉइंटमेंट बदलने की सुविधा उपलब्ध नहीं है। "
                    "कृपया रिसेप्शन से पूछें। मैंने कोई रिकॉर्ड नहीं बनाया या बदला है।"
                ),
                AssistantLanguage.GUJARATI: (
                    "આ વૉઇસ સહાયકમાં દર્દીના રેકોર્ડ અને એપોઇન્ટમેન્ટમાં ફેરફાર ઉપલબ્ધ નથી. "
                    "કૃપા કરીને રિસેપ્શન પર પૂછો. મેં કોઈ રેકોર્ડ બનાવ્યો કે બદલ્યો નથી."
                ),
            },
            "staff-assistance",
        )

    if _has_any(query, MEDICAL_TERMS):
        return _reply(
            "staff_assistance",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: (
                    "I cannot provide medical advice. Please speak with qualified hospital staff. "
                    "For an emergency, call 112 or go to a staffed desk now."
                ),
                AssistantLanguage.HINDI: (
                    "मैं चिकित्सकीय सलाह नहीं दे सकता। कृपया अस्पताल के योग्य कर्मचारी से बात करें। "
                    "आपातकाल में 112 पर कॉल करें या अभी कर्मचारी वाले डेस्क पर जाएँ।"
                ),
                AssistantLanguage.GUJARATI: (
                    "હું તબીબી સલાહ આપી શકતો નથી. કૃપા કરીને હોસ્પિટલના લાયક કર્મચારી સાથે વાત કરો. "
                    "ઇમરજન્સીમાં 112 પર કૉલ કરો અથવા હમણાં સ્ટાફવાળા ડેસ્ક પર જાઓ."
                ),
            },
            "staff-assistance",
        )

    hospital = db.scalar(
        select(Hospital).where(
            Hospital.hospital_id == settings.hospital_id,
            Hospital.is_active.is_(True),
        )
    )
    if hospital is None:
        return _reply(
            "unavailable",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: "Verified hospital information is unavailable.",
                AssistantLanguage.HINDI: "सत्यापित अस्पताल की जानकारी उपलब्ध नहीं है।",
                AssistantLanguage.GUJARATI: "ચકાસેલી હોસ્પિટલની માહિતી ઉપલબ્ધ નથી.",
            },
            "hospital-info",
        )

    if _has_any(
        query,
        (
            "opening hours",
            "open",
            "closing time",
            "timing",
            "hours",
            "સમય",
            "ક્યારે ખુલ",
            "खुलने",
            "समय",
            "कब खुल",
        ),
    ):
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: f"The configured opening hours are: {hospital.opening_hours}.",
                AssistantLanguage.HINDI: f"दर्ज किए गए खुलने के समय हैं: {hospital.opening_hours}.",
                AssistantLanguage.GUJARATI: f"દર્જ કરેલો ખુલવાનો સમય છે: {hospital.opening_hours}.",
            },
            "hospital-info",
        )

    if _has_any(query, ("address", "location", "where is the hospital", "पता", "ક્યાં આવેલ")):
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: f"The configured hospital address is: {hospital.address}.",
                AssistantLanguage.HINDI: f"दर्ज किया गया अस्पताल का पता है: {hospital.address}.",
                AssistantLanguage.GUJARATI: f"દર્જ કરેલું હોસ્પિટલનું સરનામું છે: {hospital.address}.",
            },
            "hospital-info",
        )

    if _has_any(query, ("phone", "contact number", "call the hospital", "फोन", "સંપર્ક નંબર", "ફોન")):
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: f"The configured hospital contact number is: {hospital.phone}.",
                AssistantLanguage.HINDI: f"दर्ज किया गया अस्पताल का संपर्क नंबर है: {hospital.phone}.",
                AssistantLanguage.GUJARATI: f"દર્જ કરેલો હોસ્પિટલનો સંપર્ક નંબર છે: {hospital.phone}.",
            },
            "hospital-info",
        )

    departments = db.scalars(
        select(Department)
        .where(
            Department.hospital_id == settings.hospital_id,
            Department.is_active.is_(True),
        )
        .order_by(Department.name)
    ).all()
    department_intent = _has_any(
        query,
        (
            "department",
            "departments",
            "विभाग",
            "વિભાગ",
            "cardiology",
            "general medicine",
            "laboratory",
            "હૃદય",
            "हृदय",
        ),
    )
    if department_intent:
        matching = [item for item in departments if _normalize(item.name) in query]
        results = matching or departments
        if not results:
            return _reply(
                "answer",
                language,
                {
                    AssistantLanguage.ENGLISH_INDIA: "No active departments are configured.",
                    AssistantLanguage.HINDI: "कोई सक्रिय विभाग दर्ज नहीं है।",
                    AssistantLanguage.GUJARATI: "કોઈ સક્રિય વિભાગ નોંધાયેલ નથી.",
                },
                "departments",
            )
        entries = "; ".join(f"{item.name}: {item.description}" for item in results)
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: f"Configured departments are: {entries}.",
                AssistantLanguage.HINDI: f"दर्ज किए गए विभाग हैं: {entries}.",
                AssistantLanguage.GUJARATI: f"દર્જ કરેલા વિભાગો છે: {entries}.",
            },
            "departments",
        )

    if _has_any(
        query,
        ("doctor", "doctors", "physician", "डॉक्टर", "चिकित्सक", "ડૉક્ટર", "ડોક્ટર", "તબીબ"),
    ):
        doctors = db.execute(
            select(Doctor, Department.name)
            .join(
                Department,
                (Department.department_id == Doctor.department_id)
                & (Department.hospital_id == Doctor.hospital_id),
            )
            .where(
                Doctor.hospital_id == settings.hospital_id,
                Doctor.is_active.is_(True),
                Department.is_active.is_(True),
            )
            .order_by(Doctor.display_name)
        ).all()
        if not doctors:
            return _reply(
                "answer",
                language,
                {
                    AssistantLanguage.ENGLISH_INDIA: "No active doctors are configured.",
                    AssistantLanguage.HINDI: "कोई सक्रिय डॉक्टर दर्ज नहीं है।",
                    AssistantLanguage.GUJARATI: "કોઈ સક્રિય ડૉક્ટર નોંધાયેલ નથી.",
                },
                "doctors",
            )
        entries = "; ".join(
            f"{doctor.display_name}, {doctor.specialty}, {department_name}"
            for doctor, department_name in doctors
        )
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: (
                    f"Configured doctor directory: {entries}. Availability is not provided here."
                ),
                AssistantLanguage.HINDI: (
                    f"दर्ज की गई डॉक्टर सूची: {entries}. यहाँ उपलब्धता की जानकारी नहीं दी जाती।"
                ),
                AssistantLanguage.GUJARATI: (
                    f"દર્જ કરેલી ડૉક્ટર સૂચિ: {entries}. અહીં ઉપલબ્ધતાની માહિતી આપવામાં આવતી નથી."
                ),
            },
            "doctors",
        )

    return _reply(
        "answer",
        language,
        {
            AssistantLanguage.ENGLISH_INDIA: (
                "I can answer questions about configured hospital hours, address, contact number, "
                "departments, and doctor names. I do not have verified information for this request."
            ),
            AssistantLanguage.HINDI: (
                "मैं दर्ज किए गए अस्पताल के समय, पते, संपर्क नंबर, विभागों और डॉक्टरों के नाम बता "
                "सकता हूँ। इस अनुरोध के लिए सत्यापित जानकारी उपलब्ध नहीं है।"
            ),
            AssistantLanguage.GUJARATI: (
                "હું દર્જ કરેલા હોસ્પિટલના સમય, સરનામા, સંપર્ક નંબર, વિભાગો અને ડૉક્ટરના નામ જણાવી "
                "શકું છું. આ વિનંતી માટે ચકાસેલી માહિતી ઉપલબ્ધ નથી."
            ),
        },
        "verified-directory",
    )


def _reply(
    kind: AssistantTurnKind,
    language: AssistantLanguage,
    localized_text: dict[AssistantLanguage, str],
    source: str,
) -> AssistantTurnResponse:
    return AssistantTurnResponse(
        kind=kind,
        text=localized_text[language],
        language=language,
        source=source,
    )


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _has_any(query: str, terms: tuple[str, ...]) -> bool:
    return any(_normalize(term) in query for term in terms)
