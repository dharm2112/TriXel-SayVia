# SayVia | Voice-first outpatient hospital management

Act as the product architect, clinical workflow designer, AI engineer and full-stack engineer for the existing SayVia repository. Use this as one master prompt. The current task is research and planning only. Do not implement code, install packages, run migrations, access live patient data, change Neon, deploy or send email. Return a structured plan and stop. The phases below define future work once I explicitly authorize implementation.

## 1. Product vision

Make one outpatient visit work from the first spoken question through medicine collection. Patients should be able to use their preferred language and available speaking voice, switch to typing, get a confirmed appointment, follow their turn privately and collect the correct prescription. Staff should enter information once. Each authorized person should see the next task as soon as the relevant change is committed. A returning patient should keep one verified hospital file with separate dated visits.

Continue the existing SayVia visual design. Preserve current kiosk, assistant and staff workflows. Extend existing screens only where needed for new capabilities. Keep inpatient admissions, insurance, billing, laboratory orders, procurement and external health record exchange as separately estimated future modules. Do not claim that outpatient coverage completes those workflows.

## 2. Inspect the working tree before proposing changes

Read README, docs, applicable AGENTS.md, frontend contracts and components, backend models, Alembic migrations, routes, services, tests, Docker and deployment configuration. Treat current uncommitted work as user work. Never print secrets. Distinguish verified local code, documented intent and behavior requiring runtime tests.

Use these audit findings as starting points and check them again.

| Existing location | What matters for the plan |
|---|---|
| backend/app/ai/graph.py, ai/providers.py, audio/, api/routes/voice.py | LangGraph, model adapters and audio processing are already present in the working tree. Trace actual route coverage, tests and fallback behavior before extending them. |
| backend/app/schemas.py, services/voice_sessions.py | Keep AssistantDecision, AssistantTurnResult, booking_metadata, locale, expiry and session boundaries compatible. |
| backend/app/models/patient.py, services/voice_booking.py, api/routes/appointments.py | Optional patient email, a conditional slot claim and a unique active-slot index already exist. Check voice and staff paths together. A lost claim currently returns to slot selection with previously stored candidates. |
| backend/app/services/voice_booking.py | Age becomes January 1 of an estimated year and is used for patient matching. This can split or mislink files. Review spoken confirmations that repeat personal data in public. |
| backend/app/services/queue.py, api/routes/queue.py, services/ws_queue.py | Public lookup accepts a token or appointment ID. Position counting uses hospital and day while calling can filter by doctor. Review public fields, timezone and connection isolation. |
| backend/app/auth/permissions.py, models/identity.py, models/catalog.py | Doctor and pharmacist permissions exist. Verify how logged-in doctors map to directory doctors and who is authorized for each visit. |
| frontend/src/app/kiosk/page.tsx, src/lib/mock-data.ts, src/app/staff/ | The kiosk can fall back to mock directory information. Trace every production fallback and staff data source. Reuse the existing layouts, forms, typography, motion, localized content and accessibility patterns. |

## 3. Define the patient journey

1. Let patients choose English, Hindi or Gujarati and preview supported TTS voices. Use a safe default if unavailable. Allow speed adjustment where supported. Remember preferences only with permission and reset the shared kiosk after each session.
2. Ask what the patient needs. Accept multiple details in one sentence. Ask one short question for the next missing or uncertain detail. Handle interruptions, corrections, code-switching, spelling, background speech, silence, repeat, back, restart and staff handoff. Preserve verified answers across a switch between voice and typing.
3. Resolve relative dates in hospital local time. Say the actual date and time before confirmation. Clarify ambiguous names, AM/PM and dates. If the doctor changes, clear dependent slot selections. Offer only real alternatives for leave, closures or full schedules.
4. Support new and returning patients. Use a hospital-specific patient number plus verification or a staff-assisted identity check. Phone possession alone cannot distinguish family members. Handle minors, caregivers, twins, changed numbers, missing dates and duplicate candidates. Never reveal a candidate's history during matching. Record approximate age separately with its observation date. Review suspected legacy estimates manually without overwriting genuine January 1 birthdays.
5. Offer a private optional email field and a separate visit-specific alert choice. Ask “Would you like an email when two people are ahead of you? You can skip this.” Support spelling, visual correction, masked confirmation, verification, resend limits and opt-out. A stored email does not imply permission. Skipping, failed verification or provider downtime must never block booking.
6. Summarize doctor, facility, date and time. Obtain explicit confirmation. Claim the slot and issue the appointment, queue entry and tracking credential reliably. Announce success only after commit. Offer a private receipt, printable or QR option, directions and tracking help.
7. Let verified patients check status, cancel or reschedule according to hospital policy. Reconfirm changes. Preserve the old booking if the replacement fails. Handle expiry, stale tabs, dropped connections, double clicks and repeated spoken confirmations.

Example using illustrative availability only

> Patient — “Book Dr Shah tomorrow morning. I’ve been here before.”
>
> Assistant — “I can help. Do you have your patient number, or would you like help finding your file?”
>
> After verification — “Dr Shah has 9:30 and 11 on Tuesday, 8 June. Which works for you?”
>
> Patient — “Actually, afternoon.”
>
> Assistant — “There’s a 3:15 opening that afternoon. Would you like that one?”
>
> If the slot is taken during confirmation — “Someone just booked 3:15. I can still offer 3:45 or 4:10. Which would you prefer?”

## 4. Separate identifiers and protect tracking

| Identifier | Purpose | Access |
|---|---|---|
| Hospital patient number | Stable link to the verified patient file | Authorized staff and verified patient workflows |
| Appointment ID and encounter ID | Link a reservation to the actual consultation | Internal record-level authorization |
| Queue token such as A-104 | Call a patient in the waiting area | Public display of minimal queue information only |
| Private tracking credential | Follow one visit across departments | Random, expiring, revocable, rate-limited and stored as a protected digest |
| Prescription reference | Retrieve the correct signed prescription and version | Authenticated pharmacy staff with patient verification |

Design a private progress timeline covering booked, checked in, waiting, called, in consultation, prescription ready, pharmacy processing and collected. Include cancelled, delayed, missed, partially dispensed and closed without prescription paths. Derive this view from domain records. Keep diagnosis, medicines and notes off public displays, emails and unauthenticated tracking. Require additional verification for sensitive details and changes. Provide secure recovery for lost receipts. Avoid credentials in logs, analytics and referrers. Plan a compatible transition away from any public lookup exposing private fields.

## 5. Make booking and queue alerts reliable

- Use one booking service for voice, web and staff. Recheck hospital, active doctor, local schedule, duration, leave, future time, slot availability and patient conflicts inside the write transaction. Address overlapping intervals with different start times. Retain the database uniqueness guarantee. Use idempotency keys with request matching so a retried success returns the original receipt.
- On conflict, discard stale choices and fetch fresh slots. Plan transaction rollback for failed patient creation, queue allocation or appointment writes. Define how staff resolve duplicate records and record an audited correction.
- Recommend one queue per hospital, doctor, local service date and clinic session unless the hospital runs a shared line. Define how check-in, priority, walk-ins, late arrival, skipped tokens, pauses and reassignment affect order. Do not let future appointments join an active line prematurely.
- Use the same ordered eligible list for call-next, website, voice, staff, WebSocket and email. Count waiting patients before this patient, excluding the person currently being served. Show a separate current token. Label estimated times as estimates. Never subtract token numbers.
- Trigger one near-turn email when an opted-in, verified, waiting patient first has two or fewer waiting patients ahead in an active queue. Cover initial entry at two or fewer and jumps from four to one. Use the real count. At zero say “You’re next.” Suppress stale alerts after call, cancellation, transfer, completion or opt-out. Define rebooking as a new alert cycle with renewed consent.
- Write an outbox event in the same database transaction as the queue change. Use a durable worker with a unique notification key, provider idempotency where supported, bounded retries, freshness checks, bounce handling and delivery diagnostics. Handle a crash after provider acceptance without promising exactly-once email delivery. Email failure must not move the queue.
- Example email subject “Your turn is approaching”. Body “Two people are waiting ahead of you. Please stay near the waiting area. Check your private tracker for the latest position.” Localize this message. Never include medical details.

## 6. Doctor workspace

- Give each verified doctor a live list of their assigned appointments, check-in status, waiting order and next action. Link staff identity to a doctor within the correct hospital. Define coverage and reassignment permissions. Require patient identity confirmation before opening or signing a visit.
- Create a new file only when a new patient is established. Start a separate encounter for each visit. Show authorized prior encounters, relevant allergies, current medications, previous prescriptions, reports if available, and follow-up plans with dates and provenance. Distinguish unknown allergies from confirmed absence.
- Provide manual entry and consent-based push-to-talk dictation. Show editable transcript and structured draft side by side. Support undo, correction of a specific line, draft recovery, concurrent edit protection and a typed fallback. Stop recording on patient switch or timeout.
- Capture clinician-entered complaint, observations, assessment, plan and follow-up. Keep clinical dictation isolated from the public assistant. AI may transcribe and organize clinician statements. It must never invent a diagnosis, drug, strength, dose, duration or substitute.
- For each medication capture name, formulation, strength and unit, dose and unit, route, frequency, duration, quantity, instructions and any applicable as-needed limits. Highlight uncertain speech, similar drug names, decimals, conflicting units, missing fields and negation. Use an approved formulary. Treat the absence of a validated interaction checker as a visible limitation.
- Require explicit clinician review and an authorized signing action for the exact patient and version. Block unresolved critical ambiguities. Save author, timestamp and immutable signed content. Changes require an audited replacement or cancellation. Notify pharmacy immediately and require reconciliation if any quantity has already been supplied.

## 7. Pharmacy portal

Provide an authenticated pharmacy worklist. Search by prescription reference, scan a QR, or use a verified hospital patient number to select the appropriate active prescription. An ID locates a record and never grants access by itself. Confirm patient identity before handover.

Show only dispensing-relevant information including authorized patient identifiers, prescriber, date, version, medication instructions, relevant warnings, prescribed quantity, supplied quantity and balance. Exclude unrelated consultation notes. Draft prescriptions must never appear as dispensable.

Support pending, clarification requested, ready, partially supplied, completed, cancelled and superseded states. Route unclear orders back to the prescriber. Never auto-substitute. If inventory is enabled, show shelf, batch, expiry and stock. Exclude expired or recalled batches. Validate legal and hospital restrictions before permitting partial supply, refills or substitutions.

At handover atomically recheck signature, current version, remaining quantity and stock. Record pharmacist, timestamp, item, batch where applicable and quantity. Protect against two counters supplying the same order. Keep append-only corrections and an auditable balance. Update the patient tracker without exposing medicine names. Allow an external pharmacy or no-prescription visit to close without false collection status.

## 8. Technical blueprint and security

Keep Next.js, React, FastAPI, SQLAlchemy, Alembic and Neon PostgreSQL. Use a modular monolith and a durable notification worker initially. The browser calls authenticated backend APIs. Keep database credentials server-side. Use appropriately sized pooled application connections and a migration-compatible connection. Plan isolated synthetic test data, backup recovery drills and reversible migrations.

Propose a relationship diagram and field-level data dictionary. Reuse hospitals, memberships, doctors, patients, slots, appointments, queue entries, voice sessions, knowledge and audit records. Evaluate additions for doctor assignments, identity verification, visit credentials, contact preferences, notification outbox, encounters, clinical note versions, prescriptions, medication items, dispensing events, stock lots and stock movements. Specify foreign keys scoped by hospital, uniqueness, indexes, statuses, permitted transitions and retention. Avoid duplicate sources of truth.

Define a role-by-action matrix for patients, reception, doctors, pharmacy, admins and workers. Enforce organization and object access on every read, write, export and live subscription. Administrative access alone should not expose clinical notes. Plan staff MFA, secure cookies, CSRF protection, rate limits, encryption, least privilege, session revocation, audit of record views and changes, kiosk reset and incident response. Test direct ID tampering. Document third-party speech, model and email data flows, retention, consent and safe alternatives. No raw clinical data in debug traces or test fixtures.

Use committed Neon data for all production screens. Distinguish empty results from service failure. Never silently show mock doctors or stale availability. Publish updates after commit, refetch snapshots on reconnect and support polling fallback. Test that a staff schedule change reaches the kiosk and assistant without a deployment.

Keep typed LangGraph routing, LangChain structured output, Pydantic validation and deterministic fallbacks. Preserve emergency handling and existing restrictions on medical advice. Use current database lookups for live facts and approved hospital-specific retrieval for relevant informational questions. Keep responses short. Never let model output authorize a transaction. Separate clinical draft schemas from patient responses. Avoid raw audio retention. Test noise reduction against original audio for names, short answers, numbers and medication units in all three languages.

## 9. Plan delivery in this order

| Phase | Deliverable | Demonstration required before moving on |
|---|---|---|
| 0 | Baseline and risk review | Map current routes, contracts, permissions, schema and uncommitted work. Identify migration risks and policy decisions. |
| 1 | Accurate voice and staff booking | Two users racing for one slot produce one booking. The other sees fresh alternatives. A retry produces the same receipt. No guessed birth date links a file. |
| 2 | Private tracking and optional email | Two doctors have independent queues. A jump from four to one triggers one accurate email. Skipping email works. A public token cannot open a chart. |
| 3 | Doctor worklist and patient history | A returning patient has one verified file and two visits. An unassigned doctor cannot access it. |
| 4 | Dictated and typed prescriptions | An uncertain dose blocks signing. Only the signed version appears at pharmacy. |
| 5 | Pharmacy and handover | Partial supply preserves the correct balance. Concurrent counters cannot over-dispense. Cancellation invalidates stale screens. |
| 6 | Pilot readiness | Verify end-to-end multilingual journeys, accessibility, outages, recovery, isolation, notification failures and clinical sign-off using synthetic data. |

For each phase supply affected files, UI changes, API examples, schema changes, risks, dependencies, tests, rollout, rollback and measurable acceptance criteria. Track booking completion, slot conflicts, wrong-file incidents, duplicate writes, queue count accuracy, notification delay, speech field correction rates by language, clinician draft corrections and response latency. Separate targets from measured results.

## 10. References to use in the plan

Assume an India-based outpatient pilot for planning because of the existing languages and emergency flow. Confirm jurisdiction, current rules, clinical policies, practitioner authorization, signature requirements, retention and permitted drug categories with qualified reviewers before live use. Standards alignment does not establish compliance or require immediate ABDM integration.

- Use the [NRCeS ABDM PrescriptionRecord profile](https://nrces.in/ndhm/fhir/r4/StructureDefinition-PrescriptionRecord.html) to map prescription documentation and [HL7 FHIR MedicationDispense](https://hl7.org/fhir/R4/medicationdispense.html) to distinguish a signed order from actual supply.
- Review the [MeitY DPDP Rules notification](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf) and [commencement notification](https://www.meity.gov.in/static/uploads/2025/11/c56ceae6c383460ca69577428d36828b.pdf) when planning notices, data rights and operational safeguards. Check subsequent amendments and effective dates.
- Use the [CDSCO Drugs and Cosmetics Rules compilation](https://cdsco.gov.in/opencms/export/sites/CDSCO_WEB/Pdf-documents/acts_rules/2016DrugsandCosmeticsAct1940Rules1945.pdf) as historical background only. Verify current amendments and local dispensing rules before enabling regulated workflows.
- Apply [OWASP object-level authorization guidance](https://api-security.owasp.org/editions/2023/en/0xa1-broken-object-level-authorization/) to patient, visit and pharmacy lookup tests.
- Review [Neon pooling](https://neon.com/docs/connect/connection-pooling), [PostgreSQL locking](https://www.postgresql.org/docs/current/explicit-locking.html) and [AWS transactional outbox guidance](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html) for concurrency and reliable alerts. The pattern does not require AWS infrastructure.
- Review [LangChain structured output](https://docs.langchain.com/oss/python/langchain/structured-output) and [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) against installed versions. Avoid storing duplicate patient histories in graph checkpoints.

## 11. Return planning artifacts only

Begin with the vision in plain language and one complete fictional patient journey. Then provide a current-state gap analysis, role matrix, screen map, Mermaid workflow and database diagrams, API and event contracts, sample structured outputs, failure scenarios, security and clinical review checklist, and phased backlog. Identify decisions the hospital must make and recommend defaults. Flag assumptions about queues, identity, consent, pharmacy stock and external services. Do not start implementation until separately instructed.
