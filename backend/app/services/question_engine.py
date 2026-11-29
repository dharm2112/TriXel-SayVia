"""FE-09: Dynamic conversational question engine.

Asks at most one relevant clarifying question at a time in English, Hindi, or
Gujarati, adapts to user intent and previous turns, handles unclear answers
and user corrections, avoids redundant questions when sufficient info exists,
and never requests unnecessary sensitive information.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from app.schemas import AssistantLanguage

_CORRECTION_MARKERS = (
    "actually",
    "sorry",
    "i meant",
    "instead",
    "change to",
    "नहीं",
    "मेरा मतलब",
    "बदल",
    "નહીં",
    "મારો મતલબ",
    "બદલો",
)

_DEPARTMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "Cardiology": ("cardiology", "cardiac", "heart", "કાર્ડિયો", "કાર્ડિયોલોજી", "हार्ट", "कार्डियोलॉजी"),
    "Orthopedics": ("orthopedic", "orthopaedic", "bone", "joint", "ઓર્થોપેડિક", "ऑर्थोपेडिक"),
    "Pediatrics": ("pediatric", "paediatric", "child", "બાળ", "पीडियाट्रिक"),
    "General Medicine": ("general medicine", "physician", "opd", "જનરલ", "जनरल मेडिसिन"),
    "ENT": ("ent", "ear", "nose", "throat", "કાન", "नाक", "कान"),
    "Dental": ("dental", "tooth", "teeth", "ડેન્ટલ", "દાંત", "डेंटल"),
    "Ophthalmology": ("ophthalmology", "eye", "આંખ", "आँख"),
    "Radiology": ("radiology", "x-ray", "mri", "scan", "રેડિયોલોજી", "रेडियोलॉजी"),
    "Pharmacy": ("pharmacy", "medicine", "ફાર્મસી", "દવા", "फार्मेसी"),
}

_ORIGIN_MARKERS = (
    "from ",
    "at main entrance",
    "at reception",
    "near entrance",
    "मुख्य द्वार से",
    "रिसेप्शन से",
    "મુખ્ય પ્રવેશથી",
    "રિસેપ્શનથી",
)

_NAVIGATION_MARKERS = (
    "where is",
    "how do i get",
    "directions",
    "route",
    "way to",
    "floor",
    "कहाँ",
    "रास्ता",
    "दिशा",
    "ક્યાં",
    "રસ્તો",
    "માર્ગ",
)

_DOCTOR_MARKERS = (
    "doctor",
    "specialist",
    "physician",
    "consultant",
    "dr.",
    "डॉक्टर",
    "डૉક્ટર",
)

_TIMING_MARKERS = (
    "timing",
    "timings",
    "hours",
    "open",
    "visiting",
    "schedule",
    "समय",
    "સમય",
)

_VAGUE_ONLY = frozenset(
    {
        "help",
        "info",
        "information",
        "doctor",
        "doctors",
        "where",
        "route",
        "timings",
        "मदद",
        "जानकारी",
        "कहाँ",
        "મદદ",
        "માહિતી",
        "ક્યાં",
    }
)


@dataclass(frozen=True)
class ConversationContext:
    intent_topic: str
    department: str | None
    has_origin: bool
    correction_detected: bool
    is_unclear: bool
    user_context_summary: str | None


def _detect_department(text: str) -> str | None:
    lower = text.lower()
    for canonical, aliases in _DEPARTMENT_ALIASES.items():
        if any(alias in lower for alias in aliases):
            return canonical
    return None


def _detect_topic(text: str) -> str:
    lower = text.lower()
    if any(m in lower for m in _NAVIGATION_MARKERS):
        return "navigation"
    if any(m in lower for m in _DOCTOR_MARKERS):
        return "doctors"
    if any(m in lower for m in _TIMING_MARKERS):
        return "timings"
    return "general"


def extract_conversation_context(
    history: list[dict[str, str]],
    current_text: str,
) -> ConversationContext:
    """Extracts non-sensitive intent/slot state across history + current turn, respecting corrections."""
    department: str | None = None
    topic = "general"
    has_origin = False

    user_turns = [
        turn.get("text", "")
        for turn in history
        if turn.get("role", "user") == "user" and turn.get("text")
    ]

    for prev_text in user_turns:
        prev_dept = _detect_department(prev_text)
        if prev_dept:
            department = prev_dept
        prev_topic = _detect_topic(prev_text)
        if prev_topic != "general":
            topic = prev_topic
        if any(m in prev_text.lower() for m in _ORIGIN_MARKERS):
            has_origin = True

    lower_curr = current_text.lower().strip()
    correction_detected = any(m in lower_curr for m in _CORRECTION_MARKERS)
    curr_dept = _detect_department(current_text)
    if curr_dept:
        department = curr_dept
    elif correction_detected and "all" in lower_curr:
        department = None

    curr_topic = _detect_topic(current_text)
    if curr_topic != "general":
        topic = curr_topic

    if any(m in lower_curr for m in _ORIGIN_MARKERS):
        has_origin = True

    tokens = re.findall(r"[0-9A-Za-z\u0900-\u097F\u0A80-\u0AFF]+", lower_curr)
    is_unclear = len(tokens) == 0 or (
        len(tokens) <= 2 and lower_curr in _VAGUE_ONLY and department is None
    )

    summary_parts: list[str] = []
    if department:
        summary_parts.append(f"department={department}")
    if topic != "general":
        summary_parts.append(f"topic={topic}")
    if correction_detected:
        summary_parts.append("user_corrected_previous_turn=true")

    return ConversationContext(
        intent_topic=topic,
        department=department,
        has_origin=has_origin,
        correction_detected=correction_detected,
        is_unclear=is_unclear,
        user_context_summary=", ".join(summary_parts) if summary_parts else None,
    )


def build_contextual_query(text: str, context: ConversationContext) -> str:
    """Enriches follow-up RAG queries with prior non-sensitive department context."""
    clean = text.strip()
    if context.department and context.department.lower() not in clean.lower():
        return f"{context.department} {clean}"
    return clean


def next_clarifying_question(
    context: ConversationContext,
    language: AssistantLanguage,
    *,
    has_sufficient_grounding: bool,
) -> tuple[str, list[str]] | None:
    """Returns at most one non-sensitive clarifying question + missing_information list, or None."""
    if has_sufficient_grounding and not context.is_unclear:
        return None

    if context.intent_topic == "navigation" and not context.department:
        prompts = {
            AssistantLanguage.ENGLISH_INDIA: "Which hospital department or facility would you like directions to?",
            AssistantLanguage.HINDI: "आप अस्पताल के किस विभाग या सुविधा का रास्ता जानना चाहते हैं?",
            AssistantLanguage.GUJARATI: "તમે હોસ્પિટલના કયા વિભાગ અથવા સુવિધાનો રસ્તો શોધી રહ્યા છો?",
        }
        return prompts[language], ["destination_department"]

    if context.intent_topic == "doctors" and not context.department:
        prompts = {
            AssistantLanguage.ENGLISH_INDIA: "Which department or medical specialty doctor are you looking for?",
            AssistantLanguage.HINDI: "आप किस विभाग या विशेषज्ञ डॉक्टर की जानकारी चाहते हैं?",
            AssistantLanguage.GUJARATI: "તમે કયા વિભાગ અથવા નિષ્ણાત ડૉક્ટરની માહિતી શોધી રહ્યા છો?",
        }
        return prompts[language], ["department_specialty"]

    if context.is_unclear:
        prompts = {
            AssistantLanguage.ENGLISH_INDIA: (
                "Could you please tell me which hospital service you need help with — "
                "such as visiting hours, a department location, or a doctor?"
            ),
            AssistantLanguage.HINDI: (
                "कृपया बताएं कि आपको किस अस्पताल सेवा की जानकारी चाहिए — "
                "जैसे मिलने का समय, विभाग का स्थान, या डॉक्टर?"
            ),
            AssistantLanguage.GUJARATI: (
                "કૃપા કરીને જણાવો કે તમને હોસ્પિટલની કઈ માહિતી જોઈએ છે — "
                "જેમ કે મુલાકાતનો સમય, વિભાગનું સ્થાન, કે ડૉક્ટર?"
            ),
        }
        return prompts[language], ["hospital_topic"]

    return None
