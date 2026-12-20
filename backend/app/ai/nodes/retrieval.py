"""Hospital-scoped, language-aware RAG retrieval node."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.ai.retrieval.retriever import retrieve_relevant_chunks
from app.ai.state import VoiceGraphState
from app.services.knowledge import MIN_RELEVANCE_SCORE


async def retrieval_node(state: VoiceGraphState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable") or {}
    db = cfg["db"]
    settings = cfg["settings"]

    rag_query = (state.get("rag_query") or state.get("text") or "").strip()
    if not rag_query:
        return {"retrieved_chunks": []}

    chunks = retrieve_relevant_chunks(
        db,
        hospital_id=settings.hospital_id,
        query=rag_query,
        locale=state["language"],
        limit=getattr(settings, "rag_max_chunks", 5),
        min_score=getattr(settings, "rag_min_relevance_score", MIN_RELEVANCE_SCORE),
    )
    return {"retrieved_chunks": chunks}
