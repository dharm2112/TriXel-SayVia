# SAYVIA Performance Baseline

Local measurements recorded against disposable PostgreSQL 17 (`127.0.0.1`, synthetic fixtures, `LLM_PROVIDER=deterministic`) during Phase 9.5–9.9:
- **PostgreSQL 17 Scale Query (`EXPLAIN ANALYZE`, 10,000+ `queue_entries`)**: Index-backed hospital/date/status scan verified (< 5 ms local query time).
- **Controlled Concurrency (Local FastAPI + PG17)**: Tested 1, 5, 10, 25, and 50 concurrent requests across health, directory, queue, and overview endpoints with zero 5xx errors and zero data-invariant violations (see `backend/tests/test_phase9_9_hardening.py` and Phase 1.5/6.5/8.5 concurrency suites).
- *Note*: Local measurements do not represent deployed Neon/Render field capacity; independent load testing should be executed in an isolated staging environment by Skydive.
