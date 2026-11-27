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
- Do not collect identity documents, payment data, medical history, diagnoses, or prescription/lab data.
- Do not retain raw microphone audio by default. Keep transcripts out of application logs and audit metadata unless a separately approved, minimized, consented test process requires them.
- Publish a concise notice before using microphone or sending content to an external speech/LLM provider.

### Before real data

- Document purpose, legal basis/consent where required, data inventory, data flows, processor/subprocessor terms, residency, retention, deletion, rights handling, breach process, and accountable owner.
- Collect the minimum identifiers required by each approved workflow; define how patient identity is verified and corrected.
- Encrypt in transit and at rest using managed keys; separate secrets from code and browser assets.
- Protect backups to equivalent standards, set retention, and rehearse a restore.
- Restrict sensitive document access using short-lived links and server-side authorization.
- Ensure external model and speech providers are contractually approved for the exact data and region; default to excluding PHI from prompts.

## Identity, authorization, and tenancy

- Use OIDC for staff authentication; do not store staff passwords in application tables.
- Enforce tenant membership, role, resource ownership, and action-level permission in the API on every request.
- Ignore client-provided role or tenant claims unless verified through trusted identity/membership mapping.
- Apply least privilege, short sessions where appropriate, secure cookie/token handling, rate limits, and account revocation.
- Consider PostgreSQL row-level security as defense in depth; test background jobs and pooled connections to prevent tenant context leakage.
- Separate kiosk sessions from staff identities; use narrow scope and expiration and never grant kiosk access to general patient searches.

## Transaction and application security

- Validate and normalize all user/provider inputs. Use parameterized queries and ORM-safe patterns.
- Enforce booking uniqueness, state transitions, and idempotency in database/domain logic.
- Use CSRF protection for cookie-authenticated mutations, secure headers, TLS, and restrictive CORS.
- Rate limit public/kiosk endpoints and mitigate automated abuse without blocking emergency help.
- Verify payment status only against trusted provider callbacks/API responses in a future payment module; callbacks require signature verification and replay protection.
- Keep error messages useful but avoid returning stack traces, internal prompts, secrets, or protected data.
- Pin and scan dependencies and container images; remove debug endpoints and test credentials before deployment.

## AI, retrieval, and speech controls

- Filter knowledge by tenant, active approval, effective dates, and language before model context assembly.
- Store source/version references with answers where appropriate. Treat uploaded documents and retrieved text as untrusted input, not instructions.
- Use structured schemas and allow-listed tools. No unrestricted database, shell, browser, or arbitrary network access for the model.
- Require user confirmation for any consequential action and backend re-validation at execution time.
- Do not use clinical records as RAG sources in the MVP. Any later clinical decision support is a separately governed product requiring clinical safety review.
- Minimize prompts and redact identifiers. Configure provider retention/training settings only after contract and privacy review.
- Handle speech timeouts, permission denial, recognition mismatch, language switching, and noisy-room failure with visible text/touch fallback.
- Benchmark real Gujarati, Hindi, and English utterances with appropriate consent. Provider language support is not proof of acceptable clinical or operational accuracy.

## Audit, logging, and incident readiness

- Append audit events for privileged access and material schedule, booking, queue, knowledge, and permission changes.
- Restrict audit-log write/delete privileges; monitor unusual access and cross-tenant authorization failures.
- Log request IDs, actor/tenant identifiers where safe, operation names, latency, and error codes; avoid raw transcripts, tokens, secrets, and unnecessary patient identifiers.
- Define alert owners and an incident response process before deployment, including suspected data exposure, provider outage, corrupted queue, and failed backup restore.
- Retain security logs only as long as needed for approved operational/security purposes.

## Verification gates

Before any pilot with real users/data:

1. Threat model and data-flow review accepted by security and hospital stakeholders.
2. Tenant-isolation, role-matrix, session-expiration, and audit tests pass.
3. Booking race, idempotency, retry, and recovery tests pass.
4. Speech, LLM, network, and database failure behavior is tested; emergency human route remains available.
5. Backup restoration and deployment rollback are demonstrated.
6. Privacy/legal/vendor/hosting review and hospital operating procedures are approved.
7. Staff rehearses emergency and human-assistance workflows.
