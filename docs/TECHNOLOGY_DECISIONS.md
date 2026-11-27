# VoiceCare Technology Decisions

## Decision status

The product owner approved the overall stack and modular-monolith direction on 2026-11-27. This is not a production hosting or vendor procurement commitment. Technology versions should be selected and pinned based on supported releases and security maintenance at deployment time.

| Area | Recommendation | Status | Rationale and validation |
| --- | --- | --- | --- |
| Architecture | Modular monolith | Approved | Lowest operational complexity while preserving domain boundaries; split only for a measured need. |
| Patient/staff web | Next.js, React, TypeScript | Approved | Shared accessible responsive web delivery for kiosks, tablets, and staff dashboards; typed contracts and mature ecosystem. |
| Backend | Python 3 + FastAPI + Pydantic + SQLAlchemy/Alembic | Approved | Strong API validation, OpenAPI generation, and Python ecosystem for retrieval/AI integrations; keep domain logic out of prompt code. |
| Primary database | PostgreSQL | Approved | Relational constraints and transactions fit appointments/queues; mature backup, migration, and hospital-scoping options. |
| Vector retrieval | `pgvector` plus PostgreSQL text search | Approved when needed | Keeps MVP retrieval simple and hospital metadata close to source; add only after evaluating multilingual retrieval quality and index needs. |
| Authentication | Authlib OIDC authorization-code client; provider-neutral | Implementation selected; provider undecided | Avoid custom password/auth system; staff accounts are provisioned by issuer/subject. Select hosted vs self-managed provider after pilot deployment, SSO, residency, and cost review. |
| Staff authorization | Server-side role and membership checks | Required | Client-side UI hiding is not authorization; every action is checked against tenant and resource. |
| Speech | Provider adapter; Azure Speech candidate | Candidate, benchmark required | Current Microsoft language support documentation lists `gu-IN`, `hi-IN`, and `en-IN` for speech-to-text and text-to-speech. Validate voice choices, regional endpoints, latency, cost, data processing, and real-user quality before commitment. |
| LLM | Provider adapter; structured tool/intention output only | Provider undecided | Allows evaluation and replacement; no provider receives real patient data without approved terms and data-flow review. |
| Jobs | Redis-backed worker | Proposed | Durable/retryable reminders and provider callbacks are separate from request lifetimes; Redis is not authoritative business storage. |
| Realtime | Polling initially; SSE if queue freshness needs it | Proposed | Simpler than WebSockets for mostly one-way updates; measure user experience before adding complexity. |
| Indoor maps | SVG/JSON floor plan plus graph routing | Proposed | Fits one manually configured floor and touch-selected origin; no hardware positioning dependency. |
| Local environment | Native PostgreSQL for this stage; containerization deferred | Current development constraint | Docker is not required or modified for staff identity work. Keep containerization as a separate future infrastructure stage; use a dedicated `_test` PostgreSQL database for opt-in integration tests. |
| Production hosting | Managed containers, database, object storage, secret manager in an approved India region | Undecided | Select only after region availability, contractual data handling, support access, backup placement, and hospital requirements are verified. |
| Interoperability | Internal domain model + future FHIR/ABDM adapter | Direction | Avoid hard-wiring partner-specific schemas; verify current official profiles and partner workflow before implementing. |
| Monitoring | Structured logs, metrics, tracing with privacy filters | Proposed | Supports operational diagnosis without collecting voice content or unnecessary identifiers. |

## Speech evidence and decision gate

Microsoft Learn's [Azure Speech language support documentation](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support) (accessed 2026-11-27) lists Gujarati (`gu-IN`), Hindi (`hi-IN`), and English India (`en-IN`) in the current speech-to-text and text-to-speech locale tables. The documentation also warns that support varies by feature. This is a feasibility signal only, not an endorsement or assurance of availability in a particular cloud region or suitability for hospital use.

Before selecting the pilot speech service, run a consented, non-clinical benchmark with speakers across target languages and realistic kiosk noise. Record per-language recognition/task completion, corrections, latency, cost, failure fallback, locale/voice availability in the chosen region, retention, and contractual data terms. Keep the provider behind an interface so a second service can be evaluated without rewriting workflows.

## Alternatives considered

- **Microservices:** Rejected for the first release because the workflows and team are not yet proven; adds network, deployment, and transaction complexity.
- **NoSQL as primary store:** Rejected because unique slot reservation, queue state, tenant relationships, and transactional integrity are core requirements.
- **Separate vector database:** Deferred; PostgreSQL with an extension is adequate until retrieval scale/evaluation justifies a separate service.
- **Browser-only speech APIs:** Not the default because browser/device and locale support vary. May be used as an optional experiment, never as the only voice path.
- **Model-generated SQL or unrestricted tools:** Rejected due to authorization, data integrity, and safety risk.
- **Production hospital integration in prototype:** Deferred until a partner, interface contract, data permissions, and fallback procedures are agreed.

## Revisit triggers

Revisit decisions when there is measured load, multiple engineering teams, a hospital SSO/HIS requirement, a validated need for separate data residency, speech quality failing pilot thresholds, retrieval indexes exceeding operational limits, or a contractual requirement that changes the hosting/provider choices.
