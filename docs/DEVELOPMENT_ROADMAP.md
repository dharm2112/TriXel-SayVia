# VoiceCare Development Roadmap

## Estimation assumptions

Complexity and effort are planning ranges for a small team of 2-3 experienced engineers, with product/design input, synthetic data, and no hospital procurement or live integration delays. Person-weeks exclude external approval, vendor onboarding, legal review, and hospital-specific configuration. Re-estimate after discovery and each stage.

## Stages

| Stage | Scope and dependencies | Complexity / effort | Completion criteria |
| --- | --- | --- | --- |
| 0. Product and safety baseline | Confirm MVP, roles, workflow assumptions, approved fictional content, risks, and acceptance tests. This document set is the starting artifact. | Medium / 1-2 person-weeks | Product owner signs off MVP boundaries, role matrix, emergency fallback, and out-of-scope clinical/payment data. |
| 1. Repository foundation | Next.js/TypeScript UI, FastAPI modular API, PostgreSQL, migrations, configuration/secrets pattern, CI checks, logging, seed data, test harness. Containerization is a separate infrastructure stage. Depends on Stage 0 approval. | Medium / 2-3 person-weeks | New developer can start stack from README; health checks pass; migrations and synthetic seed are repeatable; lint/type checks and API/UI tests run in CI. **Implemented and locally validated:** app skeleton, hospital model/migration, fictional seed, API health/info endpoints, frontend hospital-info display, CI workflow, and automated tests. PostgreSQL 17 migration, seed, model check, and opt-in integration smoke test have passed locally. |
| 2. Identity, tenancy, and staff shell | Provider-neutral OIDC integration, memberships/roles, hospital context, staff shell, audit service, authorization tests. Depends on Stage 1; provider selection remains open. | High / 3-5 person-weeks | Unauthenticated/unauthorized/cross-hospital requests fail; staff actions record safe audit events; demo accounts use synthetic data only. **Foundation implemented and SQLite-tested:** Authlib OIDC code flow, pre-provisioned issuer/subject identities, local-only dev login, sessions/CSRF, hospital membership/role APIs, audit events, staff portal, and backend security tests. **Still pending:** actual OIDC provider handshake/configuration and PostgreSQL migration/API integration verification. |
| 3. Verified directory, FAQs, and navigation | Seeded doctors/departments, administrator-managed FAQ approval, simple retrieval, one manually mapped floor and route graph, patient kiosk shell. Staff-managed knowledge administration depends on Stage 2. | Medium / 3-5 person-weeks | Answers only approved facts; stale/unavailable answers fail safely; routes use configured edges; unsupported route returns no fabricated directions. **Implemented and unit-tested:** public directory/routes, plus backend `knowledge_documents`/`knowledge_chunks` lifecycle, approval/revocation APIs, and PostgreSQL FTS retrieval (`rag_eval` suite). **Pending:** `pgvector` benchmark (Phase 4) and staff knowledge UI wiring. |
| 4. Appointment and hybrid queue MVP | Schedule slots, staff-assisted patient registration/search/profile, atomic booking/cancellation/status changes, reception check-in, walk-in token, queue display, staff adjustments. Depends on Stage 2 and role/workflow sign-off. | High / 4-6 person-weeks | Concurrency tests prove one active booking per slot; retried requests do not duplicate; appointment and walk-in flows share one queue/session; no automatic clinical priority. **Implemented and SQLite-tested:** hospital-scoped fictional patient registration/search/profile/update, seeded fictional appointment slots, booking, cancellation, status transitions, staff UI, API permissions, audit events, migration, and regression tests. PostgreSQL migration/seed and integration smoke test have passed; **pending:** broader PostgreSQL permission/isolation/concurrency verification, idempotent retry replay, and queue/check-in/walk-in workflows. |
| 5. Voice-first assistant MVP | Sarvam AI STT/TTS behind replaceable backend adapters; Gujarati/Hindi/Indian-English real-device evaluation; transcript correction; text fallback; deterministic verified-information assistant; structured LLM/RAG design. | High / 3-6 person-weeks | Real microphone and speaker tests pass per supported locale against agreed recognition/task-completion thresholds; errors and exhausted quotas are explicit; text fallback works; no unsupported/sensitive action is executed. **Implemented and unit/mock-tested:** browser recording/WAV conversion, `/api/v1/voice/sessions` durable session tokens, `/api/v1/voice/turns` structured `AssistantTurnResult` orchestration (deterministic safety pre-gate + FTS RAG + optional `LocalOllamaLLMAdapter`), `AzureSpeechAdapter` and `SarvamSpeechAdapter` (`SPEECH_PROVIDER`), playback controls, and mocked provider tests. **Pending:** Sarvam account/quota/zero-day retention verification, real-device microphone/speaker benchmark across `gu-IN`/`hi-IN`/`en-IN`, and PostgreSQL integration re-verification. Patient transactions remain disabled. |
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

The current approved priority is the voice-first MVP. OIDC provider selection, advanced FAQ/RAG, queue management, pharmacy, laboratory, billing, and other unrelated modules are not part of this milestone. See [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) for the phased next-stage execution plan after owner sign-off.

## Voice MVP implementation status

The backend and `/assistant` UI for the voice/text prototype are implemented and pass unit/mocked tests, while real-device audio verification and external account gates remain pending:

- Frontend microphone push-to-talk, stop, transcript editing, text fallback, listening/processing/speaking states, replay, stop, and mute controls are implemented and wired to `/api/v1/voice/sessions` and `/api/v1/voice/turns`.
- Both `AzureSpeechAdapter` (`SPEECH_PROVIDER=azure`) and `SarvamSpeechAdapter` (`SPEECH_PROVIDER=sarvam`) are implemented behind backend-only secrets.
- Gujarati, Hindi, and Indian English locale selection is implemented.
- Durable `voice_conversation_sessions` (hashed capability tokens, 15-min idle / 60-min absolute TTL, 10-turn bound, `DELETE /api/v1/voice/sessions/current`) and rate limiting are implemented in the backend.
- Verified hospital hours, address, contact details, departments, doctors, greetings, medical-safety refusals, emergency help, configured demo-map directions, approved-knowledge FTS retrieval, and optional `LocalOllamaLLMAdapter` structured orchestration are connected.
- Patient registration and appointment actions remain unavailable from public voice flow.
- Real speech quality, microphone capture with real hardware, live Sarvam/Ollama calls, and speaker playback remain unverified. Automated provider tests use mocks only.

Required provider setup:

1. Obtain a Sarvam AI account and verify current STT/TTS products, locale/voice availability, pricing/credits, rate limits, privacy terms, and retention.
2. Implement a Sarvam adapter behind the speech-provider abstraction and document its required backend-only environment variable when code support exists.
3. Keep all provider credentials out of frontend variables, source, commits, and public environment.
4. Restart the backend and run consented real-device tests through localhost or HTTPS. Keep text fallback available.

Manual device tests remain for microphone permission, recording, STT, TTS playback, mute/replay/stop, real noisy-room recognition, and language quality for Gujarati, Hindi, and Indian English.

1. Implement Sarvam STT and TTS provider adapters, backend-only configuration, timeout/error/quota handling, and safe text fallback.
2. Run manual microphone, speaker, transcript-editing, replay/stop/mute, network/provider failure, and emergency fallback checks for each selected locale.
3. Benchmark Gujarati, Hindi, and Indian English using consented, non-sensitive recordings and agreed accuracy/task-completion criteria; do not claim quality before results exist.
4. Refine intent coverage only for verified low-risk public facts and configured navigation. Patient and appointment voice actions remain unavailable.
5. After the voice MVP review, separately scope approved static knowledge/RAG, replaceable LLM, typed Pydantic decision output, and safe action orchestration. Do not start OIDC, queue, pharmacy, laboratory, billing, or other unrelated modules in this stage.

The read-only public directory/navigation slice may be developed before Stage 2 because it contains only fictional data and no staff-managed writes. It does not change the Stage 2 prerequisite for protected operations.

Queue, clinical, and payment work still require their own workflow/role approval. PostgreSQL integration smoke verification is complete locally. The current voice code is a prototype using Azure adapters; Sarvam, real speech evaluation, robust session expiry, RAG, and LLM integration remain pending.
