# VoiceCare Project Overview

## Purpose

VoiceCare is a multilingual, voice-first hospital assistance and operations platform for patients and hospital teams in India. It should make routine hospital journeys easier while keeping staff in control of consequential and clinical decisions.

The assistant may understand a request and propose an approved action. Application services must validate the user, tenant, permissions, current data, and transaction rules before changing authoritative records. The language model is never a database administrator, clinician, or source of truth.

## Product outcomes

- Help patients find verified hospital information in Gujarati, Hindi, or English.
- Make appointment discovery, booking, and check-in understandable and accessible.
- Coordinate appointment and walk-in queues without assigning clinical priority.
- Reduce repetitive front-desk questions while keeping human assistance easy to reach.
- Give authorised staff a reliable view of operational workflows.

## Users

| User | Primary needs |
| --- | --- |
| Patient or caregiver | Directions, verified FAQs, appointment and queue information, human help |
| Reception employee | Patient lookup, booking support, check-in, walk-in tokens, queue controls |
| Doctor or authorised clinical staff | A later, permissioned clinical workflow; no clinical record access in MVP |
| Laboratory and pharmacy staff | Later department-specific workflows |
| Hospital administrator | Configure hospital information, staff access, schedules, and operational views |
| Emergency personnel | A direct, separate path to authorised clinical staff; never an AI triage flow |

## MVP direction

The broader product direction includes:

1. A patient kiosk/tablet interface with language selection, voice and touch input, visible transcript, and human-help fallback.
2. FAQ and facility answers grounded only in administrator-approved, fictional/sample hospital content.
3. Doctor/department discovery from seeded data.
4. Appointment slot lookup and booking, with a database-enforced single reservation per slot.
5. Reception dashboard for appointments, walk-ins, check-in, and transparent queue status.
6. One manually mapped floor with screen-selected starting point and a visible route to a selected destination.
7. Basic role-based staff sign-in, tenant scoping, and audit events for staff actions.
8. A clear emergency help action that bypasses ordinary booking and queue flows and directs the patient to hospital staff.

The MVP uses fictional data only. It does not diagnose, triage, prescribe, process real payments, store real medical records, or connect to a hospital information system.

## Product guardrails

- Voice is primary but never mandatory; touch, text, and human assistance remain available.
- Show the recognized request and ask for confirmation before bookings or other meaningful changes.
- On uncertainty, missing knowledge, or service failure, say so and provide a safe next step.
- Never invent schedules, prices, clinical facts, locations, queue estimates, or policies.
- Public displays and spoken announcements must not reveal sensitive patient information.
- Emergency care must not wait for registration, payment, patient ID, or AI interaction.
- Clinical priority is set only by authorised clinical personnel.

## Proposed architecture and stack

Use a modular monolith with:

- **Patient and staff web application:** Next.js, React, TypeScript, responsive kiosk/tablet layouts.
- **Backend:** Python 3, FastAPI, Pydantic, and SQLAlchemy/Alembic; a single API deployable organized by domain modules.
- **Authoritative store:** PostgreSQL; use transactions, constraints, and row-level tenant scoping. Add `pgvector` only for the grounded FAQ/document retrieval module.
- **Background work:** Redis-backed worker for reminders and retryable integration jobs; no business transaction relies on a browser task or in-process background callback.
- **Identity:** OIDC-compatible identity provider; staff roles and hospital membership are enforced by the API. Select the operational provider during deployment design.
- **Voice:** Azure Speech is selected for the initial prototype adapter. Its published support tables list `gu-IN`, `hi-IN`, and `en-IN` for relevant speech features; this is not proof of quality, endpoint availability, or production suitability. Real-recording evaluation remains required.
- **Conversation:** The initial assistant uses deterministic, allow-listed read actions for existing hospital data. No LLM, FAQ/RAG, patient transaction, or model-driven tool execution is enabled.
- **Maps:** SVG/JSON floor plans and a small graph-routing module for the first manually mapped floor; no indoor positioning in MVP.
- **Packaging/operations:** Native local dependencies for current development; Docker/containerization is out of this stage and remains a separate future infrastructure decision. Production deployment target is undecided.

This keeps early development understandable and testable without splitting the product into microservices. Extract a module only when scale, isolation, team ownership, or a required integration justifies the cost.

## Principal risks and responses

| Risk | Initial response |
| --- | --- |
| Speech recognition errors, especially code-switching, accents, and noisy kiosks | Benchmark recorded consented test utterances with Gujarati/Hindi/English speakers; display transcript; require confirmation; retain touch/text and staff fallback |
| Hallucinated or stale hospital information | Approved-source retrieval, source/version metadata, freshness controls, explicit “not found,” and no generated operational facts |
| Duplicate bookings or queue corruption | Database constraints, atomic transactions, idempotency keys, concurrency tests, and staff-visible correction flow |
| Exposure of patient information | Fictional data in MVP; tenant and role checks, minimal data collection, audit trail, private storage, and no sensitive public announcements |
| Unsafe clinical or emergency advice | No diagnosis, triage, prescriptions, or AI clinical prioritisation; separate emergency path to human staff |
| Unclear legal, regulatory, hosting, or vendor obligations | Obtain qualified India-specific legal/security review and vendor terms before production patient data; do not claim compliance from this design |
| Integration complexity with hospital systems | Keep an adapter boundary; use synthetic integrations in prototype; confirm each hospital's supported interface and current ABDM specifications before implementation |

## Project status and approval gate

The product owner approved the overall stack and modular-monolith direction and approved the initial voice slice: Azure Speech behind a provider adapter, deterministic conversation/action handling, and public read-only hospital information/navigation. The `/assistant` prototype supports text input and has microphone/transcription/speech-generation adapters, but requires local Azure configuration and has not been tested with real recordings. Supported languages are selected manually; speech quality and automatic language detection are not verified. Patient/appointment actions remain staff-only because there is no patient identity flow. Emergency assistance displays a `tel:112` path and directions to reception but does not send an alert. PostgreSQL integration and live OIDC-provider verification remain pending. These documents and the prototype are not a deployed system or compliance assessment.

## Related documents

- [Product requirements](./PRODUCT_REQUIREMENTS.md)
- [System architecture](./SYSTEM_ARCHITECTURE.md)
- [Database design](./DATABASE_DESIGN.md)
- [API design](./API_DESIGN.md)
- [Development roadmap](./DEVELOPMENT_ROADMAP.md)
- [Security and safety](./SECURITY_AND_SAFETY.md)
- [Technology decisions](./TECHNOLOGY_DECISIONS.md)
