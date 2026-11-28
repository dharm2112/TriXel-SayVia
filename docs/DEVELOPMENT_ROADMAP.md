# VoiceCare Development Roadmap

## Estimation assumptions

Complexity and effort are planning ranges for a small team of 2-3 experienced engineers, with product/design input, synthetic data, and no hospital procurement or live integration delays. Person-weeks exclude external approval, vendor onboarding, legal review, and hospital-specific configuration. Re-estimate after discovery and each stage.

## Stages

| Stage | Scope and dependencies | Complexity / effort | Completion criteria |
| --- | --- | --- | --- |
| 0. Product and safety baseline | Confirm MVP, roles, workflow assumptions, approved fictional content, risks, and acceptance tests. This document set is the starting artifact. | Medium / 1-2 person-weeks | Product owner signs off MVP boundaries, role matrix, emergency fallback, and out-of-scope clinical/payment data. |
| 1. Repository foundation | Next.js/TypeScript UI, FastAPI modular API, PostgreSQL, migrations, configuration/secrets pattern, CI checks, logging, seed data, test harness. Containerization is a separate infrastructure stage. Depends on Stage 0 approval. | Medium / 2-3 person-weeks | New developer can start stack from README; health checks pass; migrations and synthetic seed are repeatable; lint/type checks and API/UI tests run in CI. **Implemented and locally validated:** app skeleton, hospital model/migration, fictional seed, API health/info endpoints, frontend hospital-info display, automated tests, CI workflow, local instructions, and SQLite migration/model/seed check. **Pending:** native PostgreSQL installation and PostgreSQL migration/API integration verification. |
| 2. Identity, tenancy, and staff shell | Provider-neutral OIDC integration, memberships/roles, hospital context, staff shell, audit service, authorization tests. Depends on Stage 1; provider selection remains open. | High / 3-5 person-weeks | Unauthenticated/unauthorized/cross-hospital requests fail; staff actions record safe audit events; demo accounts use synthetic data only. **Foundation implemented and SQLite-tested:** Authlib OIDC code flow, pre-provisioned issuer/subject identities, local-only dev login, sessions/CSRF, hospital membership/role APIs, audit events, staff portal, and backend security tests. **Still pending:** actual OIDC provider handshake/configuration and PostgreSQL migration/API integration verification. |
| 3. Verified directory, FAQs, and navigation | Seeded doctors/departments, administrator-managed FAQ approval, simple retrieval, one manually mapped floor and route graph, patient kiosk shell. Staff-managed knowledge administration depends on Stage 2. | Medium / 3-5 person-weeks | Answers only approved facts; stale/unavailable answers fail safely; routes use configured edges; unsupported route returns no fabricated directions. **Public read-only slice implemented ahead of Stage 2:** fictional departments/doctors and deterministic shortest/accessibility-aware routes; FAQ administration/RAG remains pending. |
| 4. Appointment and hybrid queue MVP | Schedule slots, staff-assisted patient registration/search/profile, atomic booking/cancellation/status changes, reception check-in, walk-in token, queue display, staff adjustments. Depends on Stage 2 and role/workflow sign-off. | High / 4-6 person-weeks | Concurrency tests prove one active booking per slot; retried requests do not duplicate; appointment and walk-in flows share one queue/session; no automatic clinical priority. **Implemented and SQLite-tested:** hospital-scoped fictional patient registration/search/profile/update, seeded fictional appointment slots, booking, cancellation, status transitions, staff UI, API permissions, audit events, migration, and regression tests. **Pending:** PostgreSQL migration/integration and concurrency verification, idempotent retry replay, and queue/check-in/walk-in workflows. |
| 5. Voice and multilingual usability | Azure Speech adapter, Gujarati/Hindi/English voice evaluation, mic states, transcript correction, accessibility, and noisy-room tests. Initial public read-only voice/text slice is implemented; patient transactions remain disabled pending patient identity design. | High / 3-6 person-weeks | Test set has agreed transcription/task-completion thresholds per language; failures fall back to text/help; no booking is committed from unconfirmed recognition. **Initial prototype implemented:** manual locale selection, browser recording/WAV conversion, Azure Speech REST adapters, deterministic directory/hospital intents, TTS controls, emergency instructions, and mocked tests. **Pending:** Azure credentials/resource setup, real recording and playback tests, language quality benchmark, rate limiting, monitored emergency escalation, and patient identity review. |
| 6. Pilot hardening | Security review, load/concurrency tests, backups/restore, monitoring, data-retention controls, staff training, emergency drill, deployment runbook, privacy/legal review. Depends on a stable Stage 5 build and actual hospital partner. | High / 4-8 person-weeks plus review lead time | Hospital approves operating procedures; recovery and access-control tests pass; no real data is used until legal, security, vendor, and operational gates pass. |
| 7. Clinical records and department workflows | Introduce one workflow at a time: verified identity/consent, doctor consultation, lab, pharmacy, billing and notifications. Requires clinical governance, data model, permissions, hospital integration, and legal/security approval. | Very high / 8-20+ person-weeks per selected workflow | Each workflow has a named operational owner, end-to-end reconciliation, audit and role tests, staff training, and rollback plan. |
| 8. Interoperability and multi-hospital scale | Validate current ABDM/FHIR requirements with official specifications and participating hospital; adapters, consent flows, tenant operations, integration certification and support. | Very high / discovery required | Demonstrated conformance against the selected current profiles, partner acceptance, tenant isolation testing, operations and support model. |
| 9. Commercial deployment | Reliability targets, service agreements, support/on-call, disaster recovery, procurement, accessibility, analytics/privacy controls, release management, customer onboarding. | Very high / ongoing | Contractual, operational, security, support, and product acceptance gates completed for each deployment; no blanket compliance claim. |

## MVP boundary

Stages 1-5 form the proposed product MVP. Stage 0 is the approval gate. Use only synthetic patient, schedule, FAQ, and queue data. The MVP can demonstrate real transaction behavior against its own database but is not ready for clinical use or real patient data.

## Prototype simulation versus real integration

| Capability | Prototype | Must be real before production/pilot |
| --- | --- | --- |
| Doctors, departments, schedules | Seeded fictional records | Hospital-authorized directory and schedule source; ownership and refresh process |
| FAQ/RAG | Curated fictional policy/facility files | Approved versioned hospital sources, update/expiry governance, multilingual quality evaluation |
| Appointment slot booking | Real transaction in prototype PostgreSQL | Production-grade schedule synchronization and reconciliation with hospital process |
| Queue | Real application queue using sample events | Staff procedure, operational display, downtime process; clinical priority remains human-controlled |
| Indoor map | Manually drawn fictional floor graph | Verified hospital floor plan, accessibility routes, signage/landmark review |
| Voice | Cloud/vendor sandbox or mocked adapter during early work | Tested and contracted speech service, region/retention review, per-language user acceptance |
| Emergency alert | Simulated staff alert plus visible contact instructions | Staff-owned, monitored alert path and rehearsed response; no AI triage |
| Payments, SMS/WhatsApp, ambulance | Simulated only, outside MVP | Contracted providers, consent/security controls, reconciliation and failure operations |
| HIS/EMR/ABDM | Adapter stubs and contract tests only | Partner-specific specifications, consent, security testing, current official standards validation |

## Current execution order

1. Install/configure native PostgreSQL for local development and run the opt-in PostgreSQL integration tests against a dedicated `_test` database. Docker is not part of this stage.
2. Select/configure an OIDC provider and complete its authorization-code flow test; keep the API provider-neutral.
3. Add hospital-approved FAQ ingestion/retrieval behind staff authorization; continue using fictional documents.
4. Extend the implemented appointment slice with queue/check-in/walk-in workflows only after a separate workflow and role review.
5. Configure Azure Speech locally and run the documented non-sensitive manual voice test/quality benchmark. Keep the assistant read-only; design and review patient identity/consent before enabling patient or appointment actions by voice.

The read-only public directory/navigation slice may be developed before Stage 2 because it contains only fictional data and no staff-managed writes. It does not change the Stage 2 prerequisite for protected operations.

Queue, clinical, and payment work still require their own workflow/role approval. The initial voice slice has been approved and implemented within public read-only boundaries. PostgreSQL verification remains pending until the dedicated local test database is available.
