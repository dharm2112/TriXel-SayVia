"""Context extraction and RAG skip-routing node."""

from __future__ import annotations

from typing import Any

from app.ai.state import VoiceGraphState
from app.services.question_engine import build_contextual_query, extract_conversation_context
from app.services.voice_assistant import _has_any

_GREETING_TERMS = ("hello", "hi ", "good morning", "namaste", "नमस्ते", "હેલો", "નમસ્કાર")
_CONFIRMATION_OR_ACK_EXACT = frozenset(
    {
        "hi",
        "hello",
        "hey",
        "yes",
        "no",
        "ok",
        "okay",
        "sure",
        "thanks",
        "thank you",
        "हाँ",
        "नहीं",
        "ठीक है",
        "धन्यवाद",
        "હા",
        "ના",
        "બરાબર",
        "આભાર",
    }
)


async def context_and_intent_node(state: VoiceGraphState) -> dict[str, Any]:
    text = state.get("text", "")
    normalized = state.get("normalized_text", "")
    history = state.get("history") or []

    conv_context = extract_conversation_context(history, text)
    rag_query = build_contextual_query(text, conv_context)
    skip_rag = normalized in _CONFIRMATION_OR_ACK_EXACT or _has_any(normalized, _GREETING_TERMS)

    return {
        "conv_context": conv_context,
        "rag_query": rag_query,
        "skip_rag": skip_rag,
        "retrieved_chunks": [],
    }
