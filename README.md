# SayVia

> **Your voice. Your way to care.**

**SayVia** is a multilingual (`en-IN`, `hi-IN`, `gu-IN`) hospital-focused digital healthcare platform built around human voice, clarity, and connected care. Patients can navigate the landing experience, use the full-screen Patient Kiosk to book appointments entirely by voice, track live queue tokens in real time, and locate hospital departments and doctor rooms. Clinical and administrative staff manage queues, patients, doctors, slots, and hospital memberships through a secure, multi-tenant Staff Workspace.

**Stack:** Next.js 16 · React 19 · Tailwind CSS v4 · GSAP · FastAPI · SQLAlchemy · Alembic · Neon PostgreSQL · Sarvam AI (STT/TTS) · Groq & Gemini (LLM)

---

## Key Capabilities

| Area | Details |
|------|---------|
| **SayVia Landing Experience (`/`)** | Editorial healthcare landing page featuring an asymmetric hero, clinical photography, qualitative trust pillars, service directory, patient journey steps, and direct routing to `/kiosk`, `/assistant`, and `/staff`. |
| **Interactive Patient Kiosk (`/kiosk`)** | Full-screen kiosk supporting 17-step voice appointment booking (`en-IN` / `hi-IN` / `gu-IN`), atomic queue token generation (`A-101`, `A-102`, …), live WebSocket queue updates, doctor directory, indoor wayfinding, FAQs, and emergency `112` guidance. |
| **Voice & Text Assistant (`/assistant`)** | Standalone accessible voice/text directory assistant with consent-gated microphone recording, transcript confirmation, and audio playback. |
| **Staff Workspace (`/staff`)** | Role-based, hospital-isolated portal (`hospital_admin`, `receptionist`, `doctor`, `laboratory_staff`, `pharmacist`, `emergency_staff`) with live queue management, doctor/slot CRUD, patient records, knowledge base management, and staff membership administration. |
| **Native Authentication & Security** | Email/password authentication with **Argon2id** hashing, one-time initial `hospital_admin` bootstrap, server-managed `StaffSession` cookies (`HttpOnly`), `X-CSRF-Token` validation, login rate limiting, password-change session revocation, and `AuditEvent` logging. |

Demo link :- https://trixel-sayvia.vercel.app/
---

## Application Routes

### Frontend (Next.js App Router)
- `/` — SayVia editorial landing page
- `/kiosk` — Full-screen Interactive Patient Kiosk (supports browser history back/forward navigation across sub-screens)
- `/assistant` — Standalone Voice & Text Assistant
- `/staff` — Staff Workspace (sign-in, overview, queue, knowledge base, memberships, settings)
- `/staff/patients` & `/staff/patients/[patientId]` — Patient registry & detail workflows
- `/staff/appointments` & `/staff/appointments/[appointmentId]` — Appointment & slot management workflows
- `/api/v1/[...path]` — Same-origin server-side runtime proxy forwarding cookies and `X-CSRF-Token` / `X-Hospital-ID` headers to `API_BASE_URL`

### Backend (FastAPI `/api/v1`)
- `GET /api/v1/health/live`, `GET /api/v1/health/ready` — Liveness and PostgreSQL readiness checks
- `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `POST /api/v1/auth/password/change` — Native staff authentication & session management
- `GET/POST/PATCH /api/v1/staff/*` — Hospital-isolated staff dashboard, memberships, patients, doctors, slots, appointments, queue, and knowledge base
- `POST /api/v1/voice/*` — Speech transcription, synthesis, conversational turn handling, and voice booking
- `WS /api/v1/ws/queue` — Real-time hospital-scoped queue status broadcasts

---

## Repository Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── api/routes/      # FastAPI routers (auth, staff, voice, queue, directory, health, etc.)
│   │   ├── auth/            # Argon2id passwords, sessions, CSRF/RBAC dependencies, one-time bootstrap
│   │   ├── models/          # SQLAlchemy ORM models (hospitals, identity, patients, queue, voice, knowledge)
│   │   ├── services/        # Speech/LLM adapters, rate limiter, audit logging, WebSocket manager
│   │   ├── config.py        # Pydantic Settings (database URL normalization, production validation)
│   │   ├── main.py          # FastAPI entrypoint & CORS middleware
│   │   └── seed.py          # Fictional demo hospital, departments, doctors, and navigation seeder
│   ├── migrations/          # Alembic migrations (latest head: g6c31e5b9d42)
│   ├── tests/               # Pytest suite
│   ├── pyproject.toml
│   └── uv.lock
├── frontend/
│   ├── public/images/       # Clinical & editorial photography + brand logo asset
│   ├── src/
│   │   ├── app/             # Next.js App Router pages (/, /kiosk, /assistant, /staff, /api/v1/[...path])
│   │   ├── components/      # Landing, Kiosk, Staff, Voice, and shared UI primitives
│   │   └── lib/             # API client, i18n (en-IN/hi-IN/gu-IN), design tokens, motion, tests
│   └── package.json
├── docs/                    # Architecture, database, security, API, and roadmap documentation
├── .env.example             # Environment variable template (no secrets)
└── render.yaml              # Render Blueprint for backend deployment
```

---

## Quick Start (Local Development)

### Prerequisites
- **Node.js** `20.9+`
- **Python** `3.12+` and **[uv](https://docs.astral.sh/uv/)**
- **PostgreSQL** `17+` (local PostgreSQL or a Neon branch)

### 1. Configure Environment (`.env`)
Copy `.env.example` to `.env` in the repository root and fill in your local values:

```powershell
Copy-Item .env.example .env
```

Key variables:
- `APP_ENV=development`
- `SESSION_COOKIE_SECURE=false` *(must be `true` in production)*
- `SESSION_SECRET` *(at least 32 random characters; generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`) *
- `DATABASE_URL` and `DATABASE_URL_UNPOOLED` *(PostgreSQL connection strings)*
- Speech & LLM keys (backend-only): `SARVAM_API_KEY`, `GROQ_API_KEY`, `GOOGLE_API_KEY`

> Never commit `.env` or place database/API secrets in `NEXT_PUBLIC_*` variables.

### 2. Run Migrations, Seed Data, Bootstrap Admin, and Start Backend

```powershell
Set-Location backend
uv sync --locked --extra dev
uv run alembic upgrade head
uv run python -m app.seed
uv run python -m app.auth.bootstrap --email admin@sayvia.org --name "Hospital Admin"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- `app.auth.bootstrap` prompts securely for an initial password (minimum 12 characters, including letters and numbers/symbols) and can only run once per hospital when no password-enabled `hospital_admin` exists.
- API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/v1/health/ready`

### 3. Start Frontend

In a second terminal from the repository root:

```powershell
Set-Location frontend
npm ci
$env:API_BASE_URL = "http://127.0.0.1:8000"
npm run dev
```

Open:
- `http://localhost:3000` — SayVia Landing Page
- `http://localhost:3000/kiosk` — Patient Kiosk
- `http://localhost:3000/assistant` — Voice Assistant
- `http://localhost:3000/staff` — Staff Workspace (sign in with the bootstrapped admin email & password)

---

## Production Deployment (Render + Vercel + Neon)

1. **Neon PostgreSQL**:
   - Use the **pooled** Neon connection string (`...-pooler...`, `sslmode=require`) for `DATABASE_URL`.
   - Use the **direct / unpooled** Neon connection string (without `-pooler`, `sslmode=require`) for `DATABASE_URL_UNPOOLED` (used by Alembic).
   - Run `uv run alembic upgrade head` and `uv run python -m app.auth.bootstrap` once against the target database.
2. **Render (Backend)**:
   - Deploy via [render.yaml](file:///d:/ML/voice-Agent/render.yaml) (`rootDir: backend`, single worker `--workers 1` for in-memory rate limiting and WebSocket state, health check `/api/v1/health/ready`).
   - Configure all `sync: false` secrets in the Render Dashboard (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `FRONTEND_ORIGIN`, `STAFF_FRONTEND_URL`, `SARVAM_API_KEY`, `GROQ_API_KEY`, `GOOGLE_API_KEY`).
3. **Vercel (Frontend)**:
   - Set **Root Directory** to `frontend` and **Build Command** to `npm run build`.
   - Set `API_BASE_URL=https://<render-service>.onrender.com` (server-side proxy; leave `NEXT_PUBLIC_API_BASE_URL` unset so auth/CSRF cookies remain same-origin).
   - Set `NEXT_PUBLIC_WS_BASE_URL=wss://<render-service>.onrender.com` for live queue WebSockets.

---

## Testing & Verification

```powershell
# Backend (SQLite unit/API suite; opt-in PostgreSQL integration tests skip unless POSTGRES_TEST_DATABASE_URL is set)
Set-Location backend
uv run pytest -v          # 107 passed, 3 skipped

# Frontend tests & production build
Set-Location frontend
npm test                  # 10 test files, 61 passed
npm run build             # TypeScript + Next.js production build
```

---

## Planning Documentation & Prototype Notice

- [Project overview](./docs/PROJECT_OVERVIEW.md)
- [Product requirements](./docs/PRODUCT_REQUIREMENTS.md)
- [System architecture](./docs/SYSTEM_ARCHITECTURE.md)
- [Database design](./docs/DATABASE_DESIGN.md)
- [API design](./docs/API_DESIGN.md)
- [Development roadmap](./docs/DEVELOPMENT_ROADMAP.md)
- [Security and safety](./docs/SECURITY_AND_SAFETY.md)
- [Technology decisions](./docs/TECHNOLOGY_DECISIONS.md)
- [Master project plan](./docs/MASTER_PROJECT_PLAN.md)

> **Prototype Notice:** SayVia is a demonstration hospital platform using seeded fictional hospital, department, and doctor records. It does not provide medical diagnosis or clinical triage; use fictional patient data only during development and testing.
