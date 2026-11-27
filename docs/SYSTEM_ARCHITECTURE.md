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
  Worker[Background worker]
  Redis[(Redis queue/cache)]
  Speech[Speech provider adapter]
  LLM[LLM provider adapter]
  Files[Private object storage]
  HIS[Hospital systems / ABDM integration later]

  Patient --> Web
  Staff --> Web
  Web --> API
  Web -. voice audio .-> Speech
  API --> Auth
  API --> DB
  DB --- Vector
  API --> LLM
  LLM --> Vector
  API --> Redis
  Redis --> Worker
  Worker --> DB
  API --> Files
  API -. future adapter .-> HIS
```

The drawing is logical rather than a deployment commitment. Choose whether voice traffic passes through the browser or a backend relay only after security, provider credentials, recording/retention, and region constraints are reviewed. Keep secrets out of browser bundles.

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
| Conversation orchestration | Locale, turns, intents, confirmation state, safe action selection | LLM returns typed suggestions; domain services authorize/execute |
| Navigation | Floor map nodes, edges, accessibility attributes, route output | No route outside configured map graph |
| Audit and privacy | Audit records, consent and retention metadata | Avoid raw audio/transcript in audit event payloads |
| Integrations | Speech, LLM, email/SMS, future HIS/ABDM adapters | Provider outage must not change authoritative state |
| Background work | Retryable reminders and integration jobs | Jobs are idempotent and do not replace transaction logic |

## Request and action flow

1. Web client sends user input with a locale and interaction/session identifier.
2. Speech adapter may transcribe speech; UI displays the transcript for correction/confirmation.
3. Orchestrator classifies the request and retrieves only approved tenant-scoped knowledge or verified API data.
4. For an action, the model may return a schema-validated intent such as `search_slots` or `request_booking_confirmation`; it cannot execute SQL or call arbitrary URLs.
5. A domain service re-checks actor, tenant, authorization, input, current availability, and idempotency.
6. Writes occur in a database transaction with constraints. Confirmation is returned only after commit.
7. UI gives a clear result and, where appropriate, speech synthesis reads it aloud without broadcasting protected data.

The LLM is optional. Deterministic API flows for booking, queue updates, and emergency help remain usable if it is unavailable.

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
- The current patient/appointment permissions are granted to hospital administrators and receptionists. Doctor memberships are not mapped to individual doctor records, so doctors are not granted hospital-wide patient access. PostgreSQL integration and concurrency verification remain pending in this environment.
- `pgvector` is an optional extension within the same database, not a separate vector service for MVP. Retrieval always filters by tenant, approval state, language, and active dates before similarity ranking.
- Uploaded files use private object storage with opaque identifiers and short-lived authorized links. Avoid sensitive file uploads in MVP.
- Redis is expendable infrastructure for queueing/cache; never treat it as the sole record of a booking or token.

## Deployment shape

### Local development

- For the current identity stage, use a locally installed PostgreSQL instance; Docker is not required or modified.
- SQLite is retained for fast unit tests. PostgreSQL integration tests are opt-in and require a disposable database named with a `_test` suffix.
- Configure local staff login only with `APP_ENV=development` and `AUTH_MODE=development`. Production uses OIDC and HTTPS-only cookies.
- Synthetic data seeded through a repeatable script.
- `.env.example` contains placeholders only; local secrets are ignored and never committed.

Containerization remains a separate future infrastructure stage.

### Pilot candidate

- HTTPS behind a managed ingress/reverse proxy.
- Separate web/API/worker containers, managed PostgreSQL with backups, private object storage, and managed secret storage.
- Select cloud and India region only after verifying service availability, contractual terms, data processing, support access, backup location, and hospital requirements.
- Use separate dev/staging/production environments, restricted staff accounts, monitored migrations, tested restore, and a rollback plan.

No hosting platform is selected as a production commitment in this proposal.

## Interoperability direction

Use internal domain models and adapters, not vendor-specific hospital schemas throughout the application. For an eventual India deployment, assess the current ABDM/National Health Authority specifications, FHIR profiles, consent flows, identifier handling, and certification requirements with the participating hospital and qualified specialists. Standards alignment must be validated against current official materials before implementation; this document does not assert conformance.
