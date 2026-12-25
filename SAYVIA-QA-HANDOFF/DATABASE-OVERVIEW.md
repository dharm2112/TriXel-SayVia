# SAYVIA Database Overview

- **Engine**: PostgreSQL 17 (SQLAlchemy 2.x + Alembic)
- **Current Alembic Head**: `u0k7g5h4d132`
- **Multi-Tenant Isolation**: Every clinical, queue, billing, pharmacy, inventory, lab, and admin table carries `hospital_id` with foreign keys and hospital-scoped queries.
- **Key Domains**:
  - `hospitals`, `hospital_settings`, `departments`, `doctors`, `appointment_slots`, `appointments`, `queue_entries`
  - `patients`, `patient_identity_links`, `tracking_credentials`, `notification_outbox`
  - `encounters`, `clinical_notes`, `prescriptions`, `prescription_versions`
  - `pharmacy_orders`, `pharmacy_order_items`, `inventory_products`, `inventory_batches`, `inventory_balances`, `inventory_reservations`, `inventory_movements`
  - `laboratory_orders`, `laboratory_results`, `laboratory_reports`
  - `billing_invoices`, `billing_payments`, `payment_allocations`, `refunds`, `cashier_shifts`, `financial_reconciliations`
  - `staff_users`, `hospital_memberships`, `staff_sessions`, `audit_events`, `administrative_alerts`
