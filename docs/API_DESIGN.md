# VoiceCare API Design

## Conventions

- Base path: `/api/v1`.
- JSON request/response bodies, UTC ISO-8601 timestamps, UUID resource identifiers.
- OIDC authorization-code authentication for staff, followed by a short-lived opaque, HTTP-only application session cookie. Never trust a user/tenant/role identifier simply because the client sends it.
- `X-Hospital-ID` selects a hospital context; the API must verify an active account, active hospital, active membership, and required server-side permission on every protected staff request.
- Cookie-authenticated mutations require the matching `voicecare_csrf` cookie and `X-CSRF-Token` header.
- Validate all input with typed request models and return stable error codes.
- Idempotency keys are required for any future endpoint whose retry contract supports replay. The current staff booking endpoint does not implement replay; a repeated booking attempt for an already-booked slot returns `409 SLOT_UNAVAILABLE`.
- The endpoint table below contains both implemented endpoints and proposed contracts. A route is not available merely because it appears in the design; see implementation status notes below.
- Use `409 Conflict` for unavailable slots/state conflicts, `401` for missing/invalid identity, `403` for insufficient permission, `404` for inaccessible/not found resources, `422` for invalid input, and `503` for unavailable dependencies.
- Do not return patient-sensitive information in kiosk errors, public queue endpoints, or logs.

## MVP endpoints

| Method and path | Purpose | Access |
| --- | --- | --- |
| `GET /health/live` | Process liveness | Public, no dependency detail |
| `GET /health/ready` | Readiness for required dependencies | Internal/monitoring |
| `GET /hospital-info` | Public, explicitly approved facility information for the configured hospital | Public, rate-limited |
| `POST /kiosk/sessions` | Start short-lived kiosk interaction session | Kiosk |
| `POST /kiosk/sessions/{id}/turns` | Submit text/transcript; receive grounded answer or typed action proposal | Kiosk session |
| `GET /departments` | List active departments | Patient/staff |
| `GET /doctors` | Search configured doctors/specialties | Patient/staff |
| `GET /navigation/locations` | List active configured locations for the selected hospital | Patient/staff |
| `POST /navigation/routes` | Find a configured shortest path, optionally restricting to accessible edges | Patient/staff |
| `POST /voice/transcribe?language=gu-IN\|hi-IN\|en-IN` | Transcribe WAV audio (maximum 2 MiB) using the configured Azure Speech resource | Public prototype; requires server-side speech credentials |
| `POST /voice/respond` | Return a deterministic configured-information response, route, or human-help referral | Implemented prototype; public, read-only, configured hospital only |
| `POST /voice/synthesize` | Return an MP3 spoken response from text and a selected locale | Implemented prototype; current adapter uses Azure Speech; server-side credentials |
| `DELETE /voice/session/{session_id}` | Clear bounded in-process conversation turn storage for the supplied session ID | Implemented prototype; session is not an authenticated identity |
| `GET /auth/oidc/login` | Start the configured OIDC authorization-code flow | Public redirect |
| `GET /auth/oidc/callback` | Validate OIDC response, resolve a pre-provisioned issuer/subject, and issue a local session | OIDC callback |
| `POST /auth/dev-login` | Start a fictional local administrator session | Development only; hidden outside local development |
| `GET /auth/me` | Return the authenticated staff identity and active memberships | Staff session |
| `POST /auth/logout` | Revoke the local session | Staff session + CSRF |
| `GET /staff/dashboard` | Return role and server-defined permissions for the selected hospital | Active membership |
| `GET /staff/memberships` | List staff memberships for the selected hospital | Hospital administrator |
| `POST /staff/memberships` | Provision an OIDC identity and assign its first hospital role | Hospital administrator + CSRF |
| `PATCH /staff/memberships/{membership_id}` | Change a hospital-scoped role or activate/deactivate a membership | Hospital administrator + CSRF |
| `PATCH /staff/users/{user_id}/status` | Activate/deactivate a staff account when it has no membership at another hospital | Hospital administrator + CSRF |
| `POST /staff/patients` | Register a patient; server assigns a UUID and checks for a possible duplicate | Hospital administrator or receptionist + CSRF |
| `POST /staff/patients/search` | Search patients by patient ID, name, or mobile in a JSON body; return masked mobile numbers | Hospital administrator or receptionist + CSRF |
| `GET /staff/patients/{patient_id}` | Read a scoped patient profile and appointment history | Hospital administrator or receptionist |
| `PATCH /staff/patients/{patient_id}` | Update permitted patient demographic/contact fields | Hospital administrator or receptionist + CSRF |
| `GET /staff/appointment-options` | Return active hospital departments and doctors | Hospital administrator or receptionist |
| `GET /staff/appointment-slots?date=&department_id=&doctor_id=` | List configured, currently available slots for a local calendar date | Hospital administrator or receptionist |
| `POST /staff/appointments` | Reserve a persisted slot for a registered hospital patient | Hospital administrator or receptionist + CSRF |
| `GET /staff/appointments?patient_id=&doctor_id=&date=` | List scoped appointments with optional filters | Hospital administrator or receptionist |
| `GET /staff/appointments/{appointment_id}` | Read one appointment within the selected hospital | Hospital administrator or receptionist |
| `POST /staff/appointments/{appointment_id}/cancel` | Cancel a scheduled/confirmed appointment and release its slot | Hospital administrator or receptionist + CSRF |
| `PATCH /staff/appointments/{appointment_id}/status` | Confirm, complete, or mark a confirmed appointment no-show | Hospital administrator or receptionist + CSRF |
| `GET /appointment-slots?doctor_id=&from=&to=` | List configured available slots | Patient/staff |
| `POST /appointments` | Reserve a slot after explicit patient confirmation | Patient/staff; idempotent |
| `GET /appointments/{id}` | View appointment through a scoped patient/staff context | Owner or permitted staff |
| `POST /appointments/{id}/cancel` | Cancel a booking and release slot | Owner or permitted staff |
| `GET /staff/appointments` | Search/view bookings for the authorized tenant | Reception or admin |
| `POST /staff/appointments/{id}/check-in` | Check in an eligible appointment | Reception |
| `POST /staff/queue/walk-ins` | Create walk-in entry and token | Reception |
| `GET /patient/queue-status` | Return only the current patient's token/status and safe estimate | Scoped patient session |
| `PATCH /staff/queue-entries/{id}` | Update allowed operational status with reason | Reception; audited |
| `GET /navigation/locations` | List configured floor locations | Patient/staff |
| `POST /navigation/routes` | Route between selected configured locations | Patient/staff |
| `POST /staff/knowledge-documents` | Create a draft approved-source record | Administrator |
| `POST /staff/knowledge-documents/{id}/approve` | Approve/version a source for retrieval | Administrator; audited |
| `POST /emergency/help` | Return the configured human emergency path and optionally notify staff | Public/kiosk, rate-limited |

The public voice API is implemented. Several other paths in this table (including `/kiosk/sessions`, patient-self-service appointment routes, queue, staff knowledge administration, and `/emergency/help`) are proposed designs only and are not implemented endpoints. The implemented emergency action is a frontend `tel:112` link plus staffed-desk guidance; no notification endpoint or staff alert exists.

### Initial role matrix

| Role | Server-defined permissions |
| --- | --- |
| Hospital administrator | `staff:access`, `staff:read`, `staff:manage`, `hospital:settings:manage`, `patients:register`, `patients:read`, `patients:update`, `appointments:read`, `appointments:book`, `appointments:cancel`, `appointments:status:update` |
| Receptionist | `staff:access`, `patients:register`, `patients:read`, `patients:update`, `appointments:read`, `appointments:book`, `appointments:cancel`, `appointments:status:update` |
| Doctor | `staff:access`, `appointments:manage`, `clinical:read`, `clinical:write`, `prescriptions:write` |
| Laboratory staff | `staff:access`, `laboratory:read`, `laboratory:write` |
| Pharmacist | `staff:access`, `prescriptions:read`, `prescriptions:dispense` |
| Emergency staff | `staff:access`, `emergency:manage` |

Patient registration/search/profile/update and the staff appointment endpoints listed above are implemented. Doctors do not yet receive these patient/appointment permissions: staff identities are not mapped to individual doctor records, so granting hospital-wide patient visibility would be unsafe. Clinical, laboratory, pharmacy, emergency-notification, and hospital-settings endpoints are not implemented. Existing directory and navigation endpoints remain public and return only configured fictional information.

The voice endpoints are a separate public prototype surface. `/voice/respond` accepts at most 500 characters and returns configured hospital hours/address/contact data, departments, doctor directory entries, supported greeting responses, configured demo-map routes, or human-help referrals. It does not expose a caller-selected `hospital_id`; queries use the configured hospital. Requests for patient registration/search, appointments, or medical advice are referred to staff and do not call protected endpoints. Its optional `session_id` is a client-supplied UUID used only for bounded in-process turn storage; it is not authenticated, does not prove identity, and does not currently provide reliable contextual follow-up or time-based expiry. `DELETE /voice/session/{id}` clears that stored turn list. The UI emergency path opens `tel:112` and advises reception; it does not dispatch an alert. These public speech endpoints do not yet have application-level rate limiting and must not be exposed as a production service without abuse controls.

### Patient and appointment behavior

- Patient registration normalizes input and checks the composite hospital/name/date-of-birth/mobile identity. The check is not a substitute for real identity verification; a possible match returns `409 POSSIBLE_DUPLICATE_PATIENT` for staff review. Mobile number alone is not unique.
- Patient search is tenant-scoped and returns only a masked mobile number. Full contact details are available only from the protected profile endpoint.
- Search terms are sent in the request body rather than query strings to avoid placing identifying details in URL/access logs.
- Appointment slots come from persisted schedule rows. Seeded rows are clearly marked `is_demo_schedule: true` and are fictional.
- Booking conditionally claims an available slot and inserts the appointment in one transaction. A partial unique index on `slot_id` for scheduled/confirmed appointments is the final defense against two active bookings. A conflict returns `409 SLOT_UNAVAILABLE`.
- Cancellation preserves appointment history and changes the slot back to available in the same transaction. Status transitions are scheduled → confirmed → completed/no-show; cancellation uses its dedicated endpoint.
- Audit events record registration, duplicate attempts, patient searches/profile reads/updates, booking/conflict, cancellation, and status changes using safe metadata. Patient names, phone numbers, addresses, and appointment notes are not copied into audit details.
- PostgreSQL migrations and an integration smoke test have passed against the dedicated local test database. Broader PostgreSQL transaction/race behavior remains unverified. SQLite tests verify API behavior and the partial unique index, but do not certify PostgreSQL concurrency behavior.

Hospital administrators cannot modify their own role, membership, or account. A shared account with memberships at multiple hospitals cannot be globally activated/deactivated by one hospital; an administrator can only alter their hospital membership.

## Booking contract example

Request:

```json
{
  "patient_ref": "synthetic-patient-reference",
  "slot_id": "uuid",
  "confirmation": true
}
```

Headers include `Idempotency-Key: <opaque-client-generated-value>`. The backend still validates that the session is entitled to act for the patient and that the slot remains available. Do not treat `confirmation: true` as proof of identity.

Successful response (after commit):

```json
{
  "appointment_id": "uuid",
  "status": "confirmed",
  "doctor_name": "Seeded Doctor",
  "starts_at": "2026-12-01T09:30:00Z",
  "confirmation_code": "VC-EXAMPLE"
}
```

Conflict response:

```json
{
  "error": {
    "code": "SLOT_UNAVAILABLE",
    "message": "That appointment time is no longer available."
  }
}
```

Only provide `doctor_name` and appointment details to the authorized requester, not to an unauthenticated shared kiosk display.

## Conversation/action contract

The current `POST /voice/respond` endpoint accepts `{ "text": "...", "language": "gu-IN", "session_id": "optional-uuid" }` and returns a validated response:

- `answer`: configured public information, a source code, and selected locale.
- `staff_assistance`: explicit patient/appointment workflow or medical-advice handoff.
- `human_help`: emergency instructions and a visible phone/reception path.
- `unavailable`: configured hospital information is missing.

The initial intent handler is deterministic; it is not an LLM. Its allow-listed actions are read-only and use the configured hospital context. It cannot register patients, search patient records, book/cancel appointments, or report a write as successful. Sarvam AI is the target STT/TTS provider behind replaceable adapters; current implementation still uses Azure Speech, with mocked adapter tests only. Do not document the Sarvam API as live until the provider adapter is implemented and tested.

### Planned Pydantic intelligence contract (not implemented)

The future conversation service should validate a Pydantic decision object with fields equivalent to:

```text
detected_language, intent, action_class,
requires_rag, rag_query,
requires_database_lookup, database_lookup,
proposed_action, action_parameters,
missing_information, clarification_required, confirmation_required,
response_text, safety_flags, human_escalation_required, execution_status
```

Use constrained enums and typed parameter models rather than free-form executable tool names. Model output may propose; only backend domain services can check hospital scope, staff RBAC, identity, current state, business rules, explicit confirmation, duplicate protection, and execute. `execution_status=succeeded` is permitted only after the authoritative backend confirms commit. Retrieved text is untrusted and cannot authorize actions or prove that a transaction occurred. The current API response remains the smaller `{kind, text, language, source}` contract.

`POST /voice/transcribe?language=<locale>` accepts `audio/wav` or `audio/x-wav`, streams at most 2 MiB into memory, and returns `{ "text": "...", "language": "gu-IN" }`. The frontend produces mono 16 kHz PCM WAV and caps a recording at 15 seconds. The current API sends audio to the Azure Speech fast-transcription REST endpoint using the selected locale; it returns stable sanitized errors and does not persist audio. Sarvam is the target provider and is not yet integrated. Use backend-only credentials, inspect current limits/credits/terms, and retain text entry as a fallback.

`POST /voice/synthesize` accepts `{ "text": "...", "language": "gu-IN" }` and returns `audio/mpeg`. Locale-to-voice names are selected on the server. Current Azure provider keys/endpoints are backend-only environment settings. Both speech endpoints return `503` when the current Azure Speech adapter is unconfigured or unavailable. After migration, preserve sanitized provider errors, timeouts, locale validation, and no-audio-persistence behavior. Verify current Sarvam endpoint/voice availability and quota before manual testing.

Planned RAG sources include approved/versioned static documents (FAQs, policies, facilities, visiting rules, insurance/billing explanations, registration instructions, and navigation guidance). Dynamic facts—including current hospital, department, doctor/schedule, and appointment state—must come from scoped application/database lookups. A retrieved document is not a transaction receipt or authorization source. Conversation memory is planned to be bounded, session-scoped, clearable, expiring, and isolated; it must never be treated as proof of patient identity or permission.

The current directory, location, and route endpoints return only configured fictional prototype data. The route request accepts origin/destination UUIDs and an optional accessible-only flag; it never creates a route from free-form or model-generated locations.

## Realtime and notifications

MVP queue refresh may use short polling or Server-Sent Events, with authenticated tenant-scoped subscriptions. Avoid WebSockets unless a tested requirement demands bidirectional realtime. Later SMS/email/WhatsApp delivery must be queued, consent-checked, idempotent, and privacy-reviewed.

## API versioning and documentation

Generate OpenAPI from FastAPI request/response models. Keep breaking contract changes within a versioned API path or an explicit migration window. Include role matrix and examples for staff endpoints. Do not expose internal stack traces, provider responses, prompts, or secrets in API errors.
