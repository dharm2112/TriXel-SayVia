# VoiceCare Technology Decisions

## Decision status

The product owner approved the overall stack and modular-monolith direction on 2026-11-27. This is not a production hosting or vendor procurement commitment. Technology versions should be selected and pinned based on supported releases and security maintenance at deployment time.

| Area | Recommendation | Status | Rationale and validation |
| --- | --- | --- | --- |
| Architecture | Modular monolith | Approved | Lowest operational complexity while preserving domain boundaries; split only for a measured need. |
| Patient/staff web | Next.js, React, TypeScript | Approved | Shared accessible responsive web delivery for kiosks, tablets, and staff dashboards; typed contracts and mature ecosystem. |
| Backend | Python 3 + FastAPI + Pydantic + SQLAlchemy/Alembic | Approved | Strong API validation, OpenAPI generation, and Python ecosystem for retrieval/AI integrations; keep domain logic out of prompt code. |
| Primary database | PostgreSQL | Approved | Relational constraints and transactions fit appointments/queues; mature backup, migration, and hospital-scoping options. |
| Prototype database hosting | Continue PostgreSQL; evaluate a compatible no-additional-cost host after checking current terms | Provider undecided | Native PostgreSQL is verified locally. Vercel/Render are target web/API hosts, but no hosted PostgreSQL provider/free plan is selected or validated. Do not assume database hosting is included or free. |
| Knowledge retrieval | PostgreSQL full-text search first; evaluate open-source multilingual embeddings with `pgvector` | Evaluation pending | Use existing PostgreSQL where possible. Add embeddings/vector indexes only if measured multilingual retrieval quality requires them and the model/dimensions, re-indexing, compute, and storage costs are understood. |
| Authentication | Authlib OIDC authorization-code client; provider-neutral | Implementation selected; provider undecided | Avoid custom password/auth system; staff accounts are provisioned by issuer/subject. Select hosted vs self-managed provider after pilot deployment, SSO, residency, and cost review. |
| Staff authorization | Server-side role and membership checks | Required | Client-side UI hiding is not authorization; every action is checked against tenant and resource. |
| Speech | Replaceable backend provider abstraction; Sarvam AI STT and TTS target | Target selected; integration and real-audio tests pending | The current prototype still contains Azure Speech adapters and mocked tests. Sarvam is the new target for `gu-IN`, `hi-IN`, and `en-IN`; verify exact product/endpoint locale support, quality, account quotas/free credits, latency, terms, retention, and availability. Keep credentials backend-only and text fallback available. No free allowance is assumed unlimited. |
| Conversation intent | Deterministic allow-listed intent/action layer | Implemented for configured read-only intents; expansion planned | Keeps current assistant predictable. Patient/appointment writes are not exposed by voice. Future intent classification can propose only typed allow-listed actions. |
| LLM | Replaceable provider interface with structured Pydantic output | Provider and deployment approach undecided; not implemented | Compare hosted free-tier candidates (for example Gemini API and Groq API, subject to current eligibility, quotas, data terms, and model support) with local open-source models using Ollama or llama.cpp. These are evaluation candidates only, not selected providers. A free-tier policy can change or be exhausted. No provider receives real patient data without approval. |
| Jobs | Redis-backed worker | Proposed | Durable/retryable reminders and provider callbacks are separate from request lifetimes; Redis is not authoritative business storage. |
| Realtime | Polling initially; SSE if queue freshness needs it | Proposed | Simpler than WebSockets for mostly one-way updates; measure user experience before adding complexity. |
| Indoor maps | SVG/JSON floor plan plus graph routing | Proposed | Fits one manually configured floor and touch-selected origin; no hardware positioning dependency. |
| Local environment | Native PostgreSQL; containerization deferred | Current development setup | Docker is not required for this prototype. PostgreSQL 17 migrations, model check, seed, and the opt-in PostgreSQL integration smoke test have passed locally; broader PostgreSQL concurrency/authorization verification remains. |
| Prototype hosting | Next.js/TypeScript/Tailwind on Vercel; Python/FastAPI/Pydantic on Render; PostgreSQL | Target selected for evaluation; deployment not verified | Zero-additional-cost direction only. Verify current free-plan eligibility/limits, sleeping/cold starts, database options, regions/data handling, and terms before deploying. Do not assume plans are free indefinitely or sufficient for availability/privacy needs. Do not introduce paid hosting or infrastructure without approval. |
| Embeddings | Open-source multilingual embedding candidate, local execution if feasible | Not selected or implemented | Evaluate options such as BGE-M3 or multilingual E5 against Gujarati/Hindi/English hospital queries, latency, memory, licensing, and PostgreSQL `pgvector` compatibility. Prefer PostgreSQL full-text search if quality suffices. These are candidates, not decisions. |
| Interoperability | Internal domain model + future FHIR/ABDM adapter | Direction | Avoid hard-wiring partner-specific schemas; verify current official profiles and partner workflow before implementing. |
| Monitoring | Structured logs, metrics, tracing with privacy filters | Proposed | Supports operational diagnosis without collecting voice content or unnecessary identifiers. |

## Speech evidence and provider transition

Microsoft Learn's [Azure Speech language support documentation](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support) (accessed 2026-11-27) lists Gujarati (`gu-IN`), Hindi (`hi-IN`), and English India (`en-IN`) in the current speech-to-text and text-to-speech locale tables. The documentation also warns that support varies by feature. This is a feasibility signal only, not an endorsement or assurance of availability in a particular cloud region or suitability for hospital use.

Before selecting the pilot speech service, run a consented, non-clinical benchmark with speakers across target languages and realistic kiosk noise. Record per-language recognition/task completion, corrections, latency, cost, failure fallback, locale/voice availability in the chosen region, retention, and contractual data terms. Keep the provider behind an interface so a second service can be evaluated without rewriting workflows.

The existing prototype uses Azure Speech fast transcription REST API `2025-10-15` and the TTS REST endpoint, with backend-only `AZURE_SPEECH_KEY` and `AZURE_SPEECH_ENDPOINT`. Automated tests mock provider HTTP responses. No real microphone recording, provider call, audio playback, or Gujarati/Hindi/Indian English quality benchmark has been performed. Azure is not the selected target for the next milestone.

The target speech provider is Sarvam AI for STT and TTS. Before integration, verify available API products, locale codes/voices, account access, free credits and quotas, rate limits, timeout/error semantics, latency, region/data processing, retention, and applicable terms. Implement it behind the existing provider/service abstraction, without putting the key in browser code or `NEXT_PUBLIC_*` environment variables. Keep text input as a fallback whenever permission, network, quota, or provider failures prevent voice.

Do not claim Sarvam or any locale works based on documentation or mocked tests alone. Run a consented, non-clinical real-device benchmark with multiple Gujarati, Hindi, and Indian English speakers and realistic noise. Record per-locale transcript corrections, task completion, latency, failure and retry behavior, speech intelligibility, and remaining credits.

## Alternatives considered

- **Microservices:** Rejected for the first release because the workflows and team are not yet proven; adds network, deployment, and transaction complexity.
- **NoSQL as primary store:** Rejected because unique slot reservation, queue state, tenant relationships, and transactional integrity are core requirements.
- **Separate vector database:** Deferred; PostgreSQL with an extension is adequate until retrieval scale/evaluation justifies a separate service.
- **Browser-only speech APIs:** Not the default because browser/device and locale support vary. May be used as an optional experiment, never as the only voice path.
- **Model-generated SQL or unrestricted tools:** Rejected due to authorization, data integrity, and safety risk.
- **Production hospital integration in prototype:** Deferred until a partner, interface contract, data permissions, and fallback procedures are agreed.

## Intelligence and RAG design decisions

- Keep static approved-source knowledge separate from dynamic PostgreSQL facts. Static sources include approved FAQs/policies, uploaded documents, facilities, visiting rules, insurance/billing explanations, registration instructions, and navigation guidance. Dynamic lookups include hospital details, departments/services, doctor profiles and verified schedules, and transaction state.
- Compare PostgreSQL full-text search with multilingual embedding retrieval before enabling `pgvector`. Evaluate open-source embedding candidates on Gujarati/Hindi/English sample queries; no embedding model or vector schema is currently selected.
- RAG is retrieval context only. Documents are untrusted; they cannot override safety rules, authorize access, prove patient identity, or prove booking success.
- A replaceable LLM may produce structured Pydantic output describing detected language, intent/action class, retrieval/database lookup needs, proposed action/parameters, missing information, clarification and confirmation requirements, response text, safety flags, human escalation, and execution status. This contract and orchestration are planned, not implemented.
- Backend services alone validate tenant, staff RBAC, identity, current state, business rules, confirmation, and duplicate protection. Report transaction success only after authoritative commit confirmation.
- Session memory should be bounded, isolated, expiring, and clearable. It is context only, never proof of identity or authorization.

## Revisit triggers

Revisit decisions when there is measured load, multiple engineering teams, a hospital SSO/HIS requirement, a validated need for separate data residency, speech quality failing pilot thresholds, retrieval indexes exceeding operational limits, or a contractual requirement that changes the hosting/provider choices.

## Open decisions before deployment or intelligence implementation

- Which current Sarvam STT/TTS products, endpoints, locale/voice offerings, quotas, credits, retention terms, and error/rate-limit behaviors are available to the project account?
- What PostgreSQL hosting option is compatible with the Render backend and satisfies the zero-additional-cost constraint without exposing synthetic or future patient data to unsuitable terms?
- Do current Vercel and Render plans meet frontend/backend needs, including sleep/cold starts, storage/network limits, region, operational availability, and data-processing terms?
- Which LLM option, if any, meets language, structured-output, safety, data handling, and cost requirements? Hosted free-tier candidates and local open-source models remain unevaluated.
- Does PostgreSQL full-text search meet multilingual retrieval needs, or does an evaluated open-source embedding model with `pgvector` provide a material improvement within compute/storage limits?
- What expiry policy, store, authenticated user binding, hospital isolation, deletion behavior, and retention limits should production conversation memory use?
- Which OIDC provider will be selected for staff sign-in? This remains outside the current voice-first milestone.
