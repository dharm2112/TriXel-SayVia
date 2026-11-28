# VoiceCare System Architecture

## Architecture decision

Start with a **modular monolith**: one web application, one API deployment, one relational database, and a worker process sharing domain code and migrations. Keep clear module boundaries so a component can be extracted later for a measurable operational reason. Do not start with microservices.

## Logical view

```mermaid
flowchart LR
  Patient[Patient kiosk or tablet]
  Staff[Reception and admin web UI]
  Web[Next.js web application]
  API[FastAPI modular API]
  Auth[OIDC identity provider]
  DB[(PostgreSQL)]
  Vector[pgvector and PostgreSQL search]
  Worker[Optional future worker]
  Redis[(Optional future queue)]
  Speech[Speech provider adapter]
  LLM[LLM provider adapter]
  Files[Private object storage]
  HIS[Hospital systems / ABDM integration later]

  Patient --> Web
  Staff --> Web
  Web --> API
  API --> Auth
  API --> DB
  API --> Speech
  Speech --> Sarvam[Sarvam AI target]
  DB --- Vector
  API --> Vector
  Vector --> LLM
  API --> Redis
  Redis --> Worker
  Worker --> DB
  API --> Files
  API -. future adapter .-> HIS
```

The drawing distinguishes the new target from current implementation. The current prototype contains Azure Speech STT/TTS adapters and sends short WAV recordings through the backend; credentials are backend-only and audio is not persisted by VoiceCare. The selected direction is Sarvam AI for STT and TTS through replaceable provider abstractions. Sarvam is not yet integrated or real-audio tested; check current account limits, free credits, endpoints, locale/voice availability, terms, and retention before enabling it. The user must receive provider/audio notice and consent before recording. Never assume free use is unlimited. Redis, a worker, and object storage are future options, not additions to the zero-additional-cost voice MVP.

## Application modules

| Module | Owns | Important boundary |
| --- | --- | --- |
| Identity and tenancy | Hospital membership, roles, authenticated actor context | Never trust a client-supplied tenant or role |
| Hospital directory | Departments, doctors, operating hours, facilities | Only configured/verified facts are returned |
| Patient records | Hospital-scoped registration, identity matching, search, profile and contact updates | Staff-only access; UUIDs are prototype identifiers, not verified national identities |
| Scheduling | Persisted doctor slots and availability | Database transaction is authoritative; seeded prototype slots are marked fictional |
| Appointments | Booking, cancellation, status transitions | Database constraints and domain rules own booking state; no AI-generated booking state |
| Queue | Check-in, walk-ins, operational status, estimates | Clinical prioritization is outside automated rules |
| Knowledge | Approved documents, chunks, source/effective date, retrieval | Tenant and approval filters apply before context reaches a model |
| Conversation orchestration | Locale, turns, deterministic intents, safe action selection | Current prototype allows only public read-only hospital/directory queries; patient actions are disabled |
| Intelligence orchestration (planned) | Language handling, intent/action classification, retrieval selection, structured LLM proposal, safety validation | LLM is replaceable and untrusted; no direct database, authorization, or transaction access |
| Navigation | Floor map nodes, edges, accessibility attributes, route output | No route outside configured map graph |
| Audit and privacy | Audit records, consent and retention metadata | Avoid raw audio/transcript in audit event payloads |
| Integrations | Speech, LLM, email/SMS, future HIS/ABDM adapters | Provider outage must not change authoritative state |
| Background work | Retryable reminders and integration jobs | Jobs are idempotent and do not replace transaction logic |

## Request and action flow

1. Web client captures a user-selected locale and a short recording after notice/consent; text input remains available.
2. The API calls the configured speech provider adapter. The current implementation is Azure Speech; Sarvam AI is the target replacement. The UI displays the recognized transcript and lets the patient correct it before submission.
3. Current: deterministic intent handling answers from configured public records. Planned: classify intent/action and decide whether approved static knowledge retrieval, a dynamic database lookup, both, or neither are required.
4. Planned RAG retrieves only approved, in-date, hospital-scoped static knowledge (for example FAQs and policies). Dynamic records such as current schedules or appointment state are fetched from PostgreSQL through dedicated application services, never asserted from retrieved chunks.
5. A replaceable LLM may generate a structured, Pydantic-validated response and action proposal. Retrieved content and model output are untrusted; backend validation enforces safety, tenant, staff permissions, current data, parameters, business rules, explicit confirmation, duplicate protection, and transaction execution. The LLM never accesses SQL or mutates records.
6. Current prototype actions remain read-only: configured hospital facts, departments, doctors, and demo navigation. Patient registration/search and appointment actions remain unavailable by voice. Never report a transaction as successful until the authoritative API confirms its commit.
7. The UI displays the response and can request TTS from the selected backend provider. Provider/network failure leaves text available and shows an explicit error/retry path.
8. Emergency phrases return human-help guidance immediately; a persistent UI path opens `tel:112` and directs the patient to reception or the nearest staffed desk. No staff alert is sent by the prototype.

No LLM is configured in this first slice. Patient and appointment operations remain staff-only until a patient identity and consent model is designed and reviewed.

## Planned structured assistant decision

The intelligence layer will use a Pydantic contract with fields equivalent to:

| Field | Purpose |
| --- | --- |
| `detected_language` | Validated supported locale; the selected language remains authoritative unless the patient changes it |
| `intent` / `action_class` | Allow-listed request intent and read-only, transaction, human-help, or unsupported classification |
| `requires_rag` / `rag_query` | Whether approved static knowledge retrieval is useful |
| `requires_database_lookup` / `database_lookup` | Whether a typed backend query for dynamic data is required |
| `proposed_action` / `action_parameters` | Allow-listed proposal only; never executable without domain validation |
| `missing_information` / `clarification_required` | Required patient-facing follow-up questions |
| `confirmation_required` | Explicit confirmation gate for any consequential action |
| `response_text` | User-facing response in the selected locale |
| `safety_flags` / `human_escalation_required` | Medical, emergency, uncertainty, unsafe request, or human-help flags |
| `execution_status` | Distinguishes not requested, proposed, rejected, pending, succeeded, and failed; success only follows authoritative backend confirmation |

This contract is a design target, not a current API schema. Retrieved documents and model output cannot establish identity, authorization, consent, or transaction success.

## Planned RAG and conversation memory

Keep approved static knowledge (versioned FAQs, policies, uploaded documents, facilities, visiting rules, insurance/billing explanations, registration instructions, and navigation guidance) distinct from dynamic PostgreSQL data (hospital details, departments, services, doctor profiles and verified schedules, and transaction state). Candidate retrieval approaches are PostgreSQL full-text search first and open-source multilingual embeddings with `pgvector` only after a retrieval-quality evaluation. RAG cannot prove a booking or authorize an action.

Conversation context is planned to be bounded, session-scoped, locale-aware, clearable, and expiring. Follow-up handling may use context only within the active session. Tenant and authenticated-user/session scope must be enforced; a conversation ID or memory content is never proof of patient identity or permission. Current prototype turn text is in-process memory, is not used as reliable identity/context, and does not yet have durable TTL enforcement. Do not persist raw audio; minimize or avoid transcript retention.

## Staff identity and authorization

- Staff authenticate through an OIDC authorization-code flow implemented with Authlib. The identity-provider vendor remains undecided. VoiceCare links an account only by the configured issuer and immutable subject; a hospital administrator must provision the account and membership first.
- The API stores no staff passwords or provider access tokens. It issues a random opaque, eight-hour application session cookie and stores only a hash of the token for revocation. Logout and account deactivation revoke the local session.
- Active hospital membership is checked on every protected staff request. `X-Hospital-ID` selects a requested hospital but grants no access by itself; the API verifies that the authenticated account has an active membership there and that the hospital is active.
- Role permissions are an API-owned allowlist. Frontend visibility is a convenience only and is never the authorization boundary.
- Development login creates one fictional local administrator only when both `APP_ENV=development` and `AUTH_MODE=development` are configured. Settings validation rejects that mode outside development.
- Audit events capture authentication outcomes, staff provisioning, membership/role changes, and authorization denials without tokens, passwords, or clinical payloads.

## Data and isolation

- PostgreSQL is the authoritative store for hospital, schedule, appointment, queue, and approved knowledge metadata.
- Every hospital-owned row carries a `hospital_id`; API queries derive hospital context from authenticated membership. Consider PostgreSQL row-level security as defense in depth and test pooled-connection context handling.
- Patient, appointment, doctor, and slot relationships are validated with hospital-scoped queries and composite foreign keys. Patient and appointment endpoints require backend permission checks; frontend visibility is not an access boundary.
- The current patient/appointment permissions are granted to hospital administrators and receptionists. Doctor memberships are not mapped to individual doctor records, so doctors are not granted hospital-wide patient access. PostgreSQL migration/seed/model check and an integration smoke test have passed locally; broader PostgreSQL authorization and concurrency verification remain pending.
- `pgvector` is an optional extension within the same database, not a separate vector service for MVP. Retrieval always filters by tenant, approval state, language, and active dates before similarity ranking.
- Uploaded files use private object storage with opaque identifiers and short-lived authorized links. Avoid sensitive file uploads in MVP.
- Redis is expendable infrastructure for queueing/cache; never treat it as the sole record of a booking or token.

## Deployment shape

### Zero-additional-cost prototype target

- Frontend: Next.js, TypeScript, Tailwind CSS on Vercel.
- Backend: Python, FastAPI, Pydantic on Render.
- Database: PostgreSQL with SQLAlchemy/Alembic; prefer the existing PostgreSQL setup and avoid adding services.
- Speech: Sarvam AI STT/TTS, contingent on current account credits, quotas, latency, locales, and terms.
- LLM: compare hosted free-tier candidates with local/open-source options before selecting; do not assume ongoing free access or expose sensitive patient data to an unapproved provider.
- Embeddings/vector search: evaluate local/open-source multilingual models and PostgreSQL full-text search/`pgvector` first.

This is the target, not a verified deployment. Check current plan limits, sleep/cold-start behavior, region/data handling, quotas, and availability for Vercel, Render, Sarvam, and any model provider before relying on them. Free allowances can change or run out; do not introduce paid services, new hosting, Docker, or unrelated infrastructure without approval.

### Local development

- Use a locally installed PostgreSQL instance; Docker is not required or modified.
- SQLite is retained for fast unit tests. PostgreSQL integration tests are opt-in and require a disposable database named with a `_test` suffix.
- Configure local staff login only with `APP_ENV=development` and `AUTH_MODE=development`. Production uses OIDC and HTTPS-only cookies.
- Synthetic data seeded through a repeatable script.
- `.env.example` contains placeholders only; local secrets are ignored and never committed.

Containerization remains a separate future infrastructure stage.

### Pilot candidate

- A later, separately approved production/pilot deployment may require HTTPS ingress, managed database/backups, private object storage, and managed secrets.
- Select cloud and India region only after verifying service availability, contractual terms, data processing, support access, backup location, cost, and hospital requirements.
- Use separate dev/staging/production environments, restricted staff accounts, monitored migrations, tested restore, and a rollback plan.

Vercel and Render are the current prototype hosting targets, subject to current free-tier, quota, availability, sleep/cold-start, region, and terms review. No production hosting commitment has been made.

## Interoperability direction

Use internal domain models and adapters, not vendor-specific hospital schemas throughout the application. For an eventual India deployment, assess the current ABDM/National Health Authority specifications, FHIR profiles, consent flows, identifier handling, and certification requirements with the participating hospital and qualified specialists. Standards alignment must be validated against current official materials before implementation; this document does not assert conformance.
