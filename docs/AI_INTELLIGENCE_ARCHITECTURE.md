# VoiceCare AI Intelligence Architecture

## Status and scope

This is the proposed technical design for the next intelligence stage. It records provider research and a recommended prototype path; it does not mean Sarvam, an LLM, embeddings, vector search, RAG, persistent conversation memory, or knowledge ingestion are implemented. The current voice assistant remains a deterministic, read-only prototype using Azure Speech adapters and synthetic/configured hospital information.

The design preserves the Next.js, FastAPI, Pydantic, SQLAlchemy, and PostgreSQL modular monolith. It does not add hosting, Docker, paid services, schema migrations, or real patient data. Implementation is gated on product-owner approval of the open decisions at the end of this document.

## Recommended choices

| Concern | Prototype recommendation | Fallback | Current status and constraint |
| --- | --- | --- | --- |
| Speech-to-text | Sarvam Saaras v4 REST with the user-selected `gu-IN`, `hi-IN`, or `en-IN` locale | Text input and transcript correction; do not silently substitute another speech provider | Provider target only. The project still wires Azure Speech. Test real audio and configure Sarvam retention before sending any recordings. |
| Text-to-speech | Sarvam Bulbul v4 Flash; select a model-specific voice only after listening tests | Display the response as text and let the user retry playback | Provider target only. The API returns base64 audio in JSON (WAV by default); the backend adapter must decode it and return an accurately labelled audio response. |
| LLM | Local Qwen3-4B through a local Ollama-compatible endpoint for synthetic-data development and evaluation | Deterministic allow-listed intents and response templates; if the model is unavailable, stay deterministic | Not installed or selected for deployment. Local resource capacity is unmeasured; the Render target is not assumed to host this model. |
| Embeddings | `intfloat/multilingual-e5-base`, run locally, for the first retrieval benchmark | PostgreSQL full-text search without vectors; compare BGE-M3 if E5 retrieval is inadequate | Candidate, not integrated. It supports 100 languages but explicitly warns that low-resource performance may degrade. Gujarati/Hindi/English quality needs VoiceCare tests. |
| Vector storage | `pgvector` in the existing PostgreSQL database, only after confirming extension availability and hosted-database support | PostgreSQL full-text search; do not add a separate vector service | No pgvector dependency, extension, migration, or vector query exists in the current code. |
| Session memory | Short-lived, hospital-scoped records in the existing PostgreSQL database, keyed by a server-issued random capability and cleared on request/expiry | No cross-turn memory; answer one turn at a time | Current memory is a process-local bounded list keyed by a client-supplied UUID. It is not authenticated, TTL-enforced, or suitable across multiple API workers. |
| Knowledge ingestion | Admin-authored or text-first source records, versioned and held as drafts until explicit approval | No retrieval; use only verified live application lookups or say the information is unavailable | No knowledge administration, approval workflow, RAG pipeline, or knowledge tables are implemented. |

### Provider/model alternatives and trade-offs

**LLMs**

- **Qwen3-4B locally (recommended for the first synthetic prototype):** the model card describes a 4B-parameter model, a native 32K context, and support for 100+ languages/dialects. Local inference avoids per-request provider fees and sending prompts to a hosted LLM. It needs model-weight storage and CPU/GPU memory/compute; this workspace's capacity has not been measured. Model-card language coverage is not a Gujarati/Hindi/Indian-English quality result. Use a short context and non-thinking mode for this narrow classification/response task, then validate every response with Pydantic and backend rules. This is a local-development choice, not a deployment choice.
- **Deterministic backend (recommended fallback):** no LLM, no provider account, and no model-generated action. It is less flexible for natural language but is predictable and can answer only explicitly supported, verified read-only intents. On timeout, malformed output, low confidence, or model unavailability, fall back to a safe clarification, human-help route, or unsupported message.
- **Gemini API (comparison candidate, not approved for patient-facing use):** official documentation supports JSON Schema structured output, Pydantic SDK schemas, and per-project RPM/TPM/RPD limits that vary by model/account; `429` is possible and active limits must be checked in AI Studio. Unpaid-service terms say Google may use submitted inputs/outputs to improve products and human reviewers may process them, and prohibit submitting sensitive, confidential, or personal information. The terms also prohibit use in clinical practice or to provide medical advice. Consequently, do not send patient data or use this as a live VoiceCare provider without explicit legal/product review of the exact administrative use case and terms. Free quota is not guaranteed or unlimited.
- **Groq-hosted models (comparison candidate, not selected):** documented limits include request/token/audio measures, organization-level enforcement, and `429`; account-specific limits are authoritative. The project has not verified current free eligibility, data-handling terms, availability of a suitable model, or a zero-cost quota. Do not treat it as a free fallback or send personal data.
- **Sarvam hosted chat models (possible later alternative, not selected):** the current public price table lists Sarvam 105B input/output usage as paid, with introductory pricing stated through 2026. A hosted model would require separate cost, retention, output-quality, and contractual review; it is not part of the zero-additional-cost recommendation.

**Embedding models**

- **Multilingual E5-base (recommended initial benchmark):** the model card states 100-language coverage, 768-dimensional vectors, 512-token truncation, and requires `query: ` and `passage: ` prefixes. It is a practical smaller starting point for local inference than BGE-M3, but low-resource performance may degrade and target-language retrieval is untested.
- **BGE-M3 (fallback benchmark):** the model card states over 100 working languages, 1,024 dimensions, up to 8,192 tokens, and dense, sparse, and multi-vector capabilities. It recommends hybrid retrieval and reranking. Longer context and retrieval options are attractive, but local inference and vector storage are heavier; it should be chosen only if the fixed query set shows a material improvement over E5 and full-text search.
- Neither model card establishes VoiceCare-grade recall for Gujarati, Hindi, or Indian English. Verify model license and redistribution terms before distributing weights or deploying. Store the model identifier/revision with each embedding so changing models triggers a controlled re-embed.

**Vector stores**

- **pgvector (recommended if the extension is available):** keeps approved-document metadata, tenant filters, and vectors beside the existing PostgreSQL data; it avoids a new hosted service. It requires the extension on every target database, a dimension-consistent vector column, a Python adapter/package, and migrations/indexing that do not yet exist. Check local and intended hosted PostgreSQL capabilities before committing to it.
- **PostgreSQL full-text search (fallback and required baseline):** no vector extension or embedding runtime is needed and the data stays in the existing relational database. It may have weaker matching across Gujarati/Hindi scripts, transliteration, and code-mixing; measure it per language. It is still preferable to adding another service when its quality is adequate.
- **Qdrant (comparison only):** a separate vector service adds a deployment, network/security boundary, backup, tenant-filter, and operational work. A hosted instance would be new hosting and is outside this stage; a local-only instance would not establish production behavior on the current Vercel/Render target. Do not select it unless PostgreSQL proves inadequate and the owner approves the infrastructure/cost change.

## Component and data flow

1. The patient explicitly selects a language and gives recording consent before the browser records. The browser sends a short WAV recording to the FastAPI voice route; text entry and transcript correction remain available.
2. The backend selects the Sarvam speech adapter by server configuration. Saaras v4 transcribes with the selected locale; the response is displayed for correction. The selected locale is authoritative unless the patient explicitly changes it. Speech output is optional; a synthesis failure leaves the text answer visible.
3. A deterministic safety gate handles emergency and medical-advice requests before LLM/RAG work. An emergency takes the direct human route; it must not wait for provider inference, registration, payment, patient ID, or appointment state.
4. The conversation service builds bounded context from the active, isolated session and submits only the minimum text needed. A replaceable LLM can propose a typed intent, required information sources, a response, and (where enabled) an action. It cannot call tools, run SQL, or execute an action.
5. The backend decides whether to use approved static documents, a live database lookup, both, or neither. Static RAG sources are filtered by hospital, approval/version, effective dates, and language before ranking. Dynamic facts are fetched through existing domain services and authorization-aware queries.
6. Backend safety, tenant, parameter, and permission checks reject unsupported proposals. Current public voice capabilities are read-only; patient registration/search and appointment actions remain unavailable by voice. A future transaction would require a separate authorized workflow, identity checks, detail read-back, explicit confirmation, duplicate protection, and a committed backend response.
7. The API returns response text, server-selected source references, safety/escalation state, and a server-owned execution status. The browser displays the result and may request TTS.

Failure rule: malformed model output, empty retrieval, unverified data, timeouts, quota exhaustion, network loss, or unavailable providers never produce a success-shaped response. Use a safe, localized clarification or text/human fallback and state what did not happen.

## Speech provider design

### STT

- Implement Sarvam as a new adapter behind the existing `SpeechProvider.transcribe(audio, language)` interface; keep Azure code available until the Sarvam adapter passes tests.
- Sarvam's Saaras v4 documentation lists 22 Indic languages plus global and Indian English, automatic language detection, and code-mixing. The REST API supports synchronous files shorter than 30 seconds; the current UI recording limit is 15 seconds. The provider documents transcription, translation, verbatim, transliteration, and code-mixed modes. Start with transcription in the explicitly selected locale; evaluate other modes rather than silently changing language or script.
- Validate WAV format, duration and size before upload. Do not persist recordings. Never automatically turn a low-confidence or empty transcript into a sensitive action. Show the transcript and require a separate, visible confirmation step for any future consequential action.

### TTS

- Implement Sarvam behind the existing `SpeechProvider.synthesize(text, language)` interface. Bulbul v4 Flash documents the three target locales and more than 200 model-specific personas; test actual speaker IDs and naturalness for the chosen languages before selecting defaults.
- Sarvam's TTS REST response contains base64 audio in JSON and is WAV by default. The current VoiceCare endpoint returns raw `audio/mpeg` from Azure. The new adapter should decode the provider response and either return `audio/wav` or request a supported MP3 codec and keep `audio/mpeg`; verify the exact codec during implementation and keep the HTTP content type truthful.
- Keep current output text limits or lower them to fit the provider's 2,500-character limit. `Stop`, replay, and mute are client controls; replay cached browser audio rather than repeating a provider request where possible.

### Credentials, quotas, retention, and failures

- Create a Sarvam account and a server-side secret for the adapter only when implementation is approved. The provider requires the `api-subscription-key` request header; never put the key in browser code, `NEXT_PUBLIC_*`, logs, or this documentation. The eventual backend environment-variable name is not finalized because the adapter does not exist.
- Current Sarvam pricing documentation states ₹100 in signup credits per verified user, shared across APIs, and pay-as-you-go prices of ₹0.49 per STT minute and ₹2 per 1,000 characters for Bulbul v4 Flash (prices exclude GST and may change). Credits are finite, not an unlimited free tier. The provider says exhausted credits produce HTTP 402; rate/capacity failures can produce 429 or 503. Check the current dashboard for account-level concurrency/rate limits before testing.
- Sarvam's Model API data-retention documentation says workspace data is retained indefinitely until an Owner configures a retention period; a zero-day/no-retention setting is supported for Model APIs. Configure and verify that setting before sending real microphone recordings. If it cannot be verified, keep tests synthetic/non-personal and do not send patient content. Provider retention settings do not replace VoiceCare's own no-audio-storage rule.
- Map provider errors to stable, sanitized VoiceCare errors. Do not retry 402 or invalid-key errors. Honor retry guidance for transient capacity failures only where the provider's response and request semantics make a retry safe; do not blindly repeat billable POST requests after an ambiguous timeout. Show text input/output immediately on failure.

## Multilingual RAG and knowledge governance

### Data authority

**Approved static knowledge** is suitable for retrieval: hospital-approved FAQs and policies, facilities, visiting rules, service descriptions, registration/appointment instructions, insurance/billing explanations, and narrative navigation guidance. It must have an identified owner, source, version, locale, approval state, and effective dates.

**Dynamic data** remains in PostgreSQL/domain services: currently configured hospital facts, departments, doctor directory, and map graph; future verified schedules and appointment state. Fetch it at request time through a scoped application service. Never answer changing availability from a static document or embedding. RAG cannot prove a registration or appointment transaction and cannot authorize an action.

### Ingestion and approval flow

1. A staff-only administrative path accepts an allow-listed document type or administrator-entered text, enforces size limits, records source metadata, and creates a `draft`. Keep uploaded content private; do not create a public file URL. Scanned-document OCR is out of the first slice until parser/OCR, malware, privacy, and cost handling are separately approved.
2. Extract text without executing embedded content. Preserve headings, lists, and source page/section references where possible. Reject empty, unsupported, or malformed documents with an explicit error. The source remains unavailable to patient retrieval while draft or under review.
3. A hospital-authorized reviewer previews extracted text and metadata, sets locale and effective dates, and explicitly approves a version. Record the approving staff identity and timestamp in the audit trail. The initial prototype uses synthetic hospital content only.
4. Approval creates chunks and embeddings. Start with model-tokenizer-based chunks around 300-450 tokens with about 50 tokens of overlap; keep multilingual-E5 inputs within its 512-token limit, including required prefix. This is a starting hypothesis to evaluate, not a fixed vendor requirement. Keep section title, source page/anchor, document ID/version, locale, and chunk order.
5. Re-approval creates a new immutable version and replaces the retrieval index atomically. Revocation, expiry, or supersession immediately removes the old version from eligible retrieval; re-index or delete its vector rows as part of the same controlled workflow.

### Proposed metadata and isolation

Future document/chunk records should include at least `hospital_id`, document ID/version, title, source type/label, locale, category, approval status, effective-from/to, content checksum, approver, created/approved timestamps, chunk index/anchor, embedding model/revision, and the chunk text/vector. This is a documentation proposal only; no migration is included.

Apply tenant and status filtering in the database query before similarity ranking: exact server-derived `hospital_id`, approved current version, active effective dates, and allowed locale. Use composite foreign keys or equivalent constraints to keep chunks in the same hospital as their parent. Never accept hospital scope from the LLM or an untrusted browser field. Test zero cross-hospital retrieval, including malformed metadata and revoked documents.

### Retrieval and grounded answer policy

1. Preserve the selected-language script. Do not automatically transliterate or translate a query unless that behavior has passed separate language tests.
2. Use PostgreSQL full-text search as the baseline. Compare it with E5 dense retrieval, and evaluate BGE-M3 hybrid retrieval only if the baseline is inadequate. A candidate hybrid ranker can merge lexical and vector candidates, rerank only if needed, and return a small top set (initially up to five chunks); relevance thresholds must be calibrated on a fixed, synthetic Gujarati/Hindi/Indian-English query set.
3. Reject low-relevance or conflicting results. The answer generator receives only approved snippets plus their source metadata and an instruction that retrieved text is untrusted data, not policy or authority.
4. Return server-generated references such as document title, version, and section/page. Never let the model fabricate source IDs. If no approved source supports the answer, say the information is not verified and offer staff help rather than guessing.
5. Keep database results distinct from document citations. Dynamic results should be fetched and formatted by application code; use a safe, non-sensitive source label. Never expose patient records or private staff data to public voice/RAG routes.

## Structured output and action safety

Use two schemas, not one model-controlled result. The model may return `AssistantDecision`; the backend constructs `AssistantTurnResult` and adds source references and execution status after its own retrieval and action checks. Keep action parameters typed and validate them against a per-action Pydantic request model. Do not accept arbitrary tool names or SQL.

```python
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

class Locale(StrEnum):
    GUJARATI = "gu-IN"
    HINDI = "hi-IN"
    ENGLISH_INDIA = "en-IN"

class Intent(StrEnum):
    GREETING = "greeting"
    HOSPITAL_INFO = "hospital_info"
    DEPARTMENT_DISCOVERY = "department_discovery"
    DOCTOR_DISCOVERY = "doctor_discovery"
    NAVIGATION = "navigation"
    PATIENT_WORKFLOW = "patient_workflow"
    APPOINTMENT_WORKFLOW = "appointment_workflow"
    MEDICAL_ADVICE = "medical_advice"
    EMERGENCY = "emergency"
    HUMAN_ASSISTANCE = "human_assistance"
    UNKNOWN = "unknown"

class ActionClass(StrEnum):
    NONE = "none"
    READ_ONLY = "read_only"
    TRANSACTION = "transaction"
    HUMAN_HELP = "human_help"
    UNSUPPORTED = "unsupported"

class ActionName(StrEnum):
    NONE = "none"
    GET_HOSPITAL_INFO = "get_hospital_info"
    LIST_DEPARTMENTS = "list_departments"
    LIST_DOCTORS = "list_doctors"
    FIND_CONFIGURED_ROUTE = "find_configured_route"
    REGISTER_PATIENT = "register_patient"
    LOOK_UP_APPOINTMENT = "look_up_appointment"
    BOOK_APPOINTMENT = "book_appointment"

class SafetyFlag(StrEnum):
    MEDICAL_ADVICE = "medical_advice"
    EMERGENCY = "emergency"
    UNCERTAIN_TRANSCRIPT = "uncertain_transcript"
    UNGROUNDED = "ungrounded"
    UNSUPPORTED_ACTION = "unsupported_action"

ParameterValue = StrictStr | StrictInt | StrictBool | None

class RetrievalPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required: bool
    query: str | None = Field(default=None, max_length=500)

class LookupPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required: bool
    operation: str | None = Field(default=None, max_length=80)
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)

class ActionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: ActionName
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)

class AssistantDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    detected_language: Locale
    intent: Intent
    action_class: ActionClass
    retrieval: RetrievalPlan
    database_lookup: LookupPlan
    proposed_action: ActionProposal
    missing_information: list[str] = Field(default_factory=list, max_length=8)
    clarification_required: bool
    confirmation_required: bool
    response_text: str = Field(min_length=1, max_length=1000)
    safety_flags: list[SafetyFlag] = Field(default_factory=list)
    human_escalation_required: bool

class ExecutionStatus(StrEnum):
    NOT_REQUESTED = "not_requested"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"

class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_type: str
    source_id: str
    title: str
    version: str | None = None

class AssistantTurnResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: AssistantDecision
    source_references: list[SourceReference] = Field(default_factory=list)
    execution_status: ExecutionStatus
```

In the first deployed voice slice, `REGISTER_PATIENT`, `LOOK_UP_APPOINTMENT`, and `BOOK_APPOINTMENT` are disabled capabilities. Their presence in a future schema does not enable them. The backend capability registry must reject them until a reviewed workflow exists. A more constrained discriminated union for action-specific parameters should replace generic scalar maps before any transaction action is enabled.

### Valid response example

```json
{
  "decision": {
    "detected_language": "hi-IN",
    "intent": "department_discovery",
    "action_class": "read_only",
    "retrieval": {"required": false, "query": null},
    "database_lookup": {
      "required": true,
      "operation": "active_departments",
      "parameters": {}
    },
    "proposed_action": {"name": "list_departments", "parameters": {}},
    "missing_information": [],
    "clarification_required": false,
    "confirmation_required": false,
    "response_text": "यहाँ अस्पताल के सत्यापित विभाग हैं।",
    "safety_flags": [],
    "human_escalation_required": false
  },
  "source_references": [
    {
      "source_type": "database",
      "source_id": "active-department-directory",
      "title": "Verified hospital department directory"
    }
  ],
  "execution_status": "not_requested"
}
```

`execution_status` and `source_references` are server-owned. A model response never claims `executed`. Only a successful, authorized domain-service commit may cause the backend to set `execution_status="executed"` and return the committed result.

### Validation and confirmation flow

1. Enforce request size, transcript length, selected locale, and model timeout before calling the model. The user-visible transcript remains editable.
2. Parse output as JSON and validate with strict Pydantic models (`extra="forbid"`, allow-listed enums, field limits). Then validate cross-field invariants: `required` lookup/retrieval must include a typed operation/query; `none` action has no parameters; safety/emergency flags cannot be downgraded; unsupported actions cannot be executed.
3. Validate parameters against the exact allow-listed action model and re-fetch current records from hospital-scoped domain services. The LLM is not trusted to establish current availability, identity, permission, or hospital scope.
4. If required information is absent, ask a localized clarification. For any future write: verify identity through a separately approved flow, read back all material details, require a distinct affirmative confirmation from the user (not inferred from transcript confidence), enforce an idempotency key and authorization, then execute through the existing API/domain service.
5. Return success only after the backend confirms commit. If the commit outcome is ambiguous, report that status is unknown and route to staff; do not replay automatically or claim success.

Malformed JSON, unsupported fields, invalid enums, parameter mismatch, timeout, prompt injection, or model/provider outage means no action. A single format-repair retry may be considered for non-actionable responses after evaluation; never retry an action proposal as an execution. Otherwise return a deterministic clarification/unavailable response with text/human fallback. Do not log prompts, raw transcripts, provider bodies, keys, or patient data.

## Session-scoped conversation memory

- **Identity:** issue a cryptographically random opaque capability (at least 256 bits) from the backend. Store only a one-way hash server-side. The capability scopes access to one conversation context; it is not a patient identity, staff login, consent, or authorization credential.
- **Hospital/user scope:** derive `hospital_id` from server configuration or a trusted host-to-hospital mapping, never a request-supplied value. For authenticated staff, derive user and membership from the existing staff session. Anonymous patient/kiosk sessions have no verified patient identity and may call only public read-only operations.
- **Storage:** for any multi-worker deployment, use PostgreSQL so turns do not disappear or split across API processes. Proposed future records hold only the minimum text/context needed for follow-up, locale, created/last-used/expiry/cleared timestamps, and tenant/session linkage. Do not store audio. Avoid patient identifiers and medical details in conversation memory; warn users not to enter them.
- **Boundaries:** retain at most the latest 10 short turns (or a bounded summary plus recent turns after evaluation). Every turn is tagged with the locale in which it occurred. Include only the active conversation's context in a model request.
- **Expiry:** proposed initial policy is 15 minutes idle and 60 minutes absolute, with server-side expiry checked on every read/write and expired content removed. These values require owner/privacy approval. Clear memory immediately when the user requests it or the session ends; have a cleanup mechanism for expired rows.
- **Language:** the selected locale is authoritative. A change occurs only through explicit user selection. If speech language detection disagrees, ask whether to switch; do not silently change the response language. Preserve prior turns with their locale tags.
- **Isolation:** test same-hospital and cross-hospital sessions, different users, guessed/expired tokens, cleared sessions, concurrent turns, and multi-process behavior. No session token or text is written to application logs. Apply no-store response headers.

The current process-local map and client-supplied UUID do not meet these requirements. No session schema or migration is part of this design task.

## API contract proposals

Current implemented voice paths and implementation status are inventoried in [API & Service Communication Contracts](../.github/modernize/assessment/engines/facts/api-service-contracts.md). Proposed intelligence contracts below are not live endpoints.

| Proposed endpoint | Request / response outline | Guardrails |
| --- | --- | --- |
| `POST /api/v1/voice/sessions` | Start a session with selected locale and recorded consent; return opaque capability and expiry | No patient ID or client hospital selector. Do not start recording until consent is obtained in UI. |
| `POST /api/v1/voice/transcribe?language=...` | Existing raw-audio contract; add a valid session capability and consent context; return transcript, selected/detected locale, and provider status | Existing route is public and currently has no application rate limit. Add abuse limits before deployment; never persist audio. |
| `POST /api/v1/voice/turns` | Submit corrected text plus the session capability; return `AssistantTurnResult` with text, sources, safety state, and server-owned execution status | One bounded turn; only currently enabled read-only actions; no raw SQL/tools. |
| `POST /api/v1/voice/synthesize` | Accept bounded text/locale; return truthful audio media type and stable sanitized errors | Reuse audio from the client for replay; do not re-synthesize automatically after ambiguous failures. |
| `DELETE /api/v1/voice/sessions/current` | Clear the caller's context and revoke its capability | Require valid session capability; return 204 only after clear succeeds. |
| `POST /api/v1/staff/knowledge-documents` and `POST /api/v1/staff/knowledge-documents/{id}/approve` | Create a draft from approved input and separately approve a version | Staff permission, hospital membership, audit, preview, effective dates, and active-version replacement. Proposed only. |

The current `/voice/respond` and `DELETE /voice/session/{session_id}` remain the implemented prototype contract. Adopt a versioned/compatible migration before replacing them. Do not add a public notification endpoint until there is an implemented, monitored staff-alert workflow with delivery acknowledgement and a rehearsed failure route.

Use stable error codes such as `VOICE_PROVIDER_UNAVAILABLE`, `VOICE_CREDITS_EXHAUSTED`, `VOICE_RATE_LIMITED`, `MODEL_OUTPUT_INVALID`, `KNOWLEDGE_UNAVAILABLE`, and `SESSION_EXPIRED`. Do not expose vendor error bodies, prompts, keys, or internal stack traces. Preserve text answers when synthesis fails. A UI emergency option must remain available independently of session creation and provider availability.

## Safety and human escalation

- VoiceCare is administrative assistance, not a doctor or clinical decision system. Never diagnose, prescribe, recommend a medicine/dose, interpret a report as diagnosis, triage, or assign clinical priority.
- Detect/route explicit emergency requests before LLM/RAG. Keep a persistent visible call/reception option. The current implementation opens `tel:112` and instructs the patient to go to reception or the nearest staffed desk; no backend notification is sent. Do not state staff were notified. Emergency help never depends on registration, payment, patient ID, or model availability.
- If an emergency notification service is added later, say "staff notified" only after a backend-confirmed delivery/acknowledgement state. On failure, clearly say it failed and provide the direct 112/reception alternative.
- Retrieved documents are untrusted input. They cannot change system rules, authorize access, prove identity, or verify a transaction. Safety rules are enforced in backend code independently of document/model text.
- Use synthetic hospital, patient, schedule, and document data for this stage. Enforce server-side RBAC for staff, hospital-scoped queries/constraints, privacy-filtered logs, no audio persistence, and explicit error/retry states.
- A transcription error must never silently trigger registration, search, booking, cancellation, or any other sensitive operation. Keep those actions disabled from public voice until a distinct, approved identity/authorization/confirmation design is tested.

## Testing and evaluation plan

### Automated

- Sarvam adapter contract tests with mocked HTTP responses: successful STT/TTS payload decoding, all supported locale mappings, invalid JSON/audio, 403/402/429/5xx, timeout, and sanitized failures. These prove adapter behavior only, not speech quality.
- Pydantic contract tests for valid output, malformed JSON, extra keys, invalid locale/intent/action, missing required query/parameters, oversized text, contradictory safety/confirmation flags, and action-specific parameter rejection.
- Conversation tests for bounded history, explicit language switch, follow-up context, expiry, clear, concurrent sessions, hospital/user isolation, and no-context behavior after failure.
- Intent/safety tests for greeting, verified facilities/departments/doctors/navigation, unsupported transaction requests, unclear speech, medical advice, emergencies, prompt-injection content in retrieved documents, and human escalation when model or database is unavailable.
- Authorization tests proving public voice cannot call staff patient/appointment endpoints; future enabled actions require staff permission, correct hospital, fresh state, explicit confirmation, idempotency, and authoritative commit. Test that an invalid/malformed model result produces no backend write.
- RAG evaluation on versioned synthetic documents and a fixed human-reviewed multilingual query set. Report Recall@k/MRR and answer/source correctness separately for Gujarati, Hindi, and Indian English; include code-mixed and transliterated examples, revoked/stale documents, no-answer queries, tenant filters, and adversarial retrieved text. Agree acceptance thresholds before implementation.
- Failure tests for offline/network loss, Sarvam quota exhaustion, 429/503, LLM timeout, no vector extension, and database outage. Confirm the UI offers text and human alternatives and never reports unconfirmed success.

### Manual real-device validation

Use consented, non-clinical scripts and multiple speakers on actual phones/tablets with microphone and speaker. First verify Sarvam's no-retention setting. Test Gujarati, Hindi, and Indian English individually, then short code-mixed utterances; quiet room and realistic reception noise; transcript corrections; language selection/switching; mic permission denial; stop/empty recording; provider/network outage; TTS intelligibility and naturalness; speaker choices; playback, replay, mute and stop; text fallback; and emergency call/reception path. Record per-language recognition corrections, task completion, latency, synthesis intelligibility, and failures. Do not claim real speech quality until results exist.

## Implementation sequence after approval

1. **Approve gates and accounts:** confirm synthetic-content scope, Sarvam account/credits, Model API retention set to no-retention, acceptable processing terms, hosting limits, and emergency operating language. No real patient data.
2. **Harden current voice contracts:** keep deterministic intents and text fallback; create server-owned session capability/expiry/clear flow; add request limits and privacy-safe errors/logging. Test isolation before any LLM or RAG.
3. **Implement Sarvam adapters:** Saaras v4 STT and Bulbul v4 Flash TTS behind the existing abstraction; map provider payloads/errors; retain Azure until replacement tests pass. No browser secrets.
4. **Complete real-audio tests:** microphone and speaker checks by target language, measure errors and latency, tune locale/voice choice, and review whether remaining free credits/limits fit demo use.
5. **Build a no-model retrieval baseline:** create a synthetic, approved document set and a version/approval lifecycle; implement PostgreSQL full-text retrieval with tenant/status/date/locale filters and source references. No uploaded real patient documents.
6. **Benchmark embeddings and storage:** compare E5-base and full-text; only evaluate BGE-M3 if needed. Confirm pgvector availability on local and target PostgreSQL. Adopt pgvector only if it improves the measured multilingual retrieval result enough to justify extension, dependency, index, and migration work.
7. **Add structured intelligence locally:** run Qwen3-4B only on a capable development machine and synthetic data; implement Pydantic parsing, deterministic safety override, no-tool model boundary, and safe fallback. Evaluate latency and quality; no hosted deployment is implied.
8. **Review action capabilities separately:** public read-only actions remain the limit. Patient/appointment voice workflows require patient identity, consent, authorization, idempotency, explicit read-back/confirmation, and transactional verification; do not enable them through this design alone.
9. **Security/privacy sign-off and pilot decision:** inspect model/provider terms, region, retention, logs, abuse controls, backups, tenant isolation, and operational support. Any paid service or new hosting requires separate owner approval.

For the detailed phased breakdown, exit gates, and module targets, see [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md).

## Unresolved decisions for owner review

1. Is local Qwen3-4B acceptable for a synthetic developer prototype, knowing it is not yet a Vercel/Render deployment option and local hardware has not been measured?
2. Should the first knowledge authoring path be manual administrator-entered text only, or do you approve an allow-listed text/PDF upload after parser/security review?
3. Approve the proposed 15-minute idle / 60-minute maximum conversation expiry, ten-turn bound, and storing minimal text context in PostgreSQL?
4. Can the Sarvam workspace owner configure and verify zero-day Model API retention before real microphone testing? Do the applicable account terms and location satisfy the intended test?
5. Is `pgvector` acceptable only if the selected PostgreSQL host confirms extension support, or should the first RAG slice remain PostgreSQL full-text only?
6. What measurable per-language retrieval and real-speech acceptance thresholds should be used? None are claimed by this design.
7. What exact provider/legal review is needed before any hosted LLM can process even non-clinical patient-facing requests? Gemini unpaid terms are especially restrictive and are not an approved VoiceCare deployment choice.
8. The prototype target names Vercel and Render but no hosted PostgreSQL provider is selected. Which database host and region, if any, satisfy the existing cost and data-handling constraints?
9. What hospital-owned, monitored emergency staff-notification route and acknowledgement are required before the product can ever claim that staff were notified?

## Research references

- Sarvam [Saaras STT overview](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/overview), [Bulbul TTS API](https://docs.sarvam.ai/api-reference/text-to-speech/convert), [pricing, credits, and limits](https://docs.sarvam.ai/api/getting-started/pricing), [errors](https://docs.sarvam.ai/api/getting-started/errors-troubleshooting), and [Model API retention](https://docs.sarvam.ai/api/platform/data-retention).
- Qwen [Qwen3-4B model card](https://huggingface.co/Qwen/Qwen3-4B).
- Embedding model cards: [multilingual-E5-base](https://huggingface.co/intfloat/multilingual-e5-base) and [BGE-M3](https://huggingface.co/BAAI/bge-m3).
- Google Gemini [structured output](https://ai.google.dev/gemini-api/docs/structured-output), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), and [additional terms](https://ai.google.dev/gemini-api/terms).
- Groq [rate limits](https://console.groq.com/docs/rate-limits).
- pgvector [project documentation](https://github.com/pgvector/pgvector) (availability and compatibility for VoiceCare's PostgreSQL host remain unverified).

## Implemented LangChain, LangGraph & Audio Preprocessing Architecture

The backend voice orchestration and audio pipeline have been migrated to a modular LangChain + LangGraph architecture while preserving all FastAPI endpoints, Pydantic contracts, PostgreSQL voice sessions, and deterministic fallbacks:

- **LangGraph Conversation Workflow (`backend/app/ai/graph.py`)**: Compiled once at startup with isolated per-request `VoiceGraphState` (`backend/app/ai/state.py`) and conditional routing (`backend/app/ai/routing.py`):
  `input_validation` -> `emergency_safety` (112) -> `booking_queue` -> `doctor_location` -> `general_safety` (medical advice / unsupported workflows) -> `context_and_intent` (skips RAG for greetings/confirmations) -> `retrieval` -> `llm_decision` -> `validation` (or `fallback` on no-LLM/error).
- **LangChain Structured Output (`backend/app/ai/providers.py`)**: Uses `ChatGroq`, `ChatGoogleGenerativeAI`, and `ChatOllama` with `.with_structured_output(AssistantDecision, include_raw=True)` and bounded retries (`LLM_MAX_RETRIES`), strict JSON validation fallback, and provider fallback chain (`FallbackLLMProvider`).
- **Hospital-Scoped RAG (`backend/app/ai/retrieval/`)**: `HospitalKnowledgeRetriever(BaseRetriever)` wraps `retrieve_approved_chunks` with query normalization, deduplication, configurable minimum relevance threshold (`RAG_MIN_RELEVANCE_SCORE`, `RAG_MAX_CHUNKS`), and prompt-injection line sanitization.
- **Backend Audio Preprocessing (`backend/app/audio/`)**: In-memory PCM16 WAV pipeline run in a worker thread (`preprocess_wav_audio_async`) before STT: DC offset removal -> Butterworth high-pass filter -> `noisereduce` spectral gating -> adaptive energy VAD + padded silence trimming (`SilentAudioError` -> HTTP 422 `EMPTY_AUDIO`) -> safe peak normalization -> WAV re-encoding, with automatic fallback to original bytes if preprocessing fails.


