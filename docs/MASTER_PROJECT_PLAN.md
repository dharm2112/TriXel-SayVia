# VoiceCare Master Project Plan

## Product goal

VoiceCare is a multilingual, voice-first smart hospital management and patient assistance prototype for India. Patient and clinical transactions are enabled only after authorization, verified identity, explicit confirmation, and safety review.

## Current approved MVP

The implemented application demonstrates:

- Next.js/React/TypeScript patient and staff interfaces.
- FastAPI, SQLAlchemy, Alembic, PostgreSQL, synthetic seed data, and automated tests.
- Staff development authentication foundation, roles, tenant scoping, audit events, and patient/appointment APIs.
- Verified public hospital directory, department, doctor, and one-floor demo navigation data.
- Existing Azure Speech STT/TTS adapters behind backend configuration; this is not the selected provider for the next milestone.
- A patient voice/text assistant with transcript correction and text fallback.
- PostgreSQL 17 migration, seed, model check, and opt-in integration smoke test verified locally.

## Current priority: voice-first MVP

The existing prototype includes push-to-talk recording, a 15-second recording limit, transcript editing, text fallback, manual locale selection, Azure STT/TTS adapters, playback controls, and mocked adapter/API tests. Real microphone capture, external provider calls, audio playback on a real speaker, and Gujarati/Hindi/Indian English recognition and synthesis quality have not been verified.

The immediate target is Sarvam AI for STT and TTS (`SPEECH_PROVIDER=sarvam`), behind replaceable backend-only provider adapters. `SarvamSpeechAdapter` is implemented and unit-tested with HTTP mocks, while live account setup, zero-day retention verification, available credits, request limits, and real-device audio benchmarks remain pending. Text input remains available when voice fails.

The current assistant enforces deterministic safety pre-gates and allow-listed read intents, backed by approved-knowledge FTS retrieval and optional `LocalOllamaLLMAdapter` (`AssistantDecision` structured output). It does not write directly to hospital tables.

Connected read-only capabilities:

- Greeting/general guidance.
- Configured hospital opening hours.
- Hospital address and contact number.
- Active department and doctor directory.
- Configured one-floor demo routes from the main entrance.
- Emergency human-help instructions.

Unavailable capabilities:

- Patient registration and patient lookup.
- Appointment checking or booking.
- Medical diagnosis, prescriptions, dosage, or triage.
- Real emergency staff notification.

## Planned intelligence and knowledge design

The later intelligence pipeline should include speech-to-text, selected/detected language handling, intent and action classification, static approved-source RAG, dynamic database lookup through application services, replaceable LLM generation, Pydantic structured output, safety validation, and response text-to-speech.

Separate sources:

- **Static, administrator-approved knowledge:** hospital FAQs and policies, approved uploaded documents, facilities, visiting rules, insurance/billing explanations, registration instructions, and navigation guidance. Track tenant, source/version, locale, approval, effective dates, and expiry.
- **Dynamic authoritative data:** PostgreSQL hospital information, departments/services, doctor profiles and verified schedules, appointment state, and registration state. Retrieve through scoped domain services at request time.

RAG results and LLM output are untrusted. They cannot override safety rules, authorize access, prove patient identity, or establish that a transaction occurred. Any model action is only a typed proposal; the backend validates hospital scope, staff RBAC, identity, current state, parameters, business rules, explicit confirmation, and duplicate protection. Only a committed backend response can establish transaction success.

The proposed Pydantic decision contract should cover detected language, intent/action class, RAG/database lookup requirements, proposed action/parameters, missing information, clarification and confirmation requirements, response text, safety flags, human escalation, and execution status. This contract, RAG, and LLM orchestration are not implemented.

Conversation context is planned to be bounded, session-scoped, locale-aware, clearable, expiring, and isolated by hospital and user/session. Memory is context only, never proof of patient identity or authorization. The current prototype's in-process turn list is not reliable contextual follow-up or production-grade session isolation.

## Provider status

Sarvam AI is the target STT/TTS provider; integration is pending. The prototype still uses Azure Speech code and its current Azure-specific backend configuration. Do not copy Azure config as Sarvam configuration: use the Sarvam provider's current credential setup only after the backend adapter is implemented, and never expose its API key in frontend code or public environment variables.

For LLMs, compare hosted free-tier options (for example Gemini API and Groq API, subject to current terms and quotas) with local open-source models using Ollama or llama.cpp. For retrieval, evaluate PostgreSQL full-text search first, then open-source multilingual embedding candidates such as BGE-M3 or multilingual E5 with `pgvector` if testing shows a need. These are candidates, not selections. Verify licensing, language coverage, hardware/compute needs, data terms, and cost. No unlimited free tier is assumed.

## Hosting and cost direction

Target the existing architecture on Vercel for Next.js/TypeScript/Tailwind, Render for Python/FastAPI/Pydantic, and PostgreSQL. This is a target, not a completed deployment. Check current free-tier eligibility, quotas, cold starts, region/data handling, service availability, and terms before use. Do not introduce paid services, extra hosting, Docker, or infrastructure without approval.

## Prioritized implementation plan

1. Implement Sarvam STT/TTS adapters behind the existing speech-provider abstraction; keep credentials backend-only and provide explicit timeout, error, quota/credit, and network handling.
2. Test the complete voice flow with a real microphone and speaker for Gujarati, Hindi, and Indian English. Record accuracy, corrections, task completion, latency, failures, and provider limits; no claims from mocked tests alone.
3. Keep the assistant read-only and improve verified low-risk intents only. Patient registration/search, appointment lookup/booking, staff notification, and clinical functions stay unavailable from the public voice assistant.
4. After the voice MVP review, design approved knowledge ingestion and RAG, static/dynamic data boundaries, replaceable LLMs, the structured Pydantic contract, context/session lifecycle, authorization, safety, and cost controls.
5. OIDC provider selection, queue management, pharmacy, laboratory, billing, and other unrelated modules are explicitly outside this milestone and require later prioritization.

## Safety status

The public assistant:

- Never performs a sensitive write.
- Refers appointment and patient requests to reception.
- Refers medical questions to qualified staff.
- Displays `tel:112` emergency instructions without claiming notification or triage.
- Keeps provider secrets backend-only.
- Stores only bounded in-memory turn text for active voice sessions.
- Does not persist recorded audio.
- Does not claim staff were notified or an appointment was booked.

## Remaining dependencies

- Live OIDC provider handshake.
- Sarvam account/provider integration and real Gujarati/Hindi/Indian English microphone and speaker testing.
- Verified current hosting/provider free tiers, credits, limits, and terms.
- RAG/LLM/provider decisions after voice MVP review.
- Patient identity/consent design before patient or appointment voice actions.
- Queue/check-in/walk-in workflow approval.
- PostgreSQL broader permission and concurrency verification.
- Staff alert and emergency-operating procedure approval.
