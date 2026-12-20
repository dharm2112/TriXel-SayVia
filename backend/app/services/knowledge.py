from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import re
import unicodedata
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.schemas import AssistantLanguage
from app.services.audit import record_audit_event

DEFAULT_CHUNK_MAX_CHARS = 1200
DEFAULT_CHUNK_OVERLAP_CHARS = 150
# Preserve full Devanagari (\u0900-\u097F) and Gujarati (\u0A80-\u0AFF) words including matras.
_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0900-\u097F\u0A80-\u0AFF]+", re.UNICODE)
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "about", "at", "be", "can", "do", "does", "for",
        "from", "how", "i", "in", "is", "it", "me", "my", "of", "on", "or",
        "please", "tell", "the", "to", "what", "when", "where", "which", "who",
        "છે", "અને", "નો", "ની", "નું", "ના", "માં", "થી", "પર", "શું", "કેવી", "ક્યાં",
        "है", "हैं", "का", "की", "के", "में", "से", "को", "और", "क्या", "कहाँ", "कब",
    }
)
MIN_RELEVANCE_SCORE = 0.25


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


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip().casefold()


def _stem_token(token: str) -> str:
    if token.isascii() and len(token) > 4:
        if token.endswith("ies") and len(token) > 5:
            return token[:-3] + "y"
        if token.endswith("ing") and len(token) > 6:
            return token[:-3]
        if token.endswith("es") and len(token) > 5:
            return token[:-2]
        if token.endswith("s") and not token.endswith("ss"):
            return token[:-1]
    return token


def _tokenize_list(text: str) -> list[str]:
    normalized = _normalize_text(text)
    raw = [tok for tok in _TOKEN_RE.findall(normalized) if len(tok) >= 2]
    filtered = [_stem_token(tok) for tok in raw if tok not in _STOPWORDS]
    if filtered:
        return filtered
    return [_stem_token(tok) for tok in raw]


def _tokenize(text: str) -> set[str]:
    return set(_tokenize_list(text))


def _char_trigrams(text: str) -> set[str]:
    cleaned = re.sub(r"\s+", " ", _normalize_text(text))
    if len(cleaned) < 3:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 3] for i in range(len(cleaned) - 2)}


def _rank_candidates(
    rows: list[tuple[KnowledgeChunk, KnowledgeDocument]],
    *,
    cleaned_query: str,
    limit: int,
    min_score: float | None = None,
) -> list[RetrievedChunk]:
    query_tokens = _tokenize_list(cleaned_query)
    query_terms = set(query_tokens)
    query_trigrams = _char_trigrams(cleaned_query)
    normalized_query = _normalize_text(cleaned_query)
    if not query_terms and not query_trigrams:
        return []

    doc_tokens_list: list[list[str]] = []
    doc_freq: Counter[str] = Counter()
    total_len = 0
    for chunk, doc in rows:
        combined_tokens = _tokenize_list(
            f"{doc.title} {doc.title} {chunk.section_anchor or ''} {chunk.text}"
        )
        doc_tokens_list.append(combined_tokens)
        total_len += len(combined_tokens)
        for term in set(combined_tokens):
            doc_freq[term] += 1

    num_docs = max(len(rows), 1)
    avgdl = max(total_len / num_docs, 1.0)
    k1 = 1.5
    b = 0.75

    scored: list[RetrievedChunk] = []
    for (chunk, doc), doc_tokens in zip(rows, doc_tokens_list):
        tf = Counter(doc_tokens)
        dl = max(len(doc_tokens), 1)
        bm25 = 0.0
        for term in query_terms:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            df = doc_freq.get(term, 0)
            idf = math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))
            bm25 += idf * ((freq * (k1 + 1.0)) / (freq + k1 * (1.0 - b + b * (dl / avgdl))))

        title_terms = _tokenize(doc.title)
        anchor_terms = _tokenize(chunk.section_anchor or "")
        body_terms = _tokenize(chunk.text)
        all_terms = title_terms | anchor_terms | body_terms

        overlap_count = len(query_terms & all_terms)
        title_ratio = len(query_terms & title_terms) / max(len(query_terms), 1)
        anchor_ratio = len(query_terms & anchor_terms) / max(len(query_terms), 1)
        body_ratio = len(query_terms & body_terms) / max(len(query_terms), 1)

        candidate_text_norm = _normalize_text(
            f"{doc.title} {chunk.section_anchor or ''} {chunk.text}"
        )
        phrase_bonus = 0.6 if normalized_query and normalized_query in candidate_text_norm else 0.0

        # Character 3-gram overlap handles Indic matra inflections and minor spelling variants.
        trigram_sim = 0.0
        if query_trigrams:
            cand_trigrams = _char_trigrams(f"{doc.title} {chunk.section_anchor or ''} {chunk.text}")
            if cand_trigrams:
                trigram_sim = len(query_trigrams & cand_trigrams) / len(query_trigrams)

        if overlap_count == 0 and trigram_sim < 0.28 and phrase_bonus == 0.0:
            continue

        score = (
            bm25
            + (1.6 * title_ratio)
            + (1.2 * anchor_ratio)
            + (0.8 * body_ratio)
            + phrase_bonus
            + (1.4 * trigram_sim if (overlap_count > 0 or trigram_sim >= 0.28) else 0.0)
        )
        threshold = MIN_RELEVANCE_SCORE if min_score is None else min_score
        if score < threshold:
            continue

        scored.append(
            RetrievedChunk(
                document_id=doc.document_id,
                title=doc.title,
                version=doc.version,
                source_label=doc.source_label,
                section_anchor=chunk.section_anchor,
                text=chunk.text,
                score=round(score, 6),
            )
        )

    scored.sort(key=lambda item: item.score, reverse=True)

    # Diversity pass: prefer up to 2 chunks per document first, then backfill if needed.
    diverse: list[RetrievedChunk] = []
    overflow: list[RetrievedChunk] = []
    per_doc_count: Counter[UUID] = Counter()
    for item in scored:
        if per_doc_count[item.document_id] < 2:
            diverse.append(item)
            per_doc_count[item.document_id] += 1
        else:
            overflow.append(item)
    return (diverse + overflow)[:limit]


def retrieve_approved_chunks(
    db: Session,
    *,
    hospital_id: UUID,
    query: str,
    locale: AssistantLanguage,
    limit: int = 5,
    now: datetime | None = None,
    min_score: float | None = None,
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
        search_doc = func.concat_ws(
            " ",
            KnowledgeDocument.title,
            func.coalesce(KnowledgeChunk.section_anchor, ""),
            KnowledgeChunk.text,
        )
        ts_vector = func.to_tsvector("simple", search_doc)
        raw_terms = [tok for tok in _TOKEN_RE.findall(_normalize_text(cleaned_query)) if len(tok) >= 2]
        or_query = " | ".join(dict.fromkeys(raw_terms[:12]))
        if or_query:
            ts_query = func.to_tsquery("simple", or_query)
            rank_expr = func.ts_rank_cd(ts_vector, ts_query)
            pg_rows = db.execute(
                select(KnowledgeChunk, KnowledgeDocument)
                .join(
                    KnowledgeDocument,
                    (KnowledgeChunk.hospital_id == KnowledgeDocument.hospital_id)
                    & (KnowledgeChunk.document_id == KnowledgeDocument.document_id),
                )
                .where(*base_filters, ts_vector.op("@@")(ts_query))
                .order_by(rank_expr.desc())
                .limit(max(limit * 4, 20))
            ).all()
            if pg_rows:
                reranked = _rank_candidates(
                    [(c, d) for c, d in pg_rows],
                    cleaned_query=cleaned_query,
                    limit=limit,
                    min_score=min_score,
                )
                if reranked:
                    return reranked

    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument)
        .join(
            KnowledgeDocument,
            (KnowledgeChunk.hospital_id == KnowledgeDocument.hospital_id)
            & (KnowledgeChunk.document_id == KnowledgeDocument.document_id),
        )
        .where(*base_filters)
    ).all()
    if not rows:
        return []
    return _rank_candidates(
        [(c, d) for c, d in rows],
        cleaned_query=cleaned_query,
        limit=limit,
        min_score=min_score,
    )
