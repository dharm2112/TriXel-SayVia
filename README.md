# VoiceCare

VoiceCare is a multilingual (`en-IN`, `hi-IN`, `gu-IN`), **voice-first** hospital appointment booking and queue management platform for patients and hospital teams in India.

Patients open the kiosk, speak their name, symptoms, and preferences entirely by voice — zero typing required — and receive a printed queue token. Staff manage the live queue, call patients, and add doctors/slots through the admin portal.

**Stack:** Next.js · FastAPI · Neon PostgreSQL · Sarvam STT/TTS · Groq LLM · Gemini fallback

---

## What's New (Voice Booking & Queue — Phases 1–4)

| Feature | Detail |
|---------|--------|
| **Voice-only appointment booking** | 17-step multilingual conversation (en-IN / hi-IN / gu-IN). Patient says name, age, symptoms, mobile — zero typing. |
| **Queue token allocation** | Every booking atomically generates a unique token (`A-101`, `A-102`, …). |
| **Live queue WebSocket** | `ws://…/api/v1/ws/queue` broadcasts every status change. Patient kiosk shows current serving token in real time. |
| **Staff Live Queue Dashboard** | `/staff` → Queue tab: waiting / active / completed columns, Call Next Patient, per-patient status updates. |
| **Doctor & Slot CRUD** | Staff can add doctors (name, specialization, department) and appointment slots directly from the portal. |
| **Neon PostgreSQL integration** | Production branch (`br-empty-lake-be5v971l`) migrated to Alembic revision `a8c4e1f9b201`. |

### Voice Booking Flow (Patient)

1. Open `http://localhost:3000` and check the consent checkbox — the AI greets you automatically.
2. Say **"I want to book an appointment"** (or the equivalent in Hindi/Gujarati).
3. The AI asks for your symptoms, name, age, and mobile number — answer by speaking.
4. It lists available doctors from the database; say the doctor's name or number to select.
5. It reads available slots; say your preferred date/time.
6. Confirm by saying **"Yes"** — the appointment and queue token are created in the database.
7. The AI announces: *"Your appointment is confirmed. Your token number is A-101."*
8. Ask **"What is my queue status?"** at any time to hear your position.

---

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

- **Patient Kiosk:** `http://localhost:3000/` — voice-only booking, language selector, consent gate
- **Queue Status:** `http://localhost:3000/` → "Check queue status" — real-time serving token and wait time
- **Voice/Text Assistant:** `http://localhost:3000/assistant`
- **Staff Portal (Dev Login):** `http://localhost:3000/staff`
  - `/staff` → **Live Queue & Check-in** tab — call patients, update status, real-time WebSocket updates
  - `/staff/appointments` → **Appointments** tab — view bookings; **Manage Doctors & Slots** panel for CRUD
  - `/staff/patients` — patient records

*(Browser requests use the Next.js same-origin runtime proxy at `/api/v1/[...path]` and `/api/navigation/route`, which forwards to `API_BASE_URL`.)*

### 4. Run Tests & Production Build
```powershell
# Backend (103 tests when POSTGRES_TEST_DATABASE_URL set; 100 otherwise)
Set-Location backend
uv run pytest -v

# With Neon test branch PG integration tests:
$env:POSTGRES_TEST_DATABASE_URL = "postgresql+psycopg://<user>:<pass>@<host>/voicecare_test?sslmode=require"
uv run pytest -v   # 103 passed, 0 skipped

# Frontend
Set-Location frontend
npm test            # 57 passed
npm run lint        # 0 errors
npx tsc --noEmit    # PASS
npm run build       # PASS
```

---

## Project status

**Voice booking and queue management are fully implemented (Phases 1–4).** Patients can complete the entire appointment booking flow by voice in English, Hindi, and Gujarati. Queue tokens are assigned atomically. The staff portal shows the live queue in real time via WebSocket.

Remaining production gaps: live OIDC configuration (dev-only login is the current default), `NEXT_PUBLIC_WS_BASE_URL` env var for production WebSocket routing (defaults to `ws://localhost:8000` in dev), and auto-seed of appointment slots (currently requires staff to add slots through the portal before the first voice booking).

The prototype uses a seeded demo hospital, departments, and doctors. It is not for clinical use; use fictional patient data only during development and testing.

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
