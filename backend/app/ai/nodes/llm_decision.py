"""LLM structured decision node."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.ai.providers import LLMProviderError
from app.ai.retrieval.relevance import sanitize_snippet_text
from app.ai.state import VoiceGraphState


async def llm_decision_node(state: VoiceGraphState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable") or {}
    llm_provider = cfg.get("llm_provider")
    if llm_provider is None:
        return {"decision": None, "llm_failed": True}

    chunks = state.get("retrieved_chunks") or []
    snippet_payload = [
        {
            "title": c.title,
            "version": str(c.version),
            "source_label": c.source_label,
            "verification_status": "staff_approved_hospital_fact",
            "section": c.section_anchor or "",
            "score": f"{c.score:.3f}",
            "text": sanitize_snippet_text(c.text),
        }
        for c in chunks
    ]

    try:
        decision = await llm_provider.decide(
            text=state["text"],
            language=state["language"],
            history=state.get("history") or [],
            retrieved_snippets=snippet_payload,
        )
        return {"decision": decision, "llm_failed": False}
    except LLMProviderError:
        return {"decision": None, "llm_failed": True}
