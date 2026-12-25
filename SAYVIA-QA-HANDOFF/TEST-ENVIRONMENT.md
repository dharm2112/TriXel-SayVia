# SAYVIA Test Environment

- **Backend**: Python 3.12+, FastAPI, SQLAlchemy 2.x, Alembic (`u0k7g5h4d132` head), Uvicorn
- **Frontend**: Next.js 16.4.6 (Turbopack), React 19, TypeScript, Tailwind CSS, Vitest, Playwright
- **Database**: Disposable PostgreSQL 17 (`voicecare_test`) — NEVER run QA or destructive tests against production Neon
- **External Providers (Local QA Mode)**:
  - `LLM_PROVIDER=deterministic` (zero external cost; optional `gemini` / `groq` in staging)
  - `SPEECH_PROVIDER=sarvam` (optional live key; mocked in automated CI)
  - `EMAIL_PROVIDER=local` (`LocalMemoryEmailProvider`; optional `resend` in staging)
  - `PAYMENT_PROVIDER=fake_local`, `PAYMENT_MODE=test` (blocked in `APP_ENV=production`)
- **Required Local Env Vars**:
  - `DATABASE_URL=postgresql+psycopg://sayvia_qa:SayViaQaPass123!@127.0.0.1:55441/voicecare_test`
  - `APP_ENV=development`
  - `SESSION_COOKIE_SECURE=false`
  - `NEXT_PUBLIC_WS_BASE_URL=ws://127.0.0.1:8011`
