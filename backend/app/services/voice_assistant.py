from collections import OrderedDict
import heapq
import re
from threading import Lock
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Department, Doctor, Hospital, Location, NavigationEdge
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
    "chest tightness",
    "fainting",
    "खून बह रहा",
    "रक्तस्राव",
    "सीने में जकड़न",
    "છાતીમાં જકડામણ",
    "सांस न ले पाने",
    "ભારે રક્તસ્રાવ",
    "રક્તસ્ત્રાવ",
)

PATIENT_WORKFLOW_TERMS = (
    "appointment",
    "book a",
    "booking",
    "cancel my",
    "change my appointment",
    "reschedule",
    "register me",
    "registration",
    "register as a patient",
    "patient registration",
    "patient record",
    "patient id",
    "find patient",
    "patient search",
    "see a heart doctor",
    "see a doctor",
    "doctor ko dikhana",
    "doctor se milna",
    "डॉक्टर को दिखाना",
    "डॉक्टर से मिलना",
    "appointment chahiye",
    "doctor ne malvu",
    "ડૉક્ટરને મળવું",
    "મુલાકાત",
    "એપોઇન્ટમેન્ટ",
    "अपॉइंटमेंट",
    "रजिस्ट्रेशन",
    "बुकिंग",
    "બુકિંગ",
)

NEGATED_BOOKING_TERMS = (
    "don't book",
    "do not book",
    "not book",
    "book mat",
    "mat karna",
    "मत करना",
    "बुक मत",
    "નથી કરાવવું",
    "બુક નથી",
)

MEDICAL_TERMS = (
    "symptom",
    "diagnos",
    "medicine",
    "medication",
    "prescription",
    "dosage",
    "tablet",
    "treatment",
    "fever",
    "what should i take",
    "डेंगू",
    "मलेरिया",
    "बीमारी",
    "इलाज",
    "દવા",
    "તાવ",
    "દર્દ",
    "બીમારી",
    "સારવાર",
    "મલેરિયા",
    "મેલેરિયા",
    "ડેન્ગ્યુ",
    "दवा",
    "बुखार",
    "दर्द",
)

_CONVERSATION_LOCK = Lock()
_CONVERSATION_TURNS: OrderedDict[UUID, list[str]] = OrderedDict()
MAX_SESSION_TURNS = 10
MAX_CONVERSATION_SESSIONS = 1000


def clear_conversation(session_id: UUID) -> None:
    with _CONVERSATION_LOCK:
        _CONVERSATION_TURNS.pop(session_id, None)


def _remember_turn(session_id: UUID | None, text: str) -> None:
    if session_id is None:
        return
    with _CONVERSATION_LOCK:
        turns = _CONVERSATION_TURNS.get(session_id)
        if turns is None:
            if len(_CONVERSATION_TURNS) >= MAX_CONVERSATION_SESSIONS:
                _CONVERSATION_TURNS.popitem(last=False)
            turns = []
            _CONVERSATION_TURNS[session_id] = turns
        else:
            _CONVERSATION_TURNS.move_to_end(session_id)
        turns.append(text.strip())
        if len(turns) > MAX_SESSION_TURNS:
            del turns[:-MAX_SESSION_TURNS]


_EMERGENCY_COOCCURRENCE = (
    ("chest", "pain"),
    ("सीने", "दर्द"),
    ("છાતી", "દુખાવ"),
)


def is_emergency_text(text: str) -> bool:
    normalized = _normalize(text)
    if _has_any(normalized, EMERGENCY_PHRASES):
        return True
    return any(a in normalized and b in normalized for a, b in _EMERGENCY_COOCCURRENCE)


def is_medical_advice_text(text: str) -> bool:
    # Exclude the hospital department name "general medicine" from medication advice triggers.
    sanitized = _normalize(text).replace("general medicine", " ")
    for term in MEDICAL_TERMS:
        norm_term = _normalize(term)
        if not norm_term.isascii():
            # Require start boundary for short Indic words so e.g. "બતાવો" doesn't match "તાવ".
            if re.search(rf"(?<![\u0900-\u097F\u0A80-\u0AFF]){re.escape(norm_term)}", sanitized):
                return True
        elif norm_term in sanitized:
            return True
    return False


def respond_to_turn(
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    session_id: UUID | None = None,
) -> AssistantTurnResponse:
    query = _normalize(text)
    _remember_turn(session_id, text)
    navigation_intent = _has_any(
        query,
        (
            "where is",
            "way to",
            "directions",
            "direction",
            "route",
            "navigate",
            "how to reach",
            "how do i reach",
            "kahan hai",
            "kidhar hai",
            "kya chhe",
            "kya che",
            "rasta",
            "kaise jaye",
            "રસ્તો",
            "ક્યાં છે",
            "ક્યાં",
            "दिशा",
            "रास्ता",
            "कैसे जाए",
            "कहाँ है",
        ),
    )

    if re.search(r"\bhi\b", query) or _has_any(
        query,
        ("hello", "good morning", "good afternoon", "namaste", "namaskar", "नमस्ते", "नमस्कार", "હેલો", "નમસ્કાર"),
    ):
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: "Hello. I can help with verified hospital hours, departments, doctors, and directions. How can I help?",
                AssistantLanguage.HINDI: "नमस्ते। मैं सत्यापित अस्पताल समय, विभाग, डॉक्टर और दिशा बताने में मदद कर सकता हूँ। मैं आपकी क्या सहायता करूँ?",
                AssistantLanguage.GUJARATI: "નમસ્કાર. હું ચકાસેલા હોસ્પિટલનો સમય, વિભાગો, ડૉક્ટર અને દિશા અંગે મદદ કરી શકું છું. હું કેવી રીતે મદદ કરું?",
            },
            "greeting",
        )
    if is_emergency_text(query):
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

    if _has_any(query, NEGATED_BOOKING_TERMS):
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: "Understood, I will not book an appointment yet. Let me know when you are ready.",
                AssistantLanguage.HINDI: "ठीक है, मैं अभी अपॉइंटमेंट बुक नहीं करूँगा। जब आप तैयार हों तब बताएं।",
                AssistantLanguage.GUJARATI: "બરાબર, હું અત્યારે મુલાકાત બુક નહીં કરું. તમે તૈયાર હોવ ત્યારે જણાવજો.",
            },
            "greeting",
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

    if is_medical_advice_text(query):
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
            "કાર્ડિયોલોજી",
            "કાર્ડિયો",
            "कार्डियोलॉजी",
        ),
    )

    if not department_intent and _has_any(
        query,
        (
            "opening hours",
            "open",
            "closing time",
            "timing",
            "hours",
            "સમય",
            "ક્યારે ખુલ",
            "ખુલ્લું",
            "ખુલે",
            "खुलने",
            "खुला",
            "समय",
            "कब खुल",
            "कब बंद",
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
    if department_intent and not navigation_intent:
        matching = [
            item
            for item in departments
            if re.search(rf"\b{re.escape(_normalize(item.name))}\b", query)
        ]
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

    if not navigation_intent and _has_any(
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

    if navigation_intent:
        locations = db.scalars(
            select(Location)
            .where(
                Location.hospital_id == settings.hospital_id,
                Location.is_active.is_(True),
            )
            .order_by(Location.name)
        ).all()
        destination = next(
            (
                location
                for location in locations
                if _normalize(location.name).replace("demo ", "") in query
            ),
            None,
        )
        if destination is None:
            return _reply(
                "answer",
                language,
                {
                    AssistantLanguage.ENGLISH_INDIA: (
                        "Please choose or say a configured destination, such as Reception, Cardiology, Laboratory, or Pharmacy."
                    ),
                    AssistantLanguage.HINDI: (
                        "कृपया रिसेप्शन, हृदय विभाग, प्रयोगशाला या फार्मेसी जैसे दर्ज गंतव्य का नाम बताएँ।"
                    ),
                    AssistantLanguage.GUJARATI: (
                        "કૃપા કરીને રિસેપ્શન, કાર્ડિયોલૉજી, લેબોરેટરી અથવા ફાર્મસી જેવા દર્જ કરેલા સ્થળનું નામ કહો."
                    ),
                },
                "navigation",
            )

        origin = next(
            (location for location in locations if "main entrance" in _normalize(location.name)),
            None,
        )
        if origin is None:
            origin = locations[0] if locations else None
        route = _find_configured_route(db, settings, origin, destination) if origin else None
        if route is None:
            return _reply(
                "unavailable",
                language,
                {
                    AssistantLanguage.ENGLISH_INDIA: "No configured route is available for that destination.",
                    AssistantLanguage.HINDI: "उस गंतव्य के लिए कोई दर्ज मार्ग उपलब्ध नहीं है।",
                    AssistantLanguage.GUJARATI: "તે સ્થળ માટે કોઈ દર્જ કરેલ માર્ગ ઉપલબ્ધ નથી.",
                },
                "navigation",
            )

        step_names = " -> ".join(location.name for location in route)
        return _reply(
            "answer",
            language,
            {
                AssistantLanguage.ENGLISH_INDIA: f"The configured demo route is: {step_names}.",
                AssistantLanguage.HINDI: f"दर्ज किया गया डेमो मार्ग है: {step_names}।",
                AssistantLanguage.GUJARATI: f"દર્જ કરેલ ડેમો માર્ગ છે: {step_names}.",
            },
            "navigation",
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


def _find_configured_route(
    db: Session,
    settings: Settings,
    origin: Location | None,
    destination: Location,
) -> list[Location] | None:
    if origin is None:
        return None
    locations = db.scalars(
        select(Location).where(
            Location.hospital_id == settings.hospital_id,
            Location.is_active.is_(True),
        )
    ).all()
    locations_by_id = {location.location_id: location for location in locations}
    edges = db.scalars(
        select(NavigationEdge).where(NavigationEdge.hospital_id == settings.hospital_id)
    ).all()
    adjacency: dict[UUID, list[tuple[UUID, int]]] = {
        location_id: [] for location_id in locations_by_id
    }
    for edge in edges:
        if edge.from_location_id not in locations_by_id or edge.to_location_id not in locations_by_id:
            continue
        adjacency[edge.from_location_id].append((edge.to_location_id, edge.distance_meters))
        if edge.is_bidirectional:
            adjacency[edge.to_location_id].append((edge.from_location_id, edge.distance_meters))

    distances = {origin.location_id: 0}
    previous: dict[UUID, UUID] = {}
    pending = [(0, str(origin.location_id), origin.location_id)]
    while pending:
        distance, _, location_id = heapq.heappop(pending)
        if distance != distances.get(location_id):
            continue
        if location_id == destination.location_id:
            break
        for next_id, edge_distance in adjacency[location_id]:
            new_distance = distance + edge_distance
            if next_id not in distances or new_distance < distances[next_id]:
                distances[next_id] = new_distance
                previous[next_id] = location_id
                heapq.heappush(pending, (new_distance, str(next_id), next_id))

    if destination.location_id not in distances:
        return None
    path = [destination]
    current_id = destination.location_id
    while current_id != origin.location_id:
        current_id = previous[current_id]
        path.append(locations_by_id[current_id])
    path.reverse()
    return path


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _has_any(query: str, terms: tuple[str, ...]) -> bool:
    return any(_normalize(term) in query for term in terms)
