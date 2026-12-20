"""LangChain BaseRetriever wrapping VoiceCare's hospital-scoped, language-aware knowledge store."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict
from sqlalchemy.orm import Session

from app.ai.retrieval.relevance import (
    filter_relevant_chunks,
    normalize_retrieval_query,
)
from app.schemas import AssistantLanguage
from app.services.knowledge import (
    MIN_RELEVANCE_SCORE,
    RetrievedChunk,
    retrieve_approved_chunks,
)


class HospitalKnowledgeRetriever(BaseRetriever):
    """LangChain BaseRetriever strictly scoped to a single hospital, locale, and approved docs."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    db: Session
    hospital_id: UUID
    locale: AssistantLanguage
    limit: int = 5
    min_score: float = MIN_RELEVANCE_SCORE
    now: datetime | None = None

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        chunks = retrieve_relevant_chunks(
            self.db,
            hospital_id=self.hospital_id,
            query=query,
            locale=self.locale,
            limit=self.limit,
            min_score=self.min_score,
            now=self.now,
        )
        return [
            Document(
                page_content=chunk.text,
                metadata={
                    "document_id": str(chunk.document_id),
                    "hospital_id": str(self.hospital_id),
                    "locale": self.locale.value,
                    "title": chunk.title,
                    "version": chunk.version,
                    "source_label": chunk.source_label,
                    "section_anchor": chunk.section_anchor,
                    "score": chunk.score,
                },
            )
            for chunk in chunks
        ]


def retrieve_relevant_chunks(
    db: Session,
    *,
    hospital_id: UUID,
    query: str,
    locale: AssistantLanguage,
    limit: int = 5,
    min_score: float = MIN_RELEVANCE_SCORE,
    now: datetime | None = None,
) -> list[RetrievedChunk]:
    """Normalize query, retrieve hospital-scoped approved chunks, deduplicate, and threshold."""
    normalized_query = normalize_retrieval_query(query)
    if not normalized_query:
        return []

    raw_chunks = retrieve_approved_chunks(
        db,
        hospital_id=hospital_id,
        query=normalized_query,
        locale=locale,
        limit=max(limit * 2, limit),
        now=now,
        min_score=min_score,
    )
    return filter_relevant_chunks(raw_chunks, min_score=min_score, max_chunks=limit)
