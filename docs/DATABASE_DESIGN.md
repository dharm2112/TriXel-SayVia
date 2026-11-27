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
| `staff_users` | `user_id`, `oidc_issuer`, `oidc_subject`, `email`, `display_name`, `is_active`, timestamps | Unique `(oidc_issuer, oidc_subject)`; no password or provider token storage |
| `hospital_memberships` | `membership_id`, `hospital_id`, `user_id`, `role`, `is_active`, timestamps | Unique `(hospital_id, user_id)`; role is checked against the supported role set; a user may join multiple hospitals |
| `staff_sessions` | `session_id`, `user_id`, `token_hash`, `created_at`, `expires_at`, `revoked_at` | Only a hash of the random opaque cookie token is stored; sessions are revocable and expire |
| `departments` | `department_id`, `hospital_id`, `name`, `description`, `is_active`, `created_at` | Unique `(hospital_id, name)`; read-only fictional directory in current slice |
| `doctors` | `doctor_id`, `hospital_id`, `department_id`, `display_name`, `specialty`, `profile_summary`, `is_active`, `created_at` | Composite FK keeps the doctor and department in one hospital; directory does not imply schedule or availability |
| `appointment_slots` | `slot_id`, `hospital_id`, `doctor_id`, `starts_at`, `ends_at`, `status`, `is_demo_schedule`, `created_at` | Composite doctor FK and uniqueness on `(hospital_id, doctor_id, starts_at)`; valid time range check; slot is the reservation boundary |
| `patients` | `patient_id`, `hospital_id`, `full_name`, normalized `full_name_key`, `date_of_birth`, `gender`, `mobile_number`, optional `email`, `address`, emergency contact, `status`, `created_at` | Composite hospital-scoped identity uniqueness on `(hospital_id, full_name_key, date_of_birth, mobile_number)`; phone alone is not unique. Prototype values must be fictional. |
| `appointments` | `appointment_id`, `hospital_id`, `patient_id`, `doctor_id`, `slot_id`, `starts_at`, `ends_at`, `status`, `created_by_user_id`, timestamps | Composite FKs require patient, doctor, and slot to belong to the same hospital; partial unique index on `slot_id` where status is scheduled/confirmed; cancelled history is retained |
| `idempotency_records` | `hospital_id`, `actor_id`, `key`, `request_hash`, `response_ref`, expiry | Unique `(hospital_id, actor_id, key)`; reject key reuse with a different request |
| `queue_sessions` | `id`, `hospital_id`, `department_id`, `service_date`, `status` | Operational queue instance for a department/day |
| `queue_entries` | `id`, `hospital_id`, `queue_session_id`, optional `appointment_id`, `token`, `source`, `status`, `checked_in_at`, `called_at` | Unique `(hospital_id, queue_session_id, token)`; a check prevents an appointment being checked in twice into the active queue |
| `knowledge_documents` | `id`, `hospital_id`, `title`, `locale`, `source_label`, `status`, `effective_from`, `effective_to`, `approved_by`, timestamps | Only approved/in-date documents are retrievable |
| `knowledge_chunks` | `id`, `hospital_id`, `document_id`, `chunk_index`, `text`, `embedding`, metadata | Foreign key to document; vector index only after retrieval needs are measured |
| `locations` | `location_id`, `hospital_id`, `floor_name`, `name`, `kind`, `x`, `y`, `is_active`, `created_at` | One manually configured floor in current slice |
| `navigation_edges` | `navigation_edge_id`, `hospital_id`, `from_location_id`, `to_location_id`, `distance_meters`, `is_accessible`, `is_bidirectional`, `created_at` | Composite FKs keep both endpoints in one hospital; positive distance check |
| `audit_events` | `event_id`, optional `hospital_id` and `actor_user_id`, `action`, `outcome`, target identifiers, `reason_code`, safe JSON `details`, `occurred_at` | Application exposes inserts only; details are limited to safe role/status changes; never store secrets, tokens, clinical content, or unnecessary transcripts |

## Relationship sketch

```mermaid
erDiagram
  HOSPITALS ||--o{ HOSPITAL_MEMBERSHIPS : has
  STAFF_USERS ||--o{ HOSPITAL_MEMBERSHIPS : joins
  STAFF_USERS ||--o{ STAFF_SESSIONS : authenticates
  STAFF_USERS ||--o{ AUDIT_EVENTS : acts
  HOSPITALS ||--o{ AUDIT_EVENTS : scopes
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

1. Begin transaction and validate patient status, hospital scope, selected doctor/department, future slot, and permission.
2. Lock the slot where supported and conditionally transition it from `available` to `booked`.
3. Insert the appointment in the same transaction.
4. Commit before returning the booking response.
5. A partial unique index on `appointments.slot_id` for `scheduled`/`confirmed` appointments is the final defense against multiple active bookings. On conflict, return a conflict response.
6. Cancellation changes the appointment to `cancelled` and releases the slot in one transaction. Other terminal statuses retain the slot as historical booking state.

The current booking API does not implement idempotency-key replay; repeating a request after a successful reservation returns `409 SLOT_UNAVAILABLE`. Add an idempotency table and replay contract only as a separately tested change.

Cancellation reopens a slot only after an authorized cancellation transaction; retain the appointment record and audit event.

### Queue

Allocate tokens transactionally per `queue_session`. Keep appointment check-in separate from clinical priority. Any future priority fields require an explicit clinical governance design and authorised staff controls.

## MVP schema versus future data

Current migrations implement hospitals, the public read-only fictional directory, a one-floor demonstration map, OIDC-linked staff accounts and memberships, revocable staff sessions, audit events, synthetic patient records, appointment slots, and appointments. The seed creates persisted weekday slots for the fictional demo doctors and marks them `is_demo_schedule=true`. Idempotency, queue, and approved FAQ tables remain future work.

An account can have hospital-specific active/inactive memberships and roles. A global account status is applied only when the target has no membership at another hospital; otherwise administrators must change only the membership they own. Provider-side account status remains an identity-provider responsibility.

Audit rows are append-only through the application API, but the prototype database role is not separated from schema ownership. Production must use restricted database roles and an independently protected audit-retention/export strategy before treating audit history as tamper-resistant.

## Native PostgreSQL development and verification

Use the official interactive PostgreSQL Windows installer and native server/command-line tools; Docker is not part of this development stage. Configure the application through `DATABASE_URL` in the local, Git-ignored `.env` file. The repository README documents installation, role/database creation, migration, seed, and test commands.

Keep the development database (`voicecare`) separate from the disposable integration-test database (`voicecare_test`). The PostgreSQL test fixture downgrades the test schema to base before upgrading it, so it must never be pointed at development, production, or any database containing data to retain. The fixture accepts only a loopback connection to the exact `voicecare_test` database, supplied with `POSTGRES_TEST_DATABASE_URL`; it uses PostgreSQL.

Verification status for the current environment: PostgreSQL server, Windows service, command-line utilities, and a listener on port 5432 were not detected. PostgreSQL migrations, PostgreSQL model-diff checking, seed execution, and integration tests are therefore **pending**. A temporary SQLite database passed the Alembic upgrade to the latest revision, `alembic check` (no model changes detected), fictional seed verification, and the backend suite including patient/appointment API and partial-index tests. PostgreSQL integration coverage currently exercises migrations, seed, hospital/directory reads, development staff login/dashboard, and login audit creation; patient/appointment permission, hospital-isolation, transaction, and constraint tests have not yet been executed against PostgreSQL. SQLite does not provide production-equivalent row locking; PostgreSQL race behavior remains unverified.

Do not add full medical history, diagnoses, prescriptions, laboratory results, medicine inventory, payment instruments, ambulance GPS history, or identity documents until the relevant workflows, roles, legal basis, consent, retention, and access controls have been reviewed.

## Indexing and integrity

- Add indexes beginning with `hospital_id` for hospital-owned lookups.
- Index available schedule slots by `(hospital_id, starts_at, status)`; enforce unique `(hospital_id, doctor_id, starts_at)`.
- Index patient lookup by `(hospital_id, full_name_key)` and `(hospital_id, mobile_number)`.
- Index appointments by `(hospital_id, patient_id, created_at)` and `(hospital_id, starts_at, status)`.
- Index queue entries by `(hospital_id, queue_session_id, status, checked_in_at)`.
- Index active knowledge documents by `(hospital_id, locale, status, effective_from, effective_to)`.
- Use a PostgreSQL vector index only after choosing embedding dimensions/model and validating multilingual retrieval quality.
- Add check constraints for valid time ranges, status transitions through domain services, and positive route distances.
