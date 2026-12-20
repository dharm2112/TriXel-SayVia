from __future__ import annotations

import heapq
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Department, Doctor, Location, NavigationEdge
from app.schemas import (
    ActionClass,
    ActionName,
    ActionProposal,
    AssistantDecision,
    AssistantLanguage,
    AssistantTurnResult,
    ExecutionStatus,
    Intent,
    LookupPlan,
    RetrievalPlan,
    SourceReference,
)
from app.services.voice_assistant import is_emergency_text

_LOCATION_TRIGGERS = (
    "where is",
    "which room",
    "what room",
    "room number",
    "room no",
    "cabin",
    "sitting in",
    "find dr",
    "locate dr",
    "location of",
    "how do i reach",
    "how can i reach",
    "how to reach",
    "directions to",
    "kya room",
    "ka room",
    "kahan hai",
    "kahan hain",
    "kaise pahuche",
    "kya chhe",
    "कहाँ",
    "कहां",
    "कमरा",
    "रूम",
    "ક્યાં",
    "રૂમ",
)

_REACH_TRIGGERS = (
    "reach",
    "directions",
    "route",
    "way to",
    "kaise",
    "કેવી રીતે",
    "રસ્તો",
    "रास्ता",
    "कैसे",
)

_ORDINAL_MAP = {
    "1": 0,
    "one": 0,
    "first": 0,
    "पहला": 0,
    "પહેલા": 0,
    "2": 1,
    "two": 1,
    "second": 1,
    "दूसरा": 1,
    "બીજા": 1,
    "3": 2,
    "three": 2,
    "third": 2,
    "तीसरा": 2,
    "ત્રીજા": 2,
}


def _msg(language: AssistantLanguage, en: str, hi: str, gu: str) -> str:
    if language == AssistantLanguage.HINDI:
        return hi
    if language == AssistantLanguage.GUJARATI:
        return gu
    return en


def _make_result(
    *,
    lang: AssistantLanguage,
    text: str,
    exec_status: ExecutionStatus = ExecutionStatus.EXECUTED,
    booking_metadata: dict[str, object] | None = None,
    refs: list[SourceReference] | None = None,
) -> AssistantTurnResult:
    return AssistantTurnResult(
        decision=AssistantDecision(
            intent=Intent.DOCTOR_DISCOVERY,
            detected_language=lang,
            action_class=ActionClass.READ_ONLY,
            retrieval=RetrievalPlan(required=False),
            database_lookup=LookupPlan(required=False),
            proposed_action=ActionProposal(name=ActionName.NONE),
            clarification_required=exec_status == ExecutionStatus.AWAITING_CLARIFICATION,
            confirmation_required=False,
            human_escalation_required=False,
            response_text=text,
        ),
        execution_status=exec_status,
        source_references=refs or [],
        booking_metadata=booking_metadata,
    )


def _compute_map_route_for_department(
    db: Session,
    *,
    hospital_id: UUID,
    department_name: str,
) -> dict[str, object] | None:
    locations = db.scalars(
        select(Location).where(
            Location.hospital_id == hospital_id,
            Location.is_active.is_(True),
        )
    ).all()
    if not locations:
        return None
    origin = next((loc for loc in locations if loc.kind == "entrance"), locations[0])
    dept_lower = department_name.lower()
    destination = next(
        (loc for loc in locations if dept_lower in loc.name.lower()),
        None,
    )
    if destination is None:
        destination = next((loc for loc in locations if "reception" in loc.name.lower()), None)
    if destination is None or destination.location_id == origin.location_id:
        return None

    edges = db.scalars(
        select(NavigationEdge).where(NavigationEdge.hospital_id == hospital_id)
    ).all()
    locs_by_id = {loc.location_id: loc for loc in locations}
    adj: dict[UUID, list[tuple[UUID, int]]] = {lid: [] for lid in locs_by_id}
    for edge in edges:
        if edge.from_location_id in locs_by_id and edge.to_location_id in locs_by_id:
            adj[edge.from_location_id].append((edge.to_location_id, edge.distance_meters))
            if edge.is_bidirectional:
                adj[edge.to_location_id].append((edge.from_location_id, edge.distance_meters))

    distances = {origin.location_id: 0}
    prev: dict[UUID, tuple[UUID, int]] = {}
    heap: list[tuple[int, str, UUID]] = [(0, str(origin.location_id), origin.location_id)]
    while heap:
        dist, _, lid = heapq.heappop(heap)
        if dist != distances.get(lid):
            continue
        if lid == destination.location_id:
            break
        for nxt, edge_dist in adj[lid]:
            nd = dist + edge_dist
            if nxt not in distances or nd < distances[nxt]:
                distances[nxt] = nd
                prev[nxt] = (lid, edge_dist)
                heapq.heappush(heap, (nd, str(nxt), nxt))

    if destination.location_id not in distances:
        return None

    steps: list[dict[str, object]] = []
    cur = destination.location_id
    while cur != origin.location_id:
        p_id, edge_dist = prev[cur]
        loc = locs_by_id[cur]
        steps.append(
            {
                "location_id": str(loc.location_id),
                "location_name": loc.name,
                "floor_name": loc.floor_name,
                "distance_from_previous_meters": edge_dist,
            }
        )
        cur = p_id
    steps.append(
        {
            "location_id": str(origin.location_id),
            "location_name": origin.name,
            "floor_name": origin.floor_name,
            "distance_from_previous_meters": 0,
        }
    )
    steps.reverse()
    return {
        "total_distance_meters": distances[destination.location_id],
        "steps": steps,
    }


def _extract_doctor_or_dept_matches(
    db: Session,
    *,
    hospital_id: UUID,
    text: str,
) -> list[tuple[Doctor, str]]:
    rows = db.execute(
        select(Doctor, Department.name)
        .join(
            Department,
            (Department.department_id == Doctor.department_id)
            & (Department.hospital_id == Doctor.hospital_id),
        )
        .where(
            Doctor.hospital_id == hospital_id,
            Doctor.is_active.is_(True),
            Department.is_active.is_(True),
        )
        .order_by(Doctor.display_name)
    ).all()

    lowered = text.lower()
    # 1. Exact full display_name match (with or without "dr.")
    exact: list[tuple[Doctor, str]] = []
    for doc, dept_name in rows:
        name_clean = doc.display_name.lower().replace("dr.", "").strip()
        if doc.display_name.lower() in lowered or (name_clean and name_clean in lowered):
            exact.append((doc, dept_name))
    if exact:
        return exact

    # 2. Partial doctor surname/token match (e.g., "Mehta", "Patel", "Shah", "Joshi")
    dr_match = re.search(r"(?:dr\.?|doctor|ડૉ\.?|डॉ\.?)\s*([a-zA-Z]+)", lowered)
    tokens: list[str] = []
    if dr_match:
        tokens.append(dr_match.group(1))
    else:
        stop = {
            "where", "is", "which", "room", "number", "cabin", "the", "in", "sitting",
            "how", "do", "can", "i", "reach", "find", "location", "of", "doctor", "dr",
            "mare", "ne", "malvu", "chhe", "kya", "ma", "ka", "hai", "hain", "kahan",
            "kaise", "pahuche", "what", "are", "you", "to", "for", "a", "an",
        }
        tokens = [w for w in re.findall(r"[a-zA-Z]{3,}", lowered) if w not in stop]

    partial: list[tuple[Doctor, str]] = []
    for doc, dept_name in rows:
        name_parts = [p.strip(".").lower() for p in doc.display_name.split() if p.strip(".").lower() != "dr"]
        if any(tok in name_parts for tok in tokens):
            partial.append((doc, dept_name))
    if partial:
        return partial

    # 3. Department or specialty match (e.g., "cardiologist", "cardiology", "dermatology")
    dept_matches: list[tuple[Doctor, str]] = []
    for doc, dept_name in rows:
        spec_root = doc.specialty.lower()[:5]
        dept_root = dept_name.lower()[:5]
        if (
            doc.specialty.lower() in lowered
            or dept_name.lower() in lowered
            or (len(spec_root) >= 4 and spec_root in lowered)
            or (len(dept_root) >= 4 and dept_root in lowered)
        ):
            dept_matches.append((doc, dept_name))
    return dept_matches


def _format_single_doctor_location(
    db: Session,
    *,
    hospital_id: UUID,
    doc: Doctor,
    dept_name: str,
    language: AssistantLanguage,
    include_route: bool,
) -> tuple[AssistantTurnResult, dict[str, object]]:
    if not doc.room_number:
        reply = _msg(
            language,
            f"{doc.display_name} ({doc.specialty}, {dept_name}) room information is currently unavailable. Please ask at the reception desk for assistance.",
            f"{doc.display_name} ({doc.specialty}, {dept_name}) के रूम की जानकारी अभी उपलब्ध नहीं है। कृपया सहायता के लिए रिसेप्शन पर पूछें।",
            f"{doc.display_name} ({doc.specialty}, {dept_name}) ના રૂમની માહિતી હાલમાં ઉપલબ્ધ નથી. કૃપા કરીને મદદ માટે રિસેપ્શન પર પૂછો.",
        )
        card = {
            "doctor_id": str(doc.doctor_id),
            "display_name": doc.display_name,
            "specialty": doc.specialty,
            "department_name": dept_name,
            "room_number": None,
            "floor_number": doc.floor_number,
            "building_name": doc.building_name,
            "wing": doc.wing,
            "location_description": doc.location_description,
            "navigation_route": None,
        }
        return _make_result(
            lang=language,
            text=reply,
            booking_metadata={"doctor_location": card},
            refs=[SourceReference(source_type="database", source_id=str(doc.doctor_id), title=doc.display_name)],
        ), {"pending_doctor_location_ids": None}

    parts = [doc.room_number]
    if doc.floor_number:
        parts.append(doc.floor_number)
    if doc.building_name:
        parts.append(doc.building_name)
    if doc.wing:
        parts.append(doc.wing)
    loc_summary = ", ".join(parts)

    nav_route = (
        _compute_map_route_for_department(db, hospital_id=hospital_id, department_name=dept_name)
        if include_route
        else None
    )
    route_text = ""
    if nav_route and nav_route.get("steps"):
        step_names = " -> ".join(str(s["location_name"]) for s in nav_route["steps"])  # type: ignore[index]
        route_text = f" Route: {step_names} ({nav_route['total_distance_meters']}m)."

    desc_en = f" {doc.location_description}" if doc.location_description else ""
    reply = _msg(
        language,
        f"{doc.display_name} ({doc.specialty}, {dept_name}) is in {loc_summary}.{desc_en}{route_text}",
        f"{doc.display_name} ({doc.specialty}, {dept_name}) {loc_summary} में बैठते हैं।{desc_en}{route_text}",
        f"{doc.display_name} ({doc.specialty}, {dept_name}) {loc_summary} માં બેસે છે.{desc_en}{route_text}",
    )

    card = {
        "doctor_id": str(doc.doctor_id),
        "display_name": doc.display_name,
        "specialty": doc.specialty,
        "department_name": dept_name,
        "room_number": doc.room_number,
        "floor_number": doc.floor_number,
        "building_name": doc.building_name,
        "wing": doc.wing,
        "location_description": doc.location_description,
        "navigation_route": nav_route,
    }
    return _make_result(
        lang=language,
        text=reply,
        booking_metadata={"doctor_location": card},
        refs=[SourceReference(source_type="database", source_id=str(doc.doctor_id), title=doc.display_name)],
    ), {"pending_doctor_location_ids": None}


def handle_doctor_location_query(
    db: Session,
    *,
    settings: Settings,
    text: str,
    language: AssistantLanguage,
    booking_state: dict[str, object] | None,
) -> tuple[AssistantTurnResult, dict[str, object]] | None:
    if is_emergency_text(text):
        return None
    state = dict(booking_state or {})
    if state.get("active"):
        return None

    lowered = text.lower().strip()
    include_route = any(k in lowered for k in _REACH_TRIGGERS)

    # Check if user is disambiguating a previous multi-match doctor room prompt
    pending_ids = state.get("pending_doctor_location_ids")
    if isinstance(pending_ids, list) and pending_ids:
        chosen_doc: tuple[Doctor, str] | None = None
        for key, idx in _ORDINAL_MAP.items():
            if re.search(rf"\b{re.escape(key)}\b", lowered) and idx < len(pending_ids):
                doc_id = UUID(str(pending_ids[idx]))
                row = db.execute(
                    select(Doctor, Department.name)
                    .join(Department, Department.department_id == Doctor.department_id)
                    .where(Doctor.hospital_id == settings.hospital_id, Doctor.doctor_id == doc_id)
                ).one_or_none()
                if row is not None:
                    chosen_doc = row
                break
        if chosen_doc is None:
            # Also try matching by name inside pending candidates
            for raw_id in pending_ids:
                row = db.execute(
                    select(Doctor, Department.name)
                    .join(Department, Department.department_id == Doctor.department_id)
                    .where(Doctor.hospital_id == settings.hospital_id, Doctor.doctor_id == UUID(str(raw_id)))
                ).one_or_none()
                if row is not None and any(
                    p.strip(".").lower() in lowered
                    for p in row[0].display_name.split()
                    if p.strip(".").lower() != "dr"
                ):
                    chosen_doc = row
                    break
        if chosen_doc is not None:
            return _format_single_doctor_location(
                db,
                hospital_id=settings.hospital_id,
                doc=chosen_doc[0],
                dept_name=chosen_doc[1],
                language=language,
                include_route=include_route or bool(state.get("pending_doctor_include_route")),
            )

    if not any(trigger in lowered for trigger in _LOCATION_TRIGGERS):
        return None

    # Do not hijack hospital-level or non-doctor facility navigation queries.
    has_doctor_hint = any(
        hint in lowered
        for hint in ("dr.", "dr ", "doctor", "cabin", "room", "डॉ", "ડૉ", "कमरा", "रूम", "રૂમ")
    )
    is_facility_or_hospital = any(
        fac in lowered
        for fac in ("hospital", "pharmacy", "laboratory", "reception", "department", "अस्पताल", "હોસ્પિટલ", "ફાર્મસી", "फार्मेसी", "વિભાગ", "विभाग")
    )
    if is_facility_or_hospital and not has_doctor_hint:
        return None

    matches = _extract_doctor_or_dept_matches(db, hospital_id=settings.hospital_id, text=text)
    if not matches:
        reply = _msg(
            language,
            "I could not find that doctor in our hospital directory. Please check the doctor's name or ask at reception.",
            "मुझे हमारे अस्पताल की सूची में वह डॉक्टर नहीं मिले। कृपया नाम जांचें या रिसेप्शन पर पूछें।",
            "મને અમારી હોસ્પિટલની યાદીમાં તે ડૉક્ટર મળ્યા નથી. કૃપા કરીને નામ તપાસો અથવા રિસેપ્શન પર પૂછો.",
        )
        return _make_result(lang=language, text=reply), state

    if len(matches) > 1:
        names = ", ".join(f"{i + 1}. {doc.display_name} ({dept})" for i, (doc, dept) in enumerate(matches[:5]))
        reply = _msg(
            language,
            f"Multiple doctors match your request: {names}. Which doctor's room would you like to know?",
            f"कई डॉक्टर आपके अनुरोध से मेल खाते हैं: {names}। आप किस डॉक्टर का रूम जानना चाहते हैं?",
            f"તમારી વિનંતી સાથે એક કરતાં વધુ ડૉક્ટર મળે છે: {names}. તમે કયા ડૉક્ટરનો રૂમ જાણવા માંગો છો?",
        )
        state["pending_doctor_location_ids"] = [str(doc.doctor_id) for doc, _ in matches[:5]]
        state["pending_doctor_include_route"] = include_route
        return _make_result(lang=language, text=reply, exec_status=ExecutionStatus.AWAITING_CLARIFICATION), state

    doc, dept_name = matches[0]
    return _format_single_doctor_location(
        db,
        hospital_id=settings.hospital_id,
        doc=doc,
        dept_name=dept_name,
        language=language,
        include_route=include_route,
    )
