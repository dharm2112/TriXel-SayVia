"""Compiled LangGraph StateGraph for VoiceCare voice turn orchestration."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.ai.nodes.booking import booking_queue_node
from app.ai.nodes.context import context_and_intent_node
from app.ai.nodes.doctor_location import doctor_location_node
from app.ai.nodes.fallback import fallback_node
from app.ai.nodes.llm_decision import llm_decision_node
from app.ai.nodes.retrieval import retrieval_node
from app.ai.nodes.safety import (
    emergency_safety_node,
    general_safety_node,
    input_validation_node,
)
from app.ai.nodes.validation import validation_and_grounding_node
from app.ai.providers import LLMProvider
from app.ai.routing import (
    route_after_context,
    route_after_handled_check,
    route_after_llm,
)
from app.ai.state import VoiceGraphState
from app.config import Settings
from app.schemas import AssistantLanguage, AssistantTurnResult


def build_voice_graph() -> StateGraph:
    """Build the VoiceCare conversation StateGraph with deterministic safety and conditional edges."""
    builder = StateGraph(VoiceGraphState)

    builder.add_node("input_validation", input_validation_node)
    builder.add_node("emergency_safety", emergency_safety_node)
    builder.add_node("booking_queue", booking_queue_node)
    builder.add_node("doctor_location", doctor_location_node)
    builder.add_node("general_safety", general_safety_node)
    builder.add_node("context_and_intent", context_and_intent_node)
    builder.add_node("retrieval", retrieval_node)
    builder.add_node("llm_decision", llm_decision_node)
    builder.add_node("validation", validation_and_grounding_node)
    builder.add_node("fallback", fallback_node)

    builder.add_edge(START, "input_validation")
    builder.add_edge("input_validation", "emergency_safety")

    builder.add_conditional_edges(
        "emergency_safety",
        route_after_handled_check,
        {"end": END, "continue": "booking_queue"},
    )
    builder.add_conditional_edges(
        "booking_queue",
        route_after_handled_check,
        {"end": END, "continue": "doctor_location"},
    )
    builder.add_conditional_edges(
        "doctor_location",
        route_after_handled_check,
        {"end": END, "continue": "general_safety"},
    )
    builder.add_conditional_edges(
        "general_safety",
        route_after_handled_check,
        {"end": END, "continue": "context_and_intent"},
    )
    builder.add_conditional_edges(
        "context_and_intent",
        route_after_context,
        {"retrieve": "retrieval", "decide": "llm_decision"},
    )
    builder.add_edge("retrieval", "llm_decision")
    builder.add_conditional_edges(
        "llm_decision",
        route_after_llm,
        {"validate": "validation", "fallback": "fallback"},
    )
    builder.add_edge("validation", END)
    builder.add_edge("fallback", END)

    return builder


# Compile once at module import for zero per-request compilation overhead.
voice_graph = build_voice_graph().compile()


async def run_voice_turn_graph(
    *,
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    history: list[dict[str, str]],
    llm_provider: LLMProvider | None = None,
    booking_state: dict[str, Any] | None = None,
    has_voice_session: bool = False,
    voice_session_id: UUID | None = None,
) -> tuple[AssistantTurnResult, dict[str, Any] | None]:
    """Execute a single isolated voice turn through the compiled LangGraph workflow."""
    initial_state: VoiceGraphState = {
        "text": text,
        "language": language,
        "history": list(history),
        "booking_state": dict(booking_state) if booking_state is not None else None,
        "has_voice_session": has_voice_session,
        "voice_session_id": voice_session_id,
    }
    final_state = await voice_graph.ainvoke(
        initial_state,
        config={
            "configurable": {
                "db": db,
                "settings": settings,
                "llm_provider": llm_provider,
            }
        },
    )
    result = final_state["result"]
    assert result is not None
    return result, final_state.get("updated_booking_state")
