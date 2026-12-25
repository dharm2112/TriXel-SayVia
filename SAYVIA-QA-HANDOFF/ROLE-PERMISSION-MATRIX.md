# SAYVIA Role-Permission Matrix

Authoritative server-side definitions live in `backend/app/auth/permissions.py` (`StaffRole` and `ROLE_PERMISSIONS`).

- **Hospital Isolation**: Every staff API requires active `HospitalMembership` for `X-Hospital-ID`.
- **Key Roles**:
  - `hospital_owner` / `hospital_admin`: Full hospital administration, analytics, settings, staff onboarding, exports (does NOT bypass pharmacist-only dispensing or doctor-patient clinical relationship checks).
  - `doctor`: Clinical consultations, medical files (only for assigned/covered patients), dictation, prescription approval, lab ordering.
  - `pharmacist`: Pharmacy worklist, patient verification, preparation, dispensing, inventory reservation/handover.
  - `inventory_manager`: Catalog mapping, batches, goods receipts, stock adjustments, transfers, recalls, POs.
  - `laboratory_staff` / `laboratory_reviewer` / `laboratory_manager`: Lab worklist, specimen collection, result entry, independent report review/release/amendment.
  - `cashier` / `billing_manager` / `accountant`: Invoices, payments, advances, refunds, cashier shifts, reconciliation.
  - `receptionist`: Appointments, slots, check-in, patient registration/reconciliation, queue management.
  - `patient` (tracking session): Scoped strictly to authorized visit (`appointment_id`, `patient_id`).
  - `public`: Hospital info, directory, slot discovery, booking initiation only.
