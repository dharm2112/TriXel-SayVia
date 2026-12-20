"""Conditional routing functions for the VoiceCare LangGraph workflow."""

from __future__ import annotations

from langchain_core.runnables import RunnableConfig

from app.ai.state import VoiceGraphState


def route_after_handled_check(state: VoiceGraphState) -> str:
    """Short-circuit to END when a deterministic safety, booking, or location node handled the turn."""
    return "end" if state.get("handled") else "continue"


def route_after_context(state: VoiceGraphState) -> str:
    """Skip RAG for greetings and turns that do not require knowledge retrieval."""
    if state.get("skip_rag"):
        return "decide"
    return "retrieve"


def route_after_llm(state: VoiceGraphState, config: RunnableConfig) -> str:
    """Route to deterministic fallback when no LLM is configured or LLM invocation failed."""
    llm_provider = (config.get("configurable") or {}).get("llm_provider")
    if llm_provider is None or state.get("llm_failed") or state.get("decision") is None:
        return "fallback"
    return "validate"
