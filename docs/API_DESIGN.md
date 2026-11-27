# VoiceCare API Design

## Conventions

- Base path: `/api/v1`.
- JSON request/response bodies, UTC ISO-8601 timestamps, UUID resource identifiers.
- OIDC bearer authentication for staff APIs; patient kiosk interactions receive a short-lived, narrowly scoped session token. Never trust a user/tenant/role identifier simply because the client sends it.
- Derive hospital context from the verified session/membership, then enforce it again in domain queries.
- Validate all input with typed request models and return stable error codes.
- Mutating requests use `Idempotency-Key` where retry could duplicate a booking or queue operation.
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

The conversation endpoint may return a discriminated response such as:

- `answer`: verified answer, source identifiers, locale.
- `clarification_required`: concise clarification prompt.
- `confirmation_required`: typed action summary, expiry, and confirmation token.
- `human_help`: safe fallback instructions.
- `unavailable`: explicit dependency/service failure.

The LLM can propose only enumerated intents such as `search_doctors`, `search_slots`, `request_booking_confirmation`, and `find_route`. It cannot provide SQL, arbitrary tool names, URLs, role changes, or a final success result for a transaction. The API executes a confirmed action through the same domain services as the staff UI.

The current directory, location, and route endpoints return only configured fictional prototype data. The route request accepts origin/destination UUIDs and an optional accessible-only flag; it never creates a route from free-form or model-generated locations.

## Realtime and notifications

MVP queue refresh may use short polling or Server-Sent Events, with authenticated tenant-scoped subscriptions. Avoid WebSockets unless a tested requirement demands bidirectional realtime. Later SMS/email/WhatsApp delivery must be queued, consent-checked, idempotent, and privacy-reviewed.

## API versioning and documentation

Generate OpenAPI from FastAPI request/response models. Keep breaking contract changes within a versioned API path or an explicit migration window. Include role matrix and examples for staff endpoints. Do not expose internal stack traces, provider responses, prompts, or secrets in API errors.
