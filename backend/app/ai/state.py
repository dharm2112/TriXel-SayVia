"""Typed LangGraph conversation state for VoiceCare."""

from __future__ import annotations

from typing import Any, TypedDict
from uuid import UUID

from app.schemas import AssistantDecision, AssistantLanguage, AssistantTurnResult
from app.services.knowledge import RetrievedChunk
from app.services.question_engine import ConversationContext


class VoiceGraphState(TypedDict, total=False):
    """Isolated per-request state flowing through the VoiceCare StateGraph."""

    # Request inputs
    text: str
    language: AssistantLanguage
    history: list[dict[str, str]]
    booking_state: dict[str, Any] | None
    has_voice_session: bool
    voice_session_id: UUID | None

    # Normalized & contextualized intermediate state
    normalized_text: str
    conv_context: ConversationContext | None
    rag_query: str
    skip_rag: bool

    # Retrieval & LLM outputs
    retrieved_chunks: list[RetrievedChunk]
    decision: AssistantDecision | None
    llm_failed: bool

    # Final outputs
    handled: bool
    result: AssistantTurnResult | None
    updated_booking_state: dict[str, Any] | None
