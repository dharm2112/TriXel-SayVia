# SAYVIA API Inventory (Prefix: `/api/v1`)

- **Health**: `GET /health/live`, `GET /health/ready`, `GET /health/worker`
- **Auth & Staff**: `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /staff/ws-ticket`
- **Public & Voice**: `GET /hospital`, `GET /directory/*`, `POST /voice/turn`, `POST /voice/audio`, `POST /voice/tts`, `POST /copilot/turn`
- **Appointments & Queue**: `GET/POST /appointments`, `POST /appointments/{id}/reschedule`, `POST /appointments/{id}/cancel`, `POST /queue/checkin`, `POST /queue/call-next`, `WS /ws/queue`
- **Tracking**: `POST /tracking/session`, `GET /tracking/visit`, `POST /tracking/recover/request`, `POST /tracking/recover/verify`
- **Doctor & Clinical**: `GET/POST /doctor/*`, `POST /clinical/dictation/extract`, `GET/POST /prescriptions/*`
- **Pharmacy & Inventory**: `GET/POST /pharmacy/*`, `GET/POST /inventory/*`
- **Laboratory**: `GET/POST /laboratory/*`
- **Billing**: `GET/POST /billing/*`, `POST /billing/webhooks/razorpay`
- **Administration**: `GET /admin/overview`, `GET/POST /admin/staff`, `GET/POST /admin/settings`, `POST /admin/exports`, `POST /admin/ai`
