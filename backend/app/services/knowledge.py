import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.schemas import AssistantLanguage
from app.services.audit import record_audit_event

DEFAULT_CHUNK_MAX_CHARS = 1200
DEFAULT_CHUNK_OVERLAP_CHARS = 150
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


class KnowledgeError(Exception):
    pass


class KnowledgeDocumentNotFound(KnowledgeError):
    pass


class KnowledgeInvalidStateError(KnowledgeError):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: UUID
    title: str
    version: int
    source_label: str
    section_anchor: str | None
    text: str
    score: float


def compute_content_checksum(raw_text: str) -> str:
    normalized = "\n".join(line.rstrip() for line in raw_text.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def chunk_document_text(
    raw_text: str,
    *,
    max_chars: int = DEFAULT_CHUNK_MAX_CHARS,
    overlap_chars: int = DEFAULT_CHUNK_OVERLAP_CHARS,
) -> list[tuple[str | None, str]]:
    cleaned = raw_text.strip()
    if not cleaned:
        return []

    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_lines: list[str] = []

    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            if current_lines:
                sections.append((current_heading, current_lines))
                current_lines = []
            current_heading = stripped.lstrip("#").strip()[:200] or None
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_heading, current_lines))

    chunks: list[tuple[str | None, str]] = []
    for heading, lines in sections:
        section_text = "\n".join(lines).strip()
        if not section_text:
            continue
        start = 0
        while start < len(section_text):
            end = min(len(section_text), start + max_chars)
            if end < len(section_text):
                split_at = section_text.rfind(" ", start + max_chars // 2, end)
                if split_at != -1:
                    end = split_at
            piece = section_text[start:end].strip()
            if piece:
                chunks.append((heading, piece))
            if end >= len(section_text):
                break
            start = max(end - overlap_chars, start + 1)

    return chunks


def create_draft_document(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    title: str,
    locale: AssistantLanguage,
    source_label: str,
    raw_text: str,
    effective_from: datetime | None = None,
    effective_to: datetime | None = None,
) -> KnowledgeDocument:
    if effective_from and effective_to and effective_to <= effective_from:
        raise KnowledgeInvalidStateError("effective_to must be after effective_from.")

    latest_version = db.scalar(
        select(func.max(KnowledgeDocument.version)).where(
            KnowledgeDocument.hospital_id == hospital_id,
            KnowledgeDocument.source_label == source_label,
            KnowledgeDocument.locale == locale.value,
        )
    )
    next_version = (latest_version or 0) + 1
    doc = KnowledgeDocument(
        hospital_id=hospital_id,
        title=title.strip(),
        locale=locale.value,
        source_label=source_label.strip(),
        version=next_version,
        status="draft",
        raw_text=raw_text.strip(),
        content_checksum=compute_content_checksum(raw_text),
        effective_from=effective_from,
        effective_to=effective_to,
        created_by_user_id=actor_user_id,
    )
    db.add(doc)
    db.flush()
    record_audit_event(
        db,
        "knowledge.draft_created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="knowledge_document",
        target_id=doc.document_id,
        details={"locale": doc.locale, "version": str(doc.version)},
        commit=False,
    )
    db.commit()
    db.refresh(doc)
    return doc


def approve_document(
    db: Session,
    *,
    hospital_id: UUID,
    document_id: UUID,
    actor_user_id: UUID,
    effective_from: datetime | None = None,
    effective_to: datetime | None = None,
    now: datetime | None = None,
) -> KnowledgeDocument:
    doc = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.hospital_id == hospital_id,
            KnowledgeDocument.document_id == document_id,
        )
    )
    if doc is None:
        raise KnowledgeDocumentNotFound("Knowledge document not found.")
    if doc.status != "draft":
        raise KnowledgeInvalidStateError("Only draft knowledge documents can be approved.")

    eff_from = effective_from if effective_from is not None else doc.effective_from
    eff_to = effective_to if effective_to is not None else doc.effective_to
    if eff_from and eff_to and eff_to <= eff_from:
        raise KnowledgeInvalidStateError("effective_to must be after effective_from.")

    chunks = chunk_document_text(doc.raw_text)
    if not chunks:
        raise KnowledgeInvalidStateError("Knowledge document contains no extractable text.")

    # Supersede previously approved versions for the same (hospital, source_label, locale)
    prior_approved = db.scalars(
        select(KnowledgeDocument).where(
            KnowledgeDocument.hospital_id == hospital_id,
            KnowledgeDocument.source_label == doc.source_label,
            KnowledgeDocument.locale == doc.locale,
            KnowledgeDocument.status == "approved",
            KnowledgeDocument.document_id != doc.document_id,
        )
    ).all()
    for prior in prior_approved:
        prior.status = "superseded"
        db.execute(
            delete(KnowledgeChunk)
            .where(
                KnowledgeChunk.hospital_id == hospital_id,
                KnowledgeChunk.document_id == prior.document_id,
            )
            .execution_options(synchronize_session=False)
        )

    current_time = now or datetime.now(timezone.utc)
    doc.status = "approved"
    doc.effective_from = eff_from
    doc.effective_to = eff_to
    doc.approved_by_user_id = actor_user_id
    doc.approved_at = current_time

    for idx, (anchor, chunk_text) in enumerate(chunks):
        db.add(
            KnowledgeChunk(
                hospital_id=hospital_id,
                document_id=doc.document_id,
                chunk_index=idx,
                section_anchor=anchor,
                text=chunk_text,
            )
        )

    record_audit_event(
        db,
        "knowledge.approved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="knowledge_document",
        target_id=doc.document_id,
        details={"locale": doc.locale, "version": str(doc.version), "chunks": str(len(chunks))},
        commit=False,
    )
    db.commit()
    db.refresh(doc)
    return doc


def revoke_document(
    db: Session,
    *,
    hospital_id: UUID,
    document_id: UUID,
    actor_user_id: UUID,
    now: datetime | None = None,
) -> KnowledgeDocument:
    doc = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.hospital_id == hospital_id,
            KnowledgeDocument.document_id == document_id,
        )
    )
    if doc is None:
        raise KnowledgeDocumentNotFound("Knowledge document not found.")
    if doc.status == "revoked":
        return doc

    doc.status = "revoked"
    doc.revoked_at = now or datetime.now(timezone.utc)
    db.execute(
        delete(KnowledgeChunk)
        .where(
            KnowledgeChunk.hospital_id == hospital_id,
            KnowledgeChunk.document_id == doc.document_id,
        )
        .execution_options(synchronize_session=False)
    )
    record_audit_event(
        db,
        "knowledge.revoked",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="knowledge_document",
        target_id=doc.document_id,
        details={"locale": doc.locale, "version": str(doc.version)},
        commit=False,
    )
    db.commit()
    db.refresh(doc)
    return doc


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text) if len(tok) >= 2}


def retrieve_approved_chunks(
    db: Session,
    *,
    hospital_id: UUID,
    query: str,
    locale: AssistantLanguage,
    limit: int = 5,
    now: datetime | None = None,
) -> list[RetrievedChunk]:
    current_time = now or datetime.now(timezone.utc)
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    base_filters = (
        KnowledgeDocument.hospital_id == hospital_id,
        KnowledgeChunk.hospital_id == hospital_id,
        KnowledgeDocument.status == "approved",
        KnowledgeDocument.locale == locale.value,
        or_(
            KnowledgeDocument.effective_from.is_(None),
            KnowledgeDocument.effective_from <= current_time,
        ),
        or_(
            KnowledgeDocument.effective_to.is_(None),
            KnowledgeDocument.effective_to >= current_time,
        ),
    )

    dialect_name = db.bind.dialect.name if db.bind is not None else ""
    if dialect_name == "postgresql":
        ts_vector = func.to_tsvector("simple", KnowledgeChunk.text)
        ts_query = func.websearch_to_tsquery("simple", cleaned_query)
        rank_expr = func.ts_rank_cd(ts_vector, ts_query)
        rows = db.execute(
            select(KnowledgeChunk, KnowledgeDocument, rank_expr.label("score"))
            .join(
                KnowledgeDocument,
                (KnowledgeChunk.hospital_id == KnowledgeDocument.hospital_id)
                & (KnowledgeChunk.document_id == KnowledgeDocument.document_id),
            )
            .where(*base_filters, ts_vector.op("@@")(ts_query))
            .order_by(rank_expr.desc())
            .limit(limit)
        ).all()
        return [
            RetrievedChunk(
                document_id=doc.document_id,
                title=doc.title,
                version=doc.version,
                source_label=doc.source_label,
                section_anchor=chunk.section_anchor,
                text=chunk.text,
                score=float(score),
            )
            for chunk, doc, score in rows
        ]

    # Portable lexical scoring baseline (SQLite / fallback)
    query_terms = _tokenize(cleaned_query)
    if not query_terms:
        return []

    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument)
        .join(
            KnowledgeDocument,
            (KnowledgeChunk.hospital_id == KnowledgeDocument.hospital_id)
            & (KnowledgeChunk.document_id == KnowledgeDocument.document_id),
        )
        .where(*base_filters)
    ).all()

    scored: list[RetrievedChunk] = []
    lowered_query = cleaned_query.lower()
    for chunk, doc in rows:
        chunk_terms = _tokenize(f"{doc.title} {chunk.section_anchor or ''} {chunk.text}")
        overlap = len(query_terms & chunk_terms)
        if overlap == 0:
            continue
        score = overlap / len(query_terms)
        if lowered_query in chunk.text.lower():
            score += 0.5
        scored.append(
            RetrievedChunk(
                document_id=doc.document_id,
                title=doc.title,
                version=doc.version,
                source_label=doc.source_label,
                section_anchor=chunk.section_anchor,
                text=chunk.text,
                score=score,
            )
        )

    scored.sort(key=lambda item: item.score, reverse=True)
    return scored[:limit]
