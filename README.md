# VoiceCare

VoiceCare is a multilingual (`en-IN`, `hi-IN`, `gu-IN`), voice-first hospital assistance and operations platform for patients and hospital teams in India. It combines a Next.js kiosk & staff portal with a FastAPI backend, Neon/PostgreSQL database, Sarvam STT/TTS, Groq primary LLM, Gemini fallback LLM, and approved-knowledge/website RAG.

## Quick Start: How to Run the Project

### Prerequisites
- **Node.js** `20.9+`
- **Python** `3.12+` and **[uv](https://docs.astral.sh/uv/)**
- **Database:** Neon PostgreSQL (`DATABASE_URL` & `DATABASE_URL_UNPOOLED` via `neon deploy`) or local PostgreSQL `17+`

### 1. Configure Environment (`.env`)
Copy `.env.example` to `.env` in the repository root and configure:
- **Database:** `DATABASE_URL` (pooled Neon URL or local `postgresql+psycopg://...`) and optional `DATABASE_URL_UNPOOLED` (direct Neon URL for Alembic migrations).
- **Local Dev Auth:** `APP_ENV=development`, `AUTH_MODE=development`, `SESSION_COOKIE_SECURE=false`, and a 32+ char `SESSION_SECRET`.
- **AI Providers (backend-only):**
  - `SPEECH_PROVIDER=sarvam`, `SARVAM_API_KEY`, `SARVAM_STT_MODEL=saaras:v4`, `SARVAM_TTS_MODEL=bulbul:v4-flash`, `SARVAM_TTS_SPEAKER=kavya_hi_conversational`
  - `LLM_PROVIDER=groq`, `GROQ_API_KEY`, `GROQ_MODEL=qwen/qwen3.8-27b`
  - `LLM_FALLBACK_PROVIDER=gemini`, `GOOGLE_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash`

*(Never commit `.env` or put provider/database secrets in `NEXT_PUBLIC_*` variables.)*

### 2. Run Migrations, Seed Demo Data, and Start Backend
From the repository root in PowerShell:

```powershell
Set-Location backend
uv sync --locked --extra dev
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- API & Swagger docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/v1/health/ready`

### 3. Start Frontend (Next.js)
In a second PowerShell terminal from the repository root:

```powershell
Set-Location frontend
npm ci
$env:API_BASE_URL = "http://127.0.0.1:8000"
npm run dev
```

- **Patient Kiosk:** `http://localhost:3000/`
- **Voice/Text Assistant:** `http://localhost:3000/assistant`
- **Staff Portal (Dev Login):** `http://localhost:3000/staff` (`/staff/patients`, `/staff/appointments`)

*(Browser requests use the Next.js same-origin runtime proxy at `/api/v1/[...path]` and `/api/navigation/route`, which forwards to `API_BASE_URL`.)*

### 4. Run Tests & Production Build
```powershell
# Backend (98 tests; set POSTGRES_TEST_DATABASE_URL to a disposable voicecare_test DB to include PG integration tests)
Set-Location backend
uv run pytest -v

# Frontend
Set-Location frontend
npm test
npm run lint
npx tsc --noEmit
npm run build
```

---

## Project status

The prototype serves fictional hospital, department, and doctor information, computes routes from a configured one-floor demo map, and includes staff identity/RBAC, hospital-scoped patient workflows, and appointment booking/cancellation/status workflows. Appointment slots are fictional demo schedules. The `/assistant` voice/text slice uses `/api/v1/voice/sessions` and `/api/v1/voice/turns` with deterministic safety pre-gates, approved-knowledge FTS retrieval, optional local Ollama (`qwen3:4b`) structured orchestration, and replaceable backend speech adapters (`AzureSpeechAdapter` default or `SarvamSpeechAdapter` via `SPEECH_PROVIDER`). Unit and mocked-provider tests pass, while real-device Gujarati, Hindi, and Indian English speech-quality evaluation, `pgvector` benchmarking, and live Sarvam/Ollama runs remain pending. Voice patient/appointment transactions are deliberately unavailable. Emergency help offers a `tel:112` action and directions to reception; it does not notify hospital staff. PostgreSQL 17 migrations, seed, model check, and the opt-in PostgreSQL integration test were verified locally for earlier stages; re-running `test_postgres_integration.py` against the latest schema and a live OIDC provider handshake are pending. Use fictional patient data only; the prototype is not for clinical use.

## Product direction

- Gujarati, Hindi, and English patient kiosk experience with voice, touch, transcript confirmation, and human-help fallback.
- Hospital-approved knowledge and FAQs (planned; not yet implemented).
- Doctor discovery, transactional appointment booking, reception check-in, and walk-in queue.
- One manually configured indoor map.
- Staff authentication, role/tenant checks, and audit events.
- A separate emergency human-help path; no AI diagnosis or triage.

## Technology direction

Next.js/React/TypeScript (Tailwind CSS is the target UI styling choice) on Vercel, Python/FastAPI/Pydantic on Render, and PostgreSQL with SQLAlchemy/Alembic. Vercel and Render are the target hosting platforms, subject to verifying current free-plan limits and suitability; no paid services or additional infrastructure are approved for the prototype. Sarvam AI (`SPEECH_PROVIDER=sarvam`) and Azure Speech (`SPEECH_PROVIDER=azure`) are implemented behind replaceable backend-only adapters; FTS knowledge retrieval and optional local Ollama structured orchestration are also implemented in the backend, while `pgvector` evaluation and real-device Sarvam/LLM benchmarking remain pending. See [technology decisions](./docs/TECHNOLOGY_DECISIONS.md).

## Planning documents

- [Project overview](./docs/PROJECT_OVERVIEW.md)
- [Product requirements](./docs/PRODUCT_REQUIREMENTS.md)
- [System architecture](./docs/SYSTEM_ARCHITECTURE.md)
- [Database design](./docs/DATABASE_DESIGN.md)
- [API design](./docs/API_DESIGN.md)
- [Development roadmap](./docs/DEVELOPMENT_ROADMAP.md)
- [Security and safety](./docs/SECURITY_AND_SAFETY.md)
- [Technology decisions](./docs/TECHNOLOGY_DECISIONS.md)
- [Master project plan](./docs/MASTER_PROJECT_PLAN.md)

## Local development

Requirements: Node.js 20.9+, Python 3.12+, [uv](https://docs.astral.sh/uv/), and a locally installed PostgreSQL server. Docker is not required for this stage. Do not commit `.env`.

### Install native PostgreSQL on Windows

The current local development environment has PostgreSQL 17 installed and the project has passed its opt-in PostgreSQL integration test. For a new workstation, install PostgreSQL Server and Command Line Tools from the [official PostgreSQL Windows download page](https://www.postgresql.org/download/windows/). Choose port `5432` unless it is already in use. Do not use Docker or overwrite an existing PostgreSQL data directory.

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

Open `http://localhost:3000` for the public fictional directory/navigation experience, `http://localhost:3000/staff` for the staff portal, or the patient and appointment workflows at `/staff/patients` and `/staff/appointments` after staff sign-in. Ensure `API_BASE_URL` is set (`http://127.0.0.1:8000`) so the Next.js same-origin proxy (`/api/v1/[...path]`) reaches the backend:

```powershell
$env:NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000"
```

In the local development setup, enable development staff authentication only through the backend `.env` settings described above. Patient registration and appointment schedules are prototype-only and must use fictional data.

Open `http://localhost:3000/assistant` for the patient-facing voice/text directory assistant. Text questions work without speech-provider credentials. The existing prototype speech adapter uses Azure Speech and requires these values in the local root `.env`:

```text
AZURE_SPEECH_KEY=<your local Azure Speech resource key>
AZURE_SPEECH_ENDPOINT=https://<your-resource-name>.cognitiveservices.azure.com
```

Do not place these values in `NEXT_PUBLIC_*` variables, frontend code, or commits. The browser sends a short WAV recording to the backend; the backend calls the configured provider and does not persist the audio. The current Azure adapter has not been tested with real microphone recordings or playback. The planned Sarvam adapter is not yet implemented. Before sending audio to any provider, review current terms, data handling, availability, limits, and remaining credits. The user must acknowledge the microphone notice before recording. Use non-sensitive test phrases only.

The assistant currently answers configured hospital hours, address/contact details, department listings, doctor directory questions, and configured demo-map directions. It does not provide appointment availability, patient lookup/registration, bookings, cancellations, RAG-backed FAQs, or medical advice. Requests to change patient/appointment records are referred to reception and make no database changes. Emergency instructions provide a direct `tel:112` option and advise going to reception; they do not dispatch or alert hospital staff.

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

1. For the existing Azure prototype only, configure a test Azure Speech resource and the two backend environment variables above. For the planned Sarvam milestone, wait until the backend adapter is implemented and configure its documented backend-only key; do not put credentials in the frontend.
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

Never point the integration-test URL at a development or production database. PostgreSQL migrations, model consistency check, seed, and the PostgreSQL integration test have been run successfully in the current local environment. The PostgreSQL integration test is a migration/seed/directory/staff-login smoke test; broader permission, patient/appointment, and tenant-isolation tests still primarily run against SQLite. Booking uniqueness is database-enforced for active appointments, but idempotency-key replay is not implemented.

## Next step

Next: implement the replaceable Sarvam STT/TTS adapter and verify its current account limits/credits, then run a consented real-device benchmark for all three selected locales. Keep the assistant read-only while evaluating the conversation/RAG/LLM design and safety contract. Patient identity/consent review must precede any patient or appointment voice transactions. OIDC and unrelated modules are not part of this voice-first milestone. Keep Docker/containerization out of scope.

Do not add real patient data, clinical records, payment processing, or live hospital integrations until the applicable product, security, privacy, legal, vendor, and hospital approval gates are complete.
