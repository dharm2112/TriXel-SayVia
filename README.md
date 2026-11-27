# VoiceCare

VoiceCare is a proposed multilingual, voice-first hospital assistance and operations platform for patients and hospital teams in India. It is designed to make routine hospital information and workflows easier to access while keeping staff in control of clinical and consequential decisions.

## Project status

Phase 1 foundation is implemented and locally validated against SQLite for migration, seed, API, and rendered frontend behavior. PostgreSQL/Compose runtime verification remains pending because Docker is not installed in the current environment. The prototype uses fictional data only and is not for clinical use. No real patient records, hospital integration, or voice AI are included.

## Proposed first release

- Gujarati, Hindi, and English patient kiosk experience with voice, touch, transcript confirmation, and human-help fallback.
- Verified hospital FAQ and facility information.
- Doctor discovery, transactional appointment booking, reception check-in, and walk-in queue.
- One manually configured indoor map.
- Staff authentication, role/tenant checks, and audit events.
- A separate emergency human-help path; no AI diagnosis or triage.

## Proposed technology direction

Next.js/React/TypeScript frontend, Python/FastAPI modular API, PostgreSQL with optional `pgvector`, Redis-backed background worker, OIDC identity, and Docker-based local development. Speech and LLM integrations remain provider-adapted; Azure Speech is a candidate pending real-user, region, privacy, and cost validation. See [technology decisions](./docs/TECHNOLOGY_DECISIONS.md).

## Planning documents

- [Project overview](./docs/PROJECT_OVERVIEW.md)
- [Product requirements](./docs/PRODUCT_REQUIREMENTS.md)
- [System architecture](./docs/SYSTEM_ARCHITECTURE.md)
- [Database design](./docs/DATABASE_DESIGN.md)
- [API design](./docs/API_DESIGN.md)
- [Development roadmap](./docs/DEVELOPMENT_ROADMAP.md)
- [Security and safety](./docs/SECURITY_AND_SAFETY.md)
- [Technology decisions](./docs/TECHNOLOGY_DECISIONS.md)

## Local development

Requirements: Docker Desktop with Compose, Node.js 24+, and Python 3.12+. The local stack runs through Docker Compose. Create a local environment file from the template, replace its database placeholders with local-only values, then start the services:

```powershell
Copy-Item .env.example .env
# Edit .env and replace POSTGRES_USER, POSTGRES_PASSWORD, and DATABASE_URL placeholders.
docker compose up --build
```

The frontend is at `http://localhost:3000`; the API is at `http://localhost:8000`; interactive API documentation is at `http://localhost:8000/docs`. On first startup, the API applies Alembic migrations and inserts fictional hospital seed data. Do not commit `.env`.

Install the backend test dependencies and run the backend tests:

```powershell
Set-Location backend
python -m pip install uv
uv sync --locked --extra dev
uv run pytest
```

Install frontend dependencies and run frontend checks:

```powershell
Set-Location frontend
npm ci
npm test
npm run lint
npm run build
```

## Next step

Complete and verify the Phase 1 repository foundation, including PostgreSQL-backed migration/seed execution and frontend-to-API display. Then review the tested results before beginning the next roadmap phase. Do not start voice AI until that review.

Do not add real patient data, clinical records, payment processing, or live hospital integrations until the applicable product, security, privacy, legal, vendor, and hospital approval gates are complete.
