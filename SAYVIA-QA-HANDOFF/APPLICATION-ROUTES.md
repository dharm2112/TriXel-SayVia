# SAYVIA Application Routes

## Public & Patient Routes
- `/` — Landing page & public AI entry
- `/assistant` — Multilingual voice & text AI assistant (`en-IN`, `hi-IN`, `gu-IN`)
- `/kiosk` — Patient kiosk booking, check-in, and queue status
- `/track` — Private patient tracking, QR receipt, invoice/lab/pharmacy status

## Staff & Clinical Routes (Authenticated + Role/Hospital Scoped)
- `/staff` — Staff sign-in & overview
- `/staff/appointments` & `/staff/appointments/[appointmentId]` — Receptionist scheduling & check-in
- `/staff/patients` & `/staff/patients/[patientId]` — Patient registry & identity reconciliation
- `/staff/doctor`, `/staff/doctor/patients/[patientId]`, `/staff/doctor/consultation/[encounterId]` — Doctor workspace, medical file, dictation, prescriptions
- `/staff/pharmacy` & `/staff/pharmacy/orders/[orderId]` — Pharmacist verification, preparation, dispensing
- `/staff/inventory` & `/staff/inventory/products/[productId]` — Stock, batches, FEFO, procurement, alerts
- `/staff/laboratory` — Lab orders, specimen collection, result entry, reviewer verification, PDF reports
- `/staff/billing` — Invoices, payments, advances, refunds, cashier shifts, ledger
- `/staff/admin` — Hospital administration, staff onboarding, analytics, exports, AI Admin Assistant
