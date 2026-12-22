"""phase7_billing_domain

Revision ID: q6g3c1d0f798
Revises: p5f2b0c9e687
Create Date: 2026-12-22 20:50:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "q6g3c1d0f798"
down_revision = "p5f2b0c9e687"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.models.billing import (
        BillableCharge,
        BillingAccount,
        BillingSequence,
        CashDrawerMovement,
        CashierShift,
        CreditNote,
        DiscountApproval,
        FinancialLedgerEntry,
        FinancialReconciliation,
        HospitalBillingConfig,
        Invoice,
        InvoiceItem,
        MedicationSellingPrice,
        PatientAdvance,
        Payment,
        PaymentAllocation,
        PaymentAttempt,
        PaymentWebhookEvent,
        Refund,
        ServiceCatalog,
        ServicePrice,
    )

    bind = op.get_bind()
    tables = [
        HospitalBillingConfig.__table__,
        BillingSequence.__table__,
        BillingAccount.__table__,
        ServiceCatalog.__table__,
        ServicePrice.__table__,
        MedicationSellingPrice.__table__,
        BillableCharge.__table__,
        Invoice.__table__,
        InvoiceItem.__table__,
        DiscountApproval.__table__,
        CreditNote.__table__,
        CashierShift.__table__,
        CashDrawerMovement.__table__,
        Payment.__table__,
        PaymentAttempt.__table__,
        PaymentAllocation.__table__,
        PatientAdvance.__table__,
        Refund.__table__,
        FinancialLedgerEntry.__table__,
        PaymentWebhookEvent.__table__,
        FinancialReconciliation.__table__,
    ]
    for tbl in tables:
        tbl.create(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        op.drop_constraint("ck_hospital_memberships_role", "hospital_memberships", type_="check")
        op.create_check_constraint(
            "ck_hospital_memberships_role",
            "hospital_memberships",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'pharmacist', 'inventory_manager', 'cashier', 'billing_manager', 'accountant', 'emergency_staff')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_constraint("ck_hospital_memberships_role", "hospital_memberships", type_="check")
        op.create_check_constraint(
            "ck_hospital_memberships_role",
            "hospital_memberships",
            "role IN ('hospital_admin', 'receptionist', 'doctor', 'laboratory_staff', 'pharmacist', 'inventory_manager', 'emergency_staff')",
        )
    for tbl_name in [
        "billing_reconciliations",
        "billing_webhook_events",
        "billing_ledger_entries",
        "billing_refunds",
        "billing_patient_advances",
        "billing_payment_allocations",
        "billing_payment_attempts",
        "billing_payments",
        "billing_cash_drawer_movements",
        "billing_cashier_shifts",
        "billing_credit_notes",
        "billing_discount_approvals",
        "billing_invoice_items",
        "billing_invoices",
        "billing_charges",
        "billing_medication_prices",
        "billing_service_prices",
        "billing_service_catalog",
        "billing_accounts",
        "billing_sequences",
        "hospital_billing_configs",
    ]:
        op.drop_table(tbl_name)
