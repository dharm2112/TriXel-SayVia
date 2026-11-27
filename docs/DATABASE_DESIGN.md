# VoiceCare Database Design

## Design principles

- PostgreSQL is authoritative for transactions and current operational state.
- Every hospital-owned record includes a `hospital_id` foreign key; unique constraints and reads must be hospital-scoped. Hospital membership remains the authorization boundary.
- Use UUID primary keys, UTC timestamps, explicit status values, and migrations for all schema changes.
- Store only data needed for an approved workflow. The MVP uses fictional data and excludes clinical records, payment credentials, and raw voice recordings.
- Prefer foreign keys, checks, unique constraints, and transactions over application-only assumptions.

## Core tables

| Table | Important fields | Relationships and constraints |
| --- | --- | --- |
| `hospitals` | `hospital_id` (UUID primary key), `name`, `address`, `phone`, `opening_hours`, `timezone`, `is_active`, timestamps | One row per hospital; public information is explicitly selected for the public API |
| `users` | `id`, `oidc_subject`, `display_name`, `status`, timestamps | `oidc_subject` unique; no password storage when using OIDC |
| `memberships` | `id`, `hospital_id`, `user_id`, `status` | Unique `(hospital_id, user_id)` |
| `roles` | `id`, optional `hospital_id` for hospital-specific roles, `name` | Controlled role catalog |
| `membership_roles` | `membership_id`, `role_id` | Unique pair; permissions are server-defined, not supplied by the UI |
| `departments` | `department_id`, `hospital_id`, `name`, `description`, `is_active`, `created_at` | Unique `(hospital_id, name)`; read-only fictional directory in current slice |
| `doctors` | `doctor_id`, `hospital_id`, `department_id`, `display_name`, `specialty`, `profile_summary`, `is_active`, `created_at` | Composite FK keeps the doctor and department in one hospital; directory does not imply schedule or availability |
| `doctor_schedules` | `id`, `hospital_id`, `doctor_id`, `starts_at`, `ends_at`, `status` | `starts_at < ends_at`; schedule changes audited |
| `appointment_slots` | `id`, `hospital_id`, `doctor_id`, `starts_at`, `ends_at`, `status`, `version` | Unique `(hospital_id, doctor_id, starts_at)`; slot is the reservation boundary |
| `patients` | `id`, `hospital_id`, `display_name`, optional verified lookup fields, timestamps | Prototype uses synthetic values; minimize and protect identifiers |
| `appointments` | `id`, `hospital_id`, `patient_id`, `slot_id`, `status`, `confirmation_code`, `created_by`, timestamps | Unique `slot_id` for one reservation; cancellation state is retained rather than deleting history |
| `idempotency_records` | `hospital_id`, `actor_id`, `key`, `request_hash`, `response_ref`, expiry | Unique `(hospital_id, actor_id, key)`; reject key reuse with a different request |
| `queue_sessions` | `id`, `hospital_id`, `department_id`, `service_date`, `status` | Operational queue instance for a department/day |
| `queue_entries` | `id`, `hospital_id`, `queue_session_id`, optional `appointment_id`, `token`, `source`, `status`, `checked_in_at`, `called_at` | Unique `(hospital_id, queue_session_id, token)`; a check prevents an appointment being checked in twice into the active queue |
| `knowledge_documents` | `id`, `hospital_id`, `title`, `locale`, `source_label`, `status`, `effective_from`, `effective_to`, `approved_by`, timestamps | Only approved/in-date documents are retrievable |
| `knowledge_chunks` | `id`, `hospital_id`, `document_id`, `chunk_index`, `text`, `embedding`, metadata | Foreign key to document; vector index only after retrieval needs are measured |
| `locations` | `location_id`, `hospital_id`, `floor_name`, `name`, `kind`, `x`, `y`, `is_active`, `created_at` | One manually configured floor in current slice |
| `navigation_edges` | `navigation_edge_id`, `hospital_id`, `from_location_id`, `to_location_id`, `distance_meters`, `is_accessible`, `is_bidirectional`, `created_at` | Composite FKs keep both endpoints in one hospital; positive distance check |
| `audit_events` | `id`, `hospital_id`, `actor_id`, `action`, `target_type`, `target_id`, `occurred_at`, safe metadata | Append-only to application roles; never store secrets, full clinical content, or unnecessary transcripts |

## Relationship sketch

```mermaid
erDiagram
  HOSPITALS ||--o{ MEMBERSHIPS : has
  USERS ||--o{ MEMBERSHIPS : joins
  MEMBERSHIPS ||--o{ MEMBERSHIP_ROLES : receives
  HOSPITALS ||--o{ DOCTORS : lists
  HOSPITALS ||--o{ DEPARTMENTS : has
  DOCTORS ||--o{ APPOINTMENT_SLOTS : offers
  PATIENTS ||--o{ APPOINTMENTS : books
  APPOINTMENT_SLOTS ||--o| APPOINTMENTS : reserved_by
  APPOINTMENTS ||--o| QUEUE_ENTRIES : checks_in
  QUEUE_SESSIONS ||--o{ QUEUE_ENTRIES : contains
  HOSPITALS ||--o{ KNOWLEDGE_DOCUMENTS : approves
  KNOWLEDGE_DOCUMENTS ||--o{ KNOWLEDGE_CHUNKS : contains
  LOCATIONS ||--o{ NAVIGATION_EDGES : connects
```

## Transaction rules

### Booking

1. Begin transaction and validate patient, tenant, slot window, and requested status.
2. Reserve the slot with a conditional update from `available` to `booked`, or lock the slot row and verify current status.
3. Insert the appointment and idempotency result in the same transaction.
4. Commit before returning a booking confirmation.
5. A unique constraint on `appointments.slot_id` is the final defense against double booking. On conflict, return a conflict response and current alternatives.
6. Use an idempotency key for retried client requests; a repeated key with identical request returns the prior result, while different content is rejected.

Cancellation reopens a slot only after an authorized cancellation transaction; retain the appointment record and audit event.

### Queue

Allocate tokens transactionally per `queue_session`. Keep appointment check-in separate from clinical priority. Any future priority fields require an explicit clinical governance design and authorised staff controls.

## MVP schema versus future data

Current migrations implement hospitals, the public read-only fictional directory, and a one-floor demonstration map. Later migrations should add OIDC-linked staff memberships/roles, schedules/slots, synthetic patients, appointments, idempotency, queue, approved FAQ documents/chunks, and audit events.

Do not add full medical history, diagnoses, prescriptions, laboratory results, medicine inventory, payment instruments, ambulance GPS history, or identity documents until the relevant workflows, roles, legal basis, consent, retention, and access controls have been reviewed.

## Indexing and integrity

- Add indexes beginning with `hospital_id` for hospital-owned lookups.
- Index active schedule slots by `(hospital_id, doctor_id, starts_at, status)`.
- Index queue entries by `(hospital_id, queue_session_id, status, checked_in_at)`.
- Index active knowledge documents by `(hospital_id, locale, status, effective_from, effective_to)`.
- Use a PostgreSQL vector index only after choosing embedding dimensions/model and validating multilingual retrieval quality.
- Add check constraints for valid time ranges, status transitions through domain services, and positive route distances.
