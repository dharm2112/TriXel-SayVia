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

## Architecture and zero-additional-cost prototype direction

Use a modular monolith with:

- **Patient and staff web application:** Next.js, TypeScript, Tailwind CSS as the target styling choice, responsive kiosk/tablet layouts; Vercel is the target host.
- **Backend:** Python 3, FastAPI, Pydantic, SQLAlchemy/Alembic in a modular monolith; Render is the target host.
- **Authoritative store:** PostgreSQL for hospital and transaction data. Existing PostgreSQL is used for development and can be evaluated for approved knowledge retrieval. Evaluate PostgreSQL full-text search and open-source multilingual embeddings/`pgvector` before choosing a vector design.
- **Identity:** OIDC-compatible identity provider; staff roles and hospital membership are enforced by the API. Select the operational provider during deployment design.
- **Voice:** Sarvam AI is the target STT/TTS provider for Gujarati (`gu-IN`), Hindi (`hi-IN`), and Indian English (`en-IN`), behind replaceable backend adapters. This is a direction, not an implemented integration or quality claim. The current prototype contains Azure Speech adapters and mocked provider tests.
- **Intelligence:** Plan for approved-source RAG, replaceable LLM provider, intent/action classification, structured Pydantic decisions, bounded session memory, and backend safety/authorization checks. None of the RAG or LLM integration is implemented.
- **Knowledge:** Separate approved static sources (hospital FAQs, policies, uploaded documents, facilities, visiting rules, insurance/billing information, and navigation guidance) from dynamic PostgreSQL data (departments, doctor profiles and verified schedules, appointment state, and registration instructions). Dynamic facts and transaction outcomes must be fetched/confirmed by authorized application services.
- **Maps:** SVG/JSON floor plans and a small graph-routing module for the first manually mapped floor; no indoor positioning in MVP.
- **Hosting and cost:** Vercel frontend and Render backend are the target prototype deployment, subject to checking current plan eligibility, resource limits, sleep/availability behavior, data location, and terms. Sarvam credits/free allowance, LLM limits, and embedding compute are finite and must be monitored. No paid service or additional infrastructure is assumed or authorized; no free tier is guaranteed or unlimited. Native local development remains supported; Docker is out of scope.

This keeps early development understandable and testable without splitting the product into microservices. Extract a module only when scale, isolation, team ownership, or a required integration justifies the cost.

## Intelligence and data boundaries

The planned turn pipeline is: capture selected language and speech/text input; transcribe through the STT adapter; classify intent and safety; retrieve approved static knowledge when needed; look up current dynamic database facts when needed; produce a schema-validated response/action proposal; validate it in backend domain services; then render text and optionally synthesize speech. Retrieved content is untrusted evidence, never authority to execute an action or proof that a transaction happened.

The LLM may propose an allow-listed action but may not access SQL, mutate records, choose a tenant, or bypass staff permissions. Any consequential action requires established identity, scoped authorization, validated parameters, explicit confirmation, duplicate protection, and a successful authoritative backend response. Public voice patient and appointment actions remain unavailable.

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

The current application has a `/assistant` prototype with typed questions, microphone capture, transcript editing, deterministic read-only intents, and Azure Speech STT/TTS adapters. Automated provider tests use mocks; real microphone operation, provider calls, playback, and speech quality in the three locales have not been verified. The current voice assistant is not RAG- or LLM-backed. Sarvam AI STT/TTS is the new target choice and requires an adapter implementation, backend-only credentials, account/credit/limit checks, and real-device validation. Vercel and Render are target hosting choices, not verified deployments. PostgreSQL migrations, seed, model check, and the opt-in PostgreSQL integration smoke test have passed locally; broader PostgreSQL concurrency and deployment operations remain to be verified. Live OIDC-provider verification remains pending and is outside the current voice-first milestone. The prototype uses synthetic data only and is not a deployed system or compliance assessment.

## Related documents

- [Product requirements](./PRODUCT_REQUIREMENTS.md)
- [System architecture](./SYSTEM_ARCHITECTURE.md)
- [Database design](./DATABASE_DESIGN.md)
- [API design](./API_DESIGN.md)
- [Development roadmap](./DEVELOPMENT_ROADMAP.md)
- [Security and safety](./SECURITY_AND_SAFETY.md)
- [Technology decisions](./TECHNOLOGY_DECISIONS.md)
- [Master project plan](./MASTER_PROJECT_PLAN.md)
