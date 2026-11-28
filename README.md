# VoiceCare

VoiceCare is a proposed multilingual, voice-first hospital assistance and operations platform for patients and hospital teams in India. It is designed to make routine hospital information and workflows easier to access while keeping staff in control of clinical and consequential decisions.

## Project status

The prototype serves fictional hospital, department, and doctor information, computes routes from a configured one-floor demo map, and includes staff identity/RBAC, hospital-scoped patient registration/search/profile updates, and appointment booking/cancellation/status workflows. Appointment slots are explicitly fictional demo schedules. The initial patient voice slice is available at `/assistant`: it supports typed questions and an optional Azure Speech recording/synthesis adapter, with deterministic answers from configured hospital and directory data. Patient and appointment actions are deliberately not available from this public assistant. The Azure provider requires local configuration; real microphone, voice quality, regional availability, and Gujarati/Hindi/Indian-English recognition have not been verified. Emergency help offers a `tel:112` action and directions to reception, but does not notify hospital staff. Backend tests use SQLite; PostgreSQL is not installed or running in the current environment, so PostgreSQL migrations and integration tests remain pending. Docker was not installed or changed. A live OIDC provider handshake is pending. Use fictional patient data only; the prototype is not for clinical use.

## Product direction

- Gujarati, Hindi, and English patient kiosk experience with voice, touch, transcript confirmation, and human-help fallback.
- Verified hospital FAQ and facility information.
- Doctor discovery, transactional appointment booking, reception check-in, and walk-in queue.
- One manually configured indoor map.
- Staff authentication, role/tenant checks, and audit events.
- A separate emergency human-help path; no AI diagnosis or triage.

## Technology direction

Next.js/React/TypeScript frontend, Python/FastAPI modular API, PostgreSQL with optional `pgvector`, and OIDC identity. Use native PostgreSQL; containerization remains a separate future infrastructure task. Azure Speech is selected for the initial prototype adapter, subject to real-user, region, privacy, and cost evaluation. Conversation understanding is currently deterministic and allow-listed; no LLM or RAG provider is configured. See [technology decisions](./docs/TECHNOLOGY_DECISIONS.md).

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

### Install native PostgreSQL on Windows

PostgreSQL is not currently installed or running on the machine used for this verification. Install it interactively from the [official PostgreSQL Windows download page](https://www.postgresql.org/download/windows/). Select the PostgreSQL Server and Command Line Tools, choose port `5432` unless it is already in use, and set a local administrator password. Do not use Docker or overwrite an existing PostgreSQL data directory.

After installation, open a new PowerShell window (or the installed SQL Shell) and verify the service and command-line tools:

```powershell
Get-Service *postgres*
psql --version
pg_isready -h localhost -p 5432
```

If the service exists but is stopped, start the exact service name shown by `Get-Service` from an elevated PowerShell. Do not reinstall PostgreSQL or remove existing data to resolve a service issue.

### Configure the development and test databases

In PowerShell, connect to the local PostgreSQL server as an administrator:

```powershell
psql -U postgres -h localhost -p 5432
```

Create a dedicated local development role, development database, and disposable integration-test database. Replace the example password with a local-only value. These are one-time commands; if a role or database already exists, inspect it rather than dropping or overwriting it.

```sql
CREATE ROLE voicecare_dev LOGIN PASSWORD 'replace-with-local-password';
CREATE DATABASE voicecare OWNER voicecare_dev;
CREATE DATABASE voicecare_test OWNER voicecare_dev;
\q
```

Create `.env` from the template and set `DATABASE_URL` to use the development database and the password created above. The backend reads its connection from `DATABASE_URL`; keep credentials local and URL-encode reserved characters in the password. Also replace `SESSION_SECRET` with a random value of at least 32 characters. For example, generate one with:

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
uv run alembic current
uv run alembic check
uv run python -m app.seed
uv run uvicorn app.main:app --reload
```

Migrations create the schema; `alembic current` should report the latest revision and `alembic check` should report no pending model changes. The seed command inserts fictional hospital, department, doctor, and map data and can be rerun to refresh those demo records. The API is at `http://localhost:8000`, interactive documentation is at `http://localhost:8000/docs`, and the health check is `http://localhost:8000/api/v1/health`.

### Start the frontend

In a second PowerShell terminal from the repository root:

```powershell
Set-Location frontend
npm ci
$env:API_BASE_URL = "http://localhost:8000"
npm run dev
```

Open `http://localhost:3000` for the public fictional directory/navigation experience, `http://localhost:3000/staff` for the staff portal, or the patient and appointment workflows at `/staff/patients` and `/staff/appointments` after staff sign-in. Set `NEXT_PUBLIC_API_BASE_URL` as well as `API_BASE_URL` so client-side staff pages can reach the backend:

```powershell
$env:NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000"
```

In the local development setup, enable development staff authentication only through the backend `.env` settings described above. Patient registration and appointment schedules are prototype-only and must use fictional data.

Open `http://localhost:3000/assistant` for the patient-facing voice/text directory assistant. Text questions work without Azure Speech credentials. To enable microphone transcription and spoken responses, configure these values in the local root `.env` and restart the backend:

```text
AZURE_SPEECH_KEY=<your local Azure Speech resource key>
AZURE_SPEECH_ENDPOINT=https://<your-resource-name>.cognitiveservices.azure.com
```

Do not place these values in `NEXT_PUBLIC_*` variables, frontend code, or commits. The browser sends a short WAV recording to the backend; the backend calls Azure Speech and does not persist the audio or transcript. Azure Speech processes audio and spoken response text. Provider retention, regional availability, contractual terms, and voice quality have not been reviewed for production. The user must acknowledge the microphone notice before recording. Use non-sensitive test phrases only.

The assistant currently answers configured hospital hours, address/contact details, department listings, and doctor directory questions. It does not provide appointment availability, patient lookup/registration, bookings, cancellations, FAQs, or medical advice. Requests to change patient/appointment records are referred to reception and make no database changes. Emergency instructions provide a direct `tel:112` option and advise going to reception; they do not dispatch or alert hospital staff.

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

### Manual voice check

1. Configure a test Azure Speech resource and the two backend environment variables above. Confirm the resource endpoint/region supports the required Speech features and voices.
2. Start the backend and frontend and visit `/assistant` over `localhost` or HTTPS.
3. Use only a consented, non-sensitive phrase such as asking for hospital hours. Test Gujarati (`gu-IN`), Hindi (`hi-IN`), and Indian English (`en-IN`) separately.
4. Verify the transcript appears for correction before submission, the response matches configured database data, and play/mute/replay controls work. Deny microphone permission and verify text input remains usable.
5. Test an emergency phrase and verify the visible human-help message and `tel:112` link appear without waiting on directory data.

Mocked tests validate adapter contracts, not actual recognition, language quality, microphone permissions, or playback. Before claiming language quality, run a consented benchmark with multiple speakers and realistic noise; record transcript corrections, task completion, latency, failures, and provider/region details. Do not speak real patient names, contact details, or medical information.

The PostgreSQL integration test is opt-in. It downgrades and recreates the schema, so it only accepts a local loopback connection to the separately created `voicecare_test` database—not the development database or any database with data to preserve. Create this database once using the SQL above, then run:

```powershell
Set-Location backend
$env:POSTGRES_TEST_DATABASE_URL = "postgresql+psycopg://voicecare_dev:replace-with-local-password@localhost:5432/voicecare_test"
uv run pytest tests/test_postgres_integration.py
```

Never point the integration-test URL at a development or production database. PostgreSQL verification remains pending until migrations, model consistency, seeding, and the PostgreSQL integration test are run against a local PostgreSQL server. Current PostgreSQL integration coverage is a migration/seed/directory/staff-login smoke test; the broader permission, patient/appointment, and tenant-isolation suite currently runs against SQLite and still needs PostgreSQL execution. Booking uniqueness is database-enforced for active appointments, but a repeated booking request returns a slot conflict; idempotency-key replay is not implemented.

## Next step

Next: configure Azure Speech locally and run the documented manual quality check for all three selected locales. Then design and review a patient identity/consent model before considering any voice-based patient or appointment transactions. Separately complete native PostgreSQL migration/integration verification and the OIDC provider handshake. Keep Docker/containerization out of this stage.

Do not add real patient data, clinical records, payment processing, or live hospital integrations until the applicable product, security, privacy, legal, vendor, and hospital approval gates are complete.
