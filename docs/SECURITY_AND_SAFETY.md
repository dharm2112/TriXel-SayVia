# VoiceCare Security and Safety

## Scope and status

This document is an engineering baseline, not a legal opinion, security certification, or claim of compliance. Before processing real patient data, obtain qualified India-specific privacy/legal advice and a security assessment. Confirm the currently applicable Digital Personal Data Protection Act/rules, healthcare and hospital obligations, contracts, retention requirements, and any relevant ABDM requirements with counsel and the participating hospital.

## Safety invariants

- No diagnosis, independent triage, treatment selection, prescription, dosage change, or AI-assigned clinical priority.
- Emergency assistance is separate from ordinary appointment and queue flows. It must not be gated by registration, payment, patient ID, or LLM availability.
- A human support route is available for every voice-first workflow.
- LLM output is untrusted. Validate it as typed input; allow only enumerated actions; authorize and execute in domain services.
- Booking, payment, queue, and clinical state comes from the authoritative backend, never from a model response or clicked button alone.
- Unknown, conflicting, stale, or unavailable facts are surfaced explicitly. Never invent schedules, prices, policies, directions, or waiting times.

## Data handling baseline

### MVP

- Use fictional/sample patient and operational data only.
- The staff-assisted prototype may collect only fictional patient registration/contact data and fictional appointment data. Do not enter real patient information.
- Do not collect identity documents, payment data, medical history, diagnoses, or prescription/lab data.
- Do not retain raw microphone audio by default. Keep transcripts out of application logs and audit metadata unless a separately approved, minimized, consented test process requires them.
- Publish a concise notice before using microphone or sending content to an external speech/LLM provider.
- The initial `/assistant` prototype requires acknowledgment before microphone recording. Browser audio and generated response text are sent to the configured speech provider; VoiceCare does not persist audio. The current code uses an Azure Speech adapter; Sarvam AI is the target replacement and is not yet integrated or validated. Review the selected provider's processing, retention, region, quotas/credits, and terms before use with any real data.
- The current voice assistant is deterministic and read-only. It can return configured hospital hours/address/contact data, departments, and doctor directory entries only. Patient registration/search and appointment actions are refused and routed to reception; no patient identity is established in a public voice session.
- The current voice assistant also answers configured one-floor demo directions and keeps only bounded in-memory turn text for an active session. It does not store audio or transcripts and exposes no session data to another session ID.
- Public voice sessions do not connect patient or appointment actions. A generated or recognized phrase cannot create, change, or cancel a patient or appointment record.
- The current in-process conversation turn list is bounded and clearable by a client-supplied session UUID, but has no reliable TTL or authenticated user/hospital binding and does not provide production-grade contextual memory. Do not rely on it for identity, authorization, consent, or patient separation. A production session design must enforce expiry and hospital/user isolation server-side.

### Before real data

- Document purpose, legal basis/consent where required, data inventory, data flows, processor/subprocessor terms, residency, retention, deletion, rights handling, breach process, and accountable owner.
- Collect the minimum identifiers required by each approved workflow; define how patient identity is verified and corrected.
- Encrypt in transit and at rest using managed keys; separate secrets from code and browser assets.
- Protect backups to equivalent standards, set retention, and rehearse a restore.
- Restrict sensitive document access using short-lived links and server-side authorization.
- Ensure external model and speech providers are contractually approved for the exact data and region; default to excluding PHI from prompts.

## Identity, authorization, and tenancy

- Use the Authlib OIDC authorization-code client for staff authentication; do not store staff passwords or provider tokens in application tables. Accounts are matched only on the configured issuer and immutable subject and must be provisioned before sign-in.
- Enforce tenant membership, role, resource ownership, and action-level permission in the API on every request.
- Treat the `X-Hospital-ID` request header as a selector, not authority: verify the account, hospital, membership, and permission on every protected staff request.
- Store only the hash of a random opaque eight-hour session token. Use an HTTP-only `SameSite=Strict` cookie, secure cookies in production, CSRF double-submit verification for mutations, local logout revocation, and session revocation when a local account is deactivated.
- Permit passwordless development login only when both `APP_ENV=development` and `AUTH_MODE=development` are explicit. Configuration rejects development authentication in production. This convenience flow is not production authentication.
- Patient registration, search, profile, and update endpoints require `patients:register`, `patients:read`, or `patients:update` respectively. Appointment options/list/detail, booking, cancellation, and status changes require the corresponding `appointments:*` permission. Current patient/appointment permissions are granted to hospital administrators and receptionists only.
- Doctor memberships are not granted hospital-wide patient access because staff accounts are not mapped to individual doctor records. Laboratory, pharmacy, and emergency roles cannot access patient or appointment endpoints in this stage. Backend authorization is authoritative; frontend navigation and hidden controls are only usability aids.
- Patient and appointment queries include the authenticated hospital context. Composite foreign keys prevent appointments from combining a patient, doctor, or slot from different hospitals. A record outside the active hospital is returned as not found; selecting a hospital without active membership is forbidden.
- A user may have memberships at several hospitals. Hospital-scoped role changes affect one membership; global account status can be changed only when the user has no other hospital memberships. Provider-side disablement and production SSO operations require a configured identity provider.
- Staff accounts are provisioned by a hospital administrator against the configured issuer and subject; the actual OIDC provider has not yet been selected or exercised end-to-end.
- Consider PostgreSQL row-level security as defense in depth; test background jobs and pooled connections to prevent tenant context leakage.
- Separate kiosk sessions from staff identities; use narrow scope and expiration and never grant kiosk access to general patient searches.

## Transaction and application security

- Validate and normalize all user/provider inputs. Use parameterized queries and ORM-safe patterns.
- Enforce booking uniqueness and state transitions in database/domain logic. The active-slot partial unique index prevents concurrent scheduled/confirmed appointments for one slot. Idempotency-key replay is not implemented; retries after a successful reservation receive an unavailable-slot conflict.
- Use CSRF protection for cookie-authenticated mutations, secure headers, TLS, and restrictive CORS.
- Rate limit public/kiosk endpoints and mitigate automated abuse without blocking emergency help.
- Verify payment status only against trusted provider callbacks/API responses in a future payment module; callbacks require signature verification and replay protection.
- Keep error messages useful but avoid returning stack traces, internal prompts, secrets, or protected data.
- Pin and scan dependencies and container images; remove debug endpoints and test credentials before deployment.

## AI, retrieval, and speech controls

- Filter knowledge by tenant, active approval, effective dates, and language before model context assembly.
- Store source/version references with answers where appropriate. Treat uploaded documents and retrieved text as untrusted input, not instructions.
- Keep approved static knowledge (FAQs, policies, uploaded content, visiting rules, facilities, insurance/billing explanations, registration instructions, navigation guidance) distinct from dynamic authoritative database lookups (hospital, departments, doctors/schedules, appointments, registration). Retrieval content cannot prove current availability, a transaction, identity, or authorization.
- Use structured schemas and allow-listed tools. No unrestricted database, shell, browser, or arbitrary network access for the model.
- Require user confirmation for any consequential action and backend re-validation at execution time.
- A future LLM may propose actions only. The backend must enforce hospital scope, staff RBAC, identity, required parameters, current business state, explicit confirmation, duplicate protection, and transaction rules. Report success only after backend commit confirmation.
- Do not use clinical records as RAG sources in the MVP. Any later clinical decision support is a separately governed product requiring clinical safety review.
- Minimize prompts and redact identifiers. Configure provider retention/training settings only after contract and privacy review.
- Handle speech timeouts, permission denial, recognition mismatch, language switching, and noisy-room failure with visible text/touch fallback.
- Sarvam AI is the target provider for Gujarati (`gu-IN`), Hindi (`hi-IN`), and Indian English (`en-IN`) STT/TTS; integration and real-world language quality are unverified. The current prototype still uses Azure Speech code. Provider language claims or mocked tests are not proof of acceptable recognition or synthesis quality.
- Treat provider quotas, free credits, and model free tiers as finite and changeable. Define throttling, explicit quota-exhaustion errors, and text/human fallback; do not retry indefinitely or assume free service.
- The current prototype's emergency behavior is an always-visible `tel:112` action plus instructions to go to reception or the nearest staffed desk; recognized high-signal emergency phrases return the same guidance. This is not a hospital dispatch, staff alert, or verified hospital-specific escalation integration. A real monitored human response path is still required before a pilot.
- Public voice endpoints have payload-size limits but no application-level rate limiting. Add tested abuse controls and operational monitoring before external exposure. Keep all speech/LLM credentials backend-only and never place them in browser bundles or public environment variables.

## Audit, logging, and incident readiness

- Append audit events for successful/failed login, logout, staff creation, role and membership changes, account activation/deactivation, and authorization failures. Events contain safe identifiers/reason codes, not passwords, session/CSRF tokens, provider tokens, or medical data.
- Patient/appointment audit events cover registration, likely-duplicate attempts, search/profile access, field updates, booking/conflict, cancellation, and status changes. Event details contain field names or status/reason codes only; they do not contain names, phone numbers, addresses, or medical details. Patient identifiers remain protected and should be treated as sensitive.
- The prototype exposes no audit update/delete API, but its application database role is not yet isolated from table ownership. Production must restrict audit-table privileges, protect exports/retention, and monitor unusual access and cross-tenant denials.
- Log request IDs, actor/tenant identifiers where safe, operation names, latency, and error codes; avoid raw transcripts, tokens, secrets, and unnecessary patient identifiers.
- Define alert owners and an incident response process before deployment, including suspected data exposure, provider outage, corrupted queue, and failed backup restore.
- Retain security logs only as long as needed for approved operational/security purposes.

## Verification gates

Before any pilot with real users/data:

1. Threat model and data-flow review accepted by security and hospital stakeholders.
2. Tenant-isolation, role-matrix, session-expiration, and audit tests pass.
3. Booking race, slot uniqueness, transaction recovery, and retry behavior tests pass against PostgreSQL. The current SQLite suite checks the partial unique index, but PostgreSQL concurrency behavior and idempotency-key replay remain unverified/not implemented.
4. Speech, LLM, network, and database failure behavior is tested; emergency human route remains available.
5. Backup restoration and deployment rollback are demonstrated.
6. Privacy/legal/vendor/hosting review and hospital operating procedures are approved.
7. Staff rehearses emergency and human-assistance workflows.
