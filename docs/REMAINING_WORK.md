# VoiceCare — Remaining Work & Readiness Tracker

This document summarizes what is **already implemented and verified** versus what **still remains** across [DEVELOPMENT_ROADMAP.md](./DEVELOPMENT_ROADMAP.md), [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md), [PILOT_READINESS_CHECKLIST.md](./PILOT_READINESS_CHECKLIST.md), and [MASTER_PROJECT_PLAN.md](./MASTER_PROJECT_PLAN.md).

---

## Already Completed (Verified in Codebase)
- **Database & Neon PostgreSQL:** Schema migrations up to `b2f7d4a8c103`, Neon `production` and `voicecare_test` branches, 9 departments, 16 demo doctors with room locations and upcoming appointment slots.
- **Voice-Only Multilingual Booking (`en-IN`, `hi-IN`, `gu-IN`):** 17-step conversational booking, real doctor/slot lookup, atomic slot claiming, patient & appointment creation, and unique sequential queue token (`A-101`, `A-102`, ...).
- **AI Doctor Room Finder & Map Navigation:** Multilingual room lookup (`GET /api/v1/doctors/search`, `GET /api/v1/doctors/{doctor_id}/location`), multi-doctor disambiguation, hospital route calculation, Patient Location Card, and Staff room editor.
- **Real-Time Portals & WebSocket Sync:** Patient Kiosk + Queue Status, Staff Live Queue (`call-next`, status updates, cancellation + slot restoration), Admin Live Metrics (`GET /api/v1/staff/metrics`), Department/Hospital CRUD, and `ws://.../api/v1/ws/queue`.
- **Safety & Speech/RAG Foundation:** Emergency `tel:112` pre-gate, medical-advice refusal, Sarvam STT/TTS + Groq/Gemini LLM adapters, approved-knowledge FTS RAG, and durable `voice_conversation_sessions`.

---

## 1. Remaining Engineering & Technical Items (MVP / Stage 6)

- [ ] **Live OIDC Provider Handshake (Stage 2)**
  - Currently defaults to `AUTH_MODE=development` (`/api/v1/auth/dev-login`).
  - Configure and verify a real OIDC provider (`OIDC_ISSUER`, client credentials, HTTPS session cookies) before any production rollout.
- [ ] **Real-Device Multilingual Voice Benchmark (Stage 5 / Phase 2)**
  - Automated tests validate mocked speech/LLM contracts only.
  - Run consented, non-clinical microphone + speaker tests on real devices in quiet and reception-noise environments for `gu-IN`, `hi-IN`, and `en-IN`, recording WER/corrections, latency, and TTS clarity.
- [ ] **Dense / Hybrid RAG (`pgvector`) Benchmark (Phase 4)**
  - PostgreSQL FTS RAG is implemented and evaluated.
  - Benchmark `pgvector` + multilingual embeddings (`intfloat/multilingual-e5-base` or `BAAI/bge-m3`) vs. FTS on the multilingual eval set, or formally decide to retain FTS-only.
- [ ] **Idempotency-Key Replay for Booking Requests (Stage 4)**
  - Database unique constraint (`uq_appointments_active_slot`) prevents double-booking, but HTTP `Idempotency-Key` replay for retried requests is not implemented.
- [ ] **Production WebSocket & Hosting Configuration (Stage 6)**
  - Configure `NEXT_PUBLIC_WS_BASE_URL` for production WebSocket routing (currently defaults to `ws(s)://<host>:8000/api/v1/ws/queue` in dev) and deploy to target hosting (Vercel + Render + Neon) when authorized.
- [ ] **Sync Legacy Docs**
  - Update older sections of `DEVELOPMENT_ROADMAP.md`, `MASTER_PROJECT_PLAN.md`, and `PILOT_READINESS_CHECKLIST.md` that still describe voice booking, queue, and PostgreSQL integration as deferred.

---

## 2. Remaining External, Security & Operational Pilot Gates

- [ ] **Sarvam AI & Hosted LLM Retention / Legal Sign-Off**
  - Confirm **zero-day / no-retention** on Sarvam Model API before sending any real patient audio.
  - Obtain legal, privacy, and terms sign-off before enabling hosted third-party LLMs (`Groq` / `Gemini`) on real patient-facing traffic.
- [ ] **PostgreSQL Backup & Restore Rehearsal**
  - Run and document a `pg_dump` backup and clean restore to a fresh database, followed by `alembic upgrade head` and health check verification.
- [ ] **Restricted Production Database Role**
  - Separate runtime application DB privileges from schema-owner privileges and restrict `audit_events` to append-only in production.
- [ ] **Emergency & Outage Drills**
  - Rehearse `tel:112` / staffed reception fallback during simulated network loss, `402 VOICE_CREDITS_EXHAUSTED`, and `503` provider/DB outages.
- [ ] **Replace Demo Data with Hospital-Authorized Data**
  - Replace seeded fictional hospital, 16 demo doctors, 1-floor demo map, and demo schedules with verified hospital directory, floor plan, and live schedules.

---

## 3. Post-MVP Future Stages (Stages 7–9)

- [ ] **Stage 7 — Clinical & Department Workflows:** Doctor consultation notes, laboratory, pharmacy, billing, payments, and SMS/WhatsApp notifications (out of MVP scope).
- [ ] **Stage 8 — Interoperability & Multi-Hospital Scale:** ABDM / FHIR adapters, consent flows, and partner certification.
- [ ] **Stage 9 — Commercial Deployment:** SLAs, on-call operations, disaster recovery, and hospital onboarding.
