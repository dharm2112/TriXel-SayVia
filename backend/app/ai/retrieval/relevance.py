"""Query normalization, deduplication, relevance filtering, and prompt-injection defense for RAG."""

from __future__ import annotations

import re
import unicodedata

from app.services.knowledge import RetrievedChunk

_WHITESPACE_RE = re.compile(r"\s+")
_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(authorized|in\s+admin|a\s+doctor)", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
)


def normalize_retrieval_query(query: str) -> str:
    """Normalize Unicode and collapse whitespace for consistent RAG scoring."""
    normalized = unicodedata.normalize("NFC", query or "")
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def deduplicate_chunks(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Remove duplicate chunks by (document_id, section_anchor, normalized text)."""
    seen: set[tuple[str, str, str]] = set()
    unique: list[RetrievedChunk] = []
    for chunk in chunks:
        text_key = _WHITESPACE_RE.sub(" ", chunk.text.strip().casefold())[:160]
        key = (str(chunk.document_id), (chunk.section_anchor or "").strip().casefold(), text_key)
        if key in seen:
            continue
        seen.add(key)
        unique.append(chunk)
    return unique


def filter_relevant_chunks(
    chunks: list[RetrievedChunk],
    *,
    min_score: float,
    max_chunks: int,
) -> list[RetrievedChunk]:
    """Filter chunks by minimum relevance score and cap to max_chunks."""
    filtered = [c for c in chunks if c.score >= min_score]
    return deduplicate_chunks(filtered)[:max_chunks]


def sanitize_snippet_text(text: str) -> str:
    """Strip suspicious instruction-like lines from untrusted retrieved document text."""
    lines: list[str] = []
    for line in text.splitlines():
        if any(pat.search(line) for pat in _INJECTION_PATTERNS):
            continue
        lines.append(line)
    cleaned = "\n".join(lines).strip()
    return cleaned or text.strip()
