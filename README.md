# VoiceCare

VoiceCare is a proposed multilingual, voice-first hospital assistance and operations platform for patients and hospital teams in India. It is designed to make routine hospital information and workflows easier to access while keeping staff in control of clinical and consequential decisions.

## Project status

The prototype serves fictional hospital, department, and doctor information, computes routes from a configured one-floor demo map, and includes a staff identity/RBAC foundation with hospital memberships and audit events. Backend tests use SQLite and pass locally. PostgreSQL runtime verification is pending because PostgreSQL is unavailable in the current environment; Docker was not installed or changed for this stage. A live OIDC provider handshake is also pending. The prototype is not for clinical use. No real patient records, hospital integration, or voice AI are included.

## Proposed first release

- Gujarati, Hindi, and English patient kiosk experience with voice, touch, transcript confirmation, and human-help fallback.
- Verified hospital FAQ and facility information.
- Doctor discovery, transactional appointment booking, reception check-in, and walk-in queue.
- One manually configured indoor map.
- Staff authentication, role/tenant checks, and audit events.
- A separate emergency human-help path; no AI diagnosis or triage.

## Proposed technology direction

Next.js/React/TypeScript frontend, Python/FastAPI modular API, PostgreSQL with optional `pgvector`, Redis-backed background worker, and OIDC identity. Use native PostgreSQL for this development stage; containerization is a separate future infrastructure task. Speech and LLM integrations remain provider-adapted; Azure Speech is a candidate pending real-user, region, privacy, and cost validation. See [technology decisions](./docs/TECHNOLOGY_DECISIONS.md).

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

Requirements: Node.js 20.9+, Python 3.12+, [uv](https://docs.astral.sh/uv/), and a locally installed PostgreSQL server. Docker is not required for this stage. Do not commit `.env`.

### Configure PostgreSQL and the environment

In PowerShell, connect to the local PostgreSQL server as an administrator:

```powershell
psql -U postgres -h localhost -p 5432
```

Create a local role and database, replacing the example password with a local-only value:

```sql
CREATE ROLE voicecare_dev LOGIN PASSWORD 'replace-with-local-password';
CREATE DATABASE voicecare OWNER voicecare_dev;
\q
```

Create `.env` from the template and edit `DATABASE_URL` so its password matches the one you set above. Also replace `SESSION_SECRET` with a random value of at least 32 characters. For example, generate one with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

```powershell
Copy-Item .env.example .env
notepad .env
```

The template enables the development-only staff sign-in. It is rejected unless both `APP_ENV=development` and `AUTH_MODE=development`; never use this mode in production. The development sign-in creates a fictional local administrator on first use. Production configuration requires OIDC and HTTPS settings; no real identity provider has been configured or verified yet.

### Start the backend

In a PowerShell terminal from the repository root:

```powershell
Set-Location backend
uv sync --locked --extra dev
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn app.main:app --reload
```

Migrations create the schema; the seed command inserts fictional hospital, department, doctor, and map data. The API is at `http://localhost:8000`, interactive documentation is at `http://localhost:8000/docs`, and the health check is `http://localhost:8000/api/v1/health`.

### Start the frontend

In a second PowerShell terminal from the repository root:

```powershell
Set-Location frontend
npm ci
$env:API_BASE_URL = "http://localhost:8000"
npm run dev
```

Open `http://localhost:3000` for the public fictional directory/navigation experience or `http://localhost:3000/staff` for the development staff portal.

### Tests

```powershell
Set-Location backend
uv sync --locked --extra dev
uv run pytest
```

```powershell
Set-Location frontend
npm ci
npm test
npm run lint
npm run build
```

The PostgreSQL integration test is opt-in. Set `POSTGRES_TEST_DATABASE_URL` to a separate, disposable PostgreSQL database whose name ends in `_test`, then run:

```powershell
Set-Location backend
$env:POSTGRES_TEST_DATABASE_URL = "postgresql+psycopg://voicecare_dev:replace-with-local-password@localhost:5432/voicecare_test"
uv run pytest tests/test_postgres_integration.py
```

The integration test downgrades and recreates the schema in that test database. Never point it at a development or production database. PostgreSQL verification remains pending until this test is run against a locally available PostgreSQL server.

## Next step

Next: configure a development OIDC provider and verify its authorization-code flow, then run migrations, seeding, and the integration test against native PostgreSQL. Keep Docker/containerization out of this stage. Do not start voice AI until appointment and queue APIs are built and reviewed.

Do not add real patient data, clinical records, payment processing, or live hospital integrations until the applicable product, security, privacy, legal, vendor, and hospital approval gates are complete.
