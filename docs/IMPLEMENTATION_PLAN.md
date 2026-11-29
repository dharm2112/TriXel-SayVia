# VoiceCare Next-Stage Implementation Plan

## Status and prerequisites

This plan translates [AI_INTELLIGENCE_ARCHITECTURE.md](./AI_INTELLIGENCE_ARCHITECTURE.md) into an ordered, backend-focused execution sequence for the next stage of VoiceCare. **Backend Phases 1, 2, 3, and 5 are implemented and covered by unit/mocked contract tests (`backend/tests/`), and Phase 6 readiness checklist/drills are started.** External owner gates (Phase 0), real-device Sarvam audio benchmarking, Phase 4 (`pgvector` embedding evaluation), PostgreSQL integration re-verification, and live pilot sign-off remain pending under the constraints below:

- Preserve the existing Next.js, FastAPI, SQLAlchemy/Alembic, and PostgreSQL modular monolith.
- Preserve existing working features (public directory, navigation, staff auth/patients/appointments, deterministic voice fallback).
- No Docker, no additional paid services, no new hosting, no real patient data, and no secrets in documentation or source.
- Sarvam AI is the planned STT/TTS target and must not be marked integrated or verified until adapter tests and real-device audio benchmarks pass.

---

## Phase 0: Owner Decisions & Account Gates

**Goal:** Clear external, legal, and configuration prerequisites before writing code.

- Confirm synthetic-only data scope for all voice, RAG, and LLM tests.
- Provision Sarvam AI account, confirm available signup credits and rate limits, and configure/verify **zero-day Model API data retention**.
- Confirm acceptable PostgreSQL host/region (for future Render pairing) and whether `pgvector` is supported on that host.
- Sign off on:
  - Local `Qwen3-4B` (Ollama-compatible) for synthetic prototype development.
  - Session memory bounds (10 turns, 15-min idle / 60-min absolute TTL).
  - Slice-1 knowledge authoring path (admin-entered text vs. allow-listed file upload).
  - Per-language acceptance thresholds (`gu-IN`, `hi-IN`, `en-IN`) for STT, TTS, and RAG Recall@k / MRR.

**Exit gate:** Written owner sign-off on the 9 unresolved decisions in [AI_INTELLIGENCE_ARCHITECTURE.md](./AI_INTELLIGENCE_ARCHITECTURE.md).

---

## Phase 1: Voice Session Hardening & Abuse Controls

**Goal:** Replace the process-local `_CONVERSATION_TURNS` dictionary in `backend/app/services/voice_assistant.py` with a durable, isolated, expiring session foundation before adding LLM or RAG state.

1. **Database & Schema (PostgreSQL + Alembic):**
   - Add `voice_conversation_sessions` (and bounded turn table or JSONB turn list) with `hospital_id`, optional `staff_user_id`, one-way hashed ≥256-bit capability token, `locale`, `last_used_at`, `expires_at`, and `cleared_at`.
   - Enforce composite/tenant scoping and index `(hospital_id, expires_at)`.
2. **Backend Session Service:**
   - Issue opaque capability via `POST /api/v1/voice/sessions` (requires explicit locale + UI consent flag; derives `hospital_id` server-side).
   - Enforce 15-min idle / 60-min absolute expiry on every read/write; retain at most 10 short turns tagged by locale.
   - Implement `DELETE /api/v1/voice/sessions/current` to clear turns and revoke the capability (`204` only after commit; add `DELETE` to CORS `allow_methods` if direct cross-origin calls are used).
3. **Rate Limiting & Privacy Logging:**
   - Add application-level rate limiting on public `/api/v1/voice/*` routes without blocking emergency help.
   - Verify `Cache-Control: no-store` on all voice responses and zero transcript/token logging.
4. **Verification:**
   - Automated tests for expiry, explicit clear, 10-turn bound, guessed/revoked tokens, concurrent turns, and cross-hospital/cross-user isolation.

---

## Phase 2: Sarvam AI STT & TTS Integration

**Goal:** Implement Sarvam Saaras v4 STT and Bulbul v4 Flash TTS behind the existing `SpeechProvider` protocol in `backend/app/services/speech.py`, keeping `AzureSpeechAdapter` intact until Sarvam passes verification.

1. **Configuration (`backend/app/config.py`):**
   - Add backend-only `speech_provider: Literal["azure", "sarvam"]` and `sarvam_api_key: SecretStr | None` (never exposed to `NEXT_PUBLIC_*` or logs).
2. **Sarvam Adapter (`backend/app/services/speech.py`):**
   - `transcribe(audio, language)`: validate WAV format, duration, and ≤2 MiB size; call Sarvam Saaras v4 REST with `api-subscription-key` and user-selected locale (`gu-IN`, `hi-IN`, `en-IN`); do not persist audio.
   - `synthesize(text, language)`: enforce ≤2,500-char limit; call Sarvam Bulbul v4 Flash REST; decode base64 JSON audio (WAV default or configured MP3) and return truthful `media_type` from `POST /api/v1/voice/synthesize`.
   - Map `402` (`VOICE_CREDITS_EXHAUSTED`), `429`/`503` (`VOICE_RATE_LIMITED` / `VOICE_PROVIDER_UNAVAILABLE`), and timeouts to sanitized errors; never retry `402`/403 or ambiguous billable `POST` timeouts.
3. **Verification:**
   - Mocked HTTP contract tests for all 3 locales, base64 audio decoding, error mapping, and fallback to text.
   - **Real-device manual benchmark** (phones/tablets, quiet + reception noise, consented non-clinical scripts) across `gu-IN`, `hi-IN`, and `en-IN`; record WER/corrections, latency, TTS intelligibility, and credit usage.

---

## Phase 3: Hospital Knowledge Ingestion, Approval & RAG Baseline (FTS First)

**Goal:** Build the staff-managed knowledge lifecycle and a zero-model PostgreSQL full-text search (FTS) baseline with strict tenant and approval isolation.

1. **Database & Schema (PostgreSQL + Alembic):**
   - Add `knowledge_documents` (`hospital_id`, `title`, `locale`, `source_label`, `version`, `status` [`draft`/`approved`/`revoked`/`superseded`], `effective_from`, `effective_to`, `content_checksum`, `approved_by_user_id`, timestamps) and `knowledge_chunks` (`hospital_id`, `document_id`, `chunk_index`, `section_anchor`, `text`, composite FK to `knowledge_documents`).
2. **Staff Knowledge Administration API:**
   - `POST /api/v1/staff/knowledge-documents`: create immutable `draft` from admin-entered text (and allow-listed non-scanned files if approved in Phase 0).
   - `POST /api/v1/staff/knowledge-documents/{id}/approve`: `hospital_admin` + CSRF + audit event; atomically mark prior active version `superseded` and index chunks.
   - Support revocation/expiry so stale or revoked versions are immediately excluded.
3. **FTS Retrieval Service:**
   - Filter by server-derived `hospital_id`, `status = 'approved'`, active effective dates, and `locale` **before** ranking.
   - Return top-k (≤5) snippets with server-generated `SourceReference` metadata; keep dynamic DB lookups (hours, departments, doctors, routes) strictly separate.
4. **Verification:**
   - Build a fixed, human-reviewed synthetic multilingual evaluation set (`gu-IN`, `hi-IN`, `en-IN`, code-mixed, no-answer, revoked/expired, cross-hospital, and prompt-injection cases).
   - Measure Recall@k, MRR, and zero cross-tenant leakage.

---

## Phase 4: Multilingual Embeddings & `pgvector` Benchmark

**Goal:** Evaluate whether dense/hybrid retrieval improves multilingual recall enough to justify adding `pgvector` and local embedding inference.

1. **Host & Extension Check:**
   - Verify `pgvector` availability on local PostgreSQL 17 and the target hosted PostgreSQL service.
2. **Offline Benchmark:**
   - Chunk approved synthetic documents at ~300–450 tokens (~50-token overlap, ≤512 tokens with `passage: ` prefix) using `intfloat/multilingual-e5-base` (768-dim).
   - Compare **PostgreSQL FTS** vs. **E5-base + `pgvector`** (and **FTS + E5 hybrid**) on the Phase 3 query set. Evaluate `BAAI/bge-m3` only if E5 + FTS misses acceptance thresholds.
3. **Decision Gate:**
   - Adopt `pgvector` + embedding model (storing `embedding_model` and revision per chunk) only if measured Recall@k/MRR gains justify the migration, index, and compute footprint; otherwise retain PostgreSQL FTS.

---

## Phase 5: Structured LLM Orchestration (`Qwen3-4B`) & Safety Boundaries

**Goal:** Add `AssistantDecision` structured output locally behind a replaceable `LLMProvider` interface, preserving deterministic safety gates and read-only boundaries.

1. **Pydantic Contracts (`backend/app/schemas.py`):**
   - Implement `AssistantDecision` (model-proposed, `extra="forbid"`, `strict=True`) and `AssistantTurnResult` (server-owned `source_references` and `execution_status`).
   - Enforce cross-field validators (`retrieval.required` -> non-empty `query`, `ActionName.NONE` -> empty `parameters`, non-downgradable safety flags).
2. **Deterministic Pre-Gate & Orchestrator:**
   - Run emergency and medical-advice keyword/safety checks **before** calling the LLM or RAG.
   - Pass bounded session turns + untrusted-data-marked RAG snippets to local `Qwen3-4B` (Ollama-compatible endpoint, short context, non-thinking mode, strict timeout).
   - On malformed JSON, invalid enum, timeout, or outage: fall back deterministically to safe localized clarification or human-help routing (`MODEL_OUTPUT_INVALID` / `VOICE_PROVIDER_UNAVAILABLE`).
3. **Capability & Execution Gate:**
   - Backend capability registry allows only read-only public actions (`get_hospital_info`, `list_departments`, `list_doctors`, `find_configured_route`) and explicitly rejects `register_patient`, `look_up_appointment`, and `book_appointment`.
4. **New Turn Endpoint:**
   - Expose `POST /api/v1/voice/turns` returning `AssistantTurnResult` while keeping `/api/v1/voice/respond` compatible during transition.
5. **Verification:**
   - Contract tests for schema strictness, malformed LLM outputs, prompt-injection inside retrieved chunks, language switching confirmation, and zero unauthorized writes.

---

## Phase 6: Security, Privacy & Pilot Readiness Gate

**Goal:** Complete end-to-end verification before any pilot consideration.

- Audit-log review (no raw transcripts, tokens, secrets, or PHI in logs or `audit_events`).
- PostgreSQL concurrency, tenant-isolation, and backup/restore verification.
- Rehearsal of emergency `tel:112` / staffed-desk fallback and provider outage drills.
- Separate owner, legal, and security sign-off before enabling any hosted LLM or patient-identifiable workflow.
