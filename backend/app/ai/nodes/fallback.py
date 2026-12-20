"""Deterministic fallback node for no-LLM mode and LLM failure recovery."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.ai.nodes.validation import rag_source_references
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
from app.services.question_engine import ConversationContext, next_clarifying_question
from app.services.voice_assistant import respond_to_turn

_SOURCE_TO_ACTION: dict[str, tuple[Intent, ActionName, str]] = {
    "hospital-info": (Intent.HOSPITAL_INFO, ActionName.GET_HOSPITAL_INFO, "hospital_info"),
    "departments": (Intent.DEPARTMENT_DISCOVERY, ActionName.LIST_DEPARTMENTS, "active_departments"),
    "doctors": (Intent.DOCTOR_DISCOVERY, ActionName.LIST_DOCTORS, "active_doctors"),
    "navigation": (Intent.NAVIGATION, ActionName.FIND_CONFIGURED_ROUTE, "configured_route"),
}


def build_deterministic_result(
    text: str,
    language: AssistantLanguage,
    db: Any,
    settings: Any,
    chunks: list[RetrievedChunk],
    conv_context: ConversationContext | None = None,
) -> AssistantTurnResult:
    det = respond_to_turn(text, language, db, settings)
    if det.source in _SOURCE_TO_ACTION:
        intent, action_name, op = _SOURCE_TO_ACTION[det.source]
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=intent,
                action_class=ActionClass.READ_ONLY,
                retrieval=RetrievalPlan(required=False, query=None),
                database_lookup=LookupPlan(required=True, operation=op, parameters={}),
                proposed_action=ActionProposal(name=action_name, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=det.text[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=[
                SourceReference(
                    source_type="database",
                    source_id=det.source,
                    title=f"Verified hospital {det.source} record",
                )
            ],
            execution_status=ExecutionStatus.EXECUTED,
        )

    if det.source == "greeting":
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=Intent.GREETING,
                action_class=ActionClass.NONE,
                retrieval=RetrievalPlan(required=False, query=None),
                database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=det.text[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=[],
            execution_status=ExecutionStatus.NOT_REQUESTED,
        )

    if chunks:
        top = chunks[0]
        prefix = f"[{top.section_anchor}] " if top.section_anchor else ""
        source_note = (
            f" (Source: {top.source_label})"
            if top.source_label.startswith("Website:")
            else ""
        )
        refs = rag_source_references(chunks)
        if conv_context and conv_context.user_context_summary:
            refs.append(
                SourceReference(
                    source_type="user_context",
                    source_id="conversation-context",
                    title=f"User-provided context (unverified): {conv_context.user_context_summary}"[:200],
                )
            )
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=Intent.HOSPITAL_INFO,
                action_class=ActionClass.READ_ONLY,
                retrieval=RetrievalPlan(required=True, query=text[:500]),
                database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=f"{prefix}{top.text}{source_note}"[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=refs,
            execution_status=ExecutionStatus.NOT_REQUESTED,
        )

    if conv_context is not None:
        follow_up = next_clarifying_question(
            conv_context,
            language,
            has_sufficient_grounding=False,
        )
        if follow_up is not None:
            question_text, missing_fields = follow_up
            return AssistantTurnResult(
                decision=AssistantDecision(
                    detected_language=language,
                    intent=Intent.UNKNOWN,
                    action_class=ActionClass.HUMAN_HELP,
                    retrieval=RetrievalPlan(required=True, query=text[:500]),
                    database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                    proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                    missing_information=missing_fields,
                    clarification_required=True,
                    confirmation_required=False,
                    response_text=question_text[:1000],
                    safety_flags=[SafetyFlag.UNGROUNDED],
                    human_escalation_required=False,
                ),
                source_references=[],
                execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
            )

    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.UNKNOWN,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=True, query=text[:500]),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=True,
            confirmation_required=False,
            response_text=det.text[:1000],
            safety_flags=[SafetyFlag.UNGROUNDED],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
    )


async def fallback_node(state: VoiceGraphState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable") or {}
    db = cfg["db"]
    settings = cfg["settings"]
    result = build_deterministic_result(
        text=state["text"],
        language=state["language"],
        db=db,
        settings=settings,
        chunks=state.get("retrieved_chunks") or [],
        conv_context=state.get("conv_context"),
    )
    return {
        "handled": True,
        "result": result,
    }
