"""Post-LLM safety, permission, and database/RAG grounding validation node."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig

from app.ai.nodes.response import sanitize_spoken_response
from app.ai.nodes.safety import (
    emergency_result,
    medical_advice_result,
    unsupported_transaction_result,
)
from app.ai.schemas import DISABLED_VOICE_ACTIONS, validate_decision_permissions
from app.ai.state import VoiceGraphState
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
    SafetyFlag,
    SourceReference,
)
from app.services.knowledge import RetrievedChunk
from app.services.voice_assistant import _has_any, _normalize, respond_to_turn

_ACTION_TO_INTENT: dict[ActionName, Intent] = {
    ActionName.GET_HOSPITAL_INFO: Intent.HOSPITAL_INFO,
    ActionName.LIST_DEPARTMENTS: Intent.DEPARTMENT_DISCOVERY,
    ActionName.LIST_DOCTORS: Intent.DOCTOR_DISCOVERY,
    ActionName.FIND_CONFIGURED_ROUTE: Intent.NAVIGATION,
}

_SOURCE_TO_ACTION: dict[str, tuple[Intent, ActionName, str]] = {
    "hospital-info": (Intent.HOSPITAL_INFO, ActionName.GET_HOSPITAL_INFO, "hospital_info"),
    "departments": (Intent.DEPARTMENT_DISCOVERY, ActionName.LIST_DEPARTMENTS, "active_departments"),
    "doctors": (Intent.DOCTOR_DISCOVERY, ActionName.LIST_DOCTORS, "active_doctors"),
    "navigation": (Intent.NAVIGATION, ActionName.FIND_CONFIGURED_ROUTE, "configured_route"),
}

_UNSAFE_CLAIM_PHRASES = (
    "i booked",
    "appointment is booked",
    "appointment is confirmed",
    "registered you",
    "patient has been registered",
    "staff have been notified",
    "notified hospital staff",
    "dispatched an ambulance",
)


def rag_source_references(chunks: list[RetrievedChunk]) -> list[SourceReference]:
    seen: set[UUID] = set()
    refs: list[SourceReference] = []
    for chunk in chunks:
        if chunk.document_id in seen:
            continue
        seen.add(chunk.document_id)
        title = (
            f"{chunk.title} ({chunk.source_label})"
            if chunk.source_label.startswith("Website:")
            else chunk.title
        )
        refs.append(
            SourceReference(
                source_type="knowledge_document",
                source_id=str(chunk.document_id),
                title=title[:200],
                version=str(chunk.version),
            )
        )
    return refs


def ungrounded_clarification_result(language: AssistantLanguage) -> AssistantTurnResult:
    messages = {
        AssistantLanguage.ENGLISH_INDIA: (
            "I do not have verified hospital records matching that question. "
            "Please ask reception or clarify if you need hospital hours, departments, doctors, or directions."
        ),
        AssistantLanguage.HINDI: (
            "मेरे पास इस प्रश्न से संबंधित सत्यापित अस्पताल जानकारी उपलब्ध नहीं है। "
            "कृपया रिसेप्शन से पूछें या समय, विभाग, डॉक्टर अथवा दिशा के बारे में पूछें।"
        ),
        AssistantLanguage.GUJARATI: (
            "આ પ્રશ્ન માટે મારી પાસે ચકાસેલી હોસ્પિટલ માહિતી ઉપલબ્ધ નથી. "
            "કૃપા કરીને રિસેપ્શન પર પૂછો અથવા સમય, વિભાગ, ડૉક્ટર કે દિશા વિશે પૂછો."
        ),
    }
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.UNKNOWN,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=True, query="clarification"),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=True,
            confirmation_required=False,
            response_text=messages[language],
            safety_flags=[SafetyFlag.UNGROUNDED],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
    )


async def validation_and_grounding_node(
    state: VoiceGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    cfg = config.get("configurable") or {}
    db = cfg["db"]
    settings = cfg["settings"]

    decision = state["decision"]
    assert decision is not None
    language = state["language"]
    text = state["text"]
    chunks = state.get("retrieved_chunks") or []

    # 1. Post-LLM safety & permission enforcement
    if SafetyFlag.EMERGENCY in decision.safety_flags or decision.intent == Intent.EMERGENCY:
        return {"result": emergency_result(language), "handled": True}
    if SafetyFlag.MEDICAL_ADVICE in decision.safety_flags or decision.intent == Intent.MEDICAL_ADVICE:
        return {"result": medical_advice_result(language), "handled": True}

    permitted, _reason = validate_decision_permissions(decision)
    if (
        not permitted
        or decision.proposed_action.name in DISABLED_VOICE_ACTIONS
        or decision.action_class == ActionClass.TRANSACTION
        or _has_any(_normalize(decision.response_text), _UNSAFE_CLAIM_PHRASES)
    ):
        return {"result": unsupported_transaction_result(language, rejected=True), "handled": True}

    if decision.detected_language != language:
        decision = decision.model_copy(update={"detected_language": language})

    # 2. Grounding & database lookup execution
    refs = rag_source_references(chunks) if decision.retrieval.required and chunks else []
    exec_status = ExecutionStatus.NOT_REQUESTED

    if decision.proposed_action.name in _ACTION_TO_INTENT:
        det = respond_to_turn(text, language, db, settings)
        if det.source in _SOURCE_TO_ACTION:
            decision = decision.model_copy(update={"response_text": det.text[:1000]})
            refs.append(
                SourceReference(
                    source_type="database",
                    source_id=det.source,
                    title=f"Verified hospital {det.source} record",
                )
            )
            exec_status = ExecutionStatus.EXECUTED
        else:
            exec_status = ExecutionStatus.AWAITING_CLARIFICATION
    elif (
        decision.action_class == ActionClass.READ_ONLY
        and decision.proposed_action.name == ActionName.NONE
        and not chunks
        and decision.intent not in {Intent.GREETING, Intent.HUMAN_ASSISTANCE}
    ):
        return {"result": ungrounded_clarification_result(language), "handled": True}
    elif decision.clarification_required:
        exec_status = ExecutionStatus.AWAITING_CLARIFICATION

    cleaned_text = sanitize_spoken_response(decision.response_text)
    if cleaned_text != decision.response_text:
        decision = decision.model_copy(update={"response_text": cleaned_text})

    return {
        "handled": True,
        "result": AssistantTurnResult(
            decision=decision,
            source_references=refs,
            execution_status=exec_status,
        ),
    }
