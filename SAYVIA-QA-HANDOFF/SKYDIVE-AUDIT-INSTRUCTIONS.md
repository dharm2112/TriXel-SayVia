# Skydive Independent QA Audit Instructions

1. Provision a **disposable** PostgreSQL 17 database (`voicecare_test`) — NEVER point at production Neon.
2. Run `alembic upgrade head` and verify single head `u0k7g5h4d132`.
3. Seed synthetic two-hospital data via `SAYVIA-QA-HANDOFF/seed_qa_handoff.py`.
4. Start backend (`uvicorn`), background worker (`python -m app.worker`), and frontend (`npm run build && npm run start` with `NEXT_PUBLIC_WS_BASE_URL`).
5. Execute `WORKFLOW-TEST-SCENARIOS.md` end-to-end, verify RBAC isolation between Hospital A and Hospital B, verify `GET /api/v1/health/worker`, and run full automated test suites (`pytest`, `test_audio_preprocessing.py` isolated, `vitest`, `tsc`, `eslint`, Playwright E2E).
6. Clean up disposable PG17 cluster after audit completion.
