# VoiceCare Phase 6: Pilot Readiness & Verification Checklist

This checklist governs operational, security, and privacy readiness before any live pilot or real-user exposure. Automated tests cover code invariants; external vendor, legal, and hardware checks below must be executed and signed off by the accountable owners.

## 1. Automated Verification Gates (Implemented)

- [x] **Unit & Contract Suite:** `cd backend; uv run pytest` passes across voice sessions, Sarvam mocked contracts, knowledge lifecycle, FTS RAG evaluation, structured `AssistantDecision` orchestration, and Phase 6 readiness drills.
- [x] **Schema & Migrations:** Alembic head `f5b20d4a8c31` chains cleanly from `0001` through voice sessions and knowledge documents/chunks.
- [ ] **PostgreSQL Integration Suite:** Run opt-in PostgreSQL verification against a disposable local `voicecare_test` database:
  ```powershell
  $env:POSTGRES_TEST_DATABASE_URL="postgresql+psycopg://postgres:<password>@localhost:5432/voicecare_test"
  cd backend; uv run pytest tests/test_postgres_integration.py
  ```

## 2. External Provider & Privacy Gates

- [ ] **Sarvam AI Account & Retention:**
  - Verify `SARVAM_API_KEY` is configured backend-only (never in `frontend/` or `NEXT_PUBLIC_*`).
  - Confirm Sarvam Model API data retention is set to **zero-day / no-retention** by the workspace Owner before sending any real microphone audio.
  - Monitor signup credit consumption (`402 VOICE_CREDITS_EXHAUSTED` fallback verified).
- [ ] **Real-Device Multilingual Benchmark:**
  - Run consented, non-clinical tests on target phones/tablets in quiet and reception-noise environments for `gu-IN`, `hi-IN`, and `en-IN`.
  - Record STT correction rate, end-to-end latency, and TTS speaker intelligibility.
- [ ] **Local vs. Hosted LLM Decision:**
  - If enabling `LLM_PROVIDER=ollama` (`qwen3:4b`), verify local hardware latency/memory on synthetic data.
  - Do **not** enable any hosted third-party LLM for patient-facing traffic without separate legal, retention, and terms sign-off.

## 3. Infrastructure, Backup & Operational Drills

- [ ] **PostgreSQL Backup & Restore Rehearsal:** Demonstrate `pg_dump` and clean restore to a fresh database, followed by `alembic upgrade head` and health check verification.
- [ ] **Restricted Database Role:** Separate runtime application DB privileges from schema ownership and restrict `audit_events` to append-only in production.
- [ ] **Emergency & Outage Drill:** Rehearse `tel:112` / staffed-desk routing during simulated network loss, `402` credit exhaustion, and `503` provider/DB outages. Confirm no staff-notified claim is made until a hospital-owned alert channel with delivery acknowledgement is implemented.
