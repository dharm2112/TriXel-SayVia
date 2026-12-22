"""Phase 7 normalized hospital-scoped billing, pricing, invoicing, payments, refunds, shifts, and ledger models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class HospitalBillingConfig(Base):
    __tablename__ = "hospital_billing_configs"

    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), primary_key=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    tax_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))
    consultation_billing_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="after_consultation")
    allow_pay_later: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    discount_approval_threshold: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("100.00"))
    live_gateway_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payment_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="fake_local")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class BillingSequence(Base):
    __tablename__ = "billing_sequences"
    __table_args__ = (
        UniqueConstraint("hospital_id", "seq_key", "seq_year", name="uq_billing_seq_scope"),
    )

    sequence_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    seq_key: Mapped[str] = mapped_column(String(16), nullable=False)
    seq_year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BillingAccount(Base):
    __tablename__ = "billing_accounts"
    __table_args__ = (
        UniqueConstraint("hospital_id", "patient_id", name="uq_billing_acct_patient"),
        Index("ix_billing_acct_hosp", "hospital_id"),
    )

    account_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    total_billed: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_paid: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_credited: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    available_advance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    outstanding_balance: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ServiceCatalog(Base):
    __tablename__ = "billing_service_catalog"
    __table_args__ = (
        UniqueConstraint("hospital_id", "service_code", name="uq_billing_svc_code"),
        CheckConstraint(
            "category IN ('registration', 'consultation_new', 'consultation_followup', 'procedure', 'nursing', 'pharmacy', 'laboratory', 'other')",
            name="ck_billing_svc_cat",
        ),
    )

    service_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    service_code: Mapped[str] = mapped_column(String(48), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    tax_classification: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ServicePrice(Base):
    __tablename__ = "billing_service_prices"
    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="ck_billing_svc_price_nonneg"),
        Index("ix_billing_svc_price_lookup", "hospital_id", "service_id", "is_active"),
    )

    service_price_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[UUID] = mapped_column(ForeignKey("billing_service_catalog.service_id", ondelete="CASCADE"), nullable=False)
    department_id: Mapped[UUID | None] = mapped_column(ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True)
    doctor_id: Mapped[UUID | None] = mapped_column(ForeignKey("doctors.doctor_id", ondelete="SET NULL"), nullable=True)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MedicationSellingPrice(Base):
    __tablename__ = "billing_medication_prices"
    __table_args__ = (
        CheckConstraint("selling_price >= 0", name="ck_billing_med_price_nonneg"),
        Index("ix_billing_med_price_lookup", "hospital_id", "product_id", "batch_id", "is_active"),
    )

    med_price_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="CASCADE"), nullable=True)
    selling_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    mrp_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    dispensing_unit: Mapped[str] = mapped_column(String(32), nullable=False, default="tablets")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BillableCharge(Base):
    __tablename__ = "billing_charges"
    __table_args__ = (
        UniqueConstraint("hospital_id", "source_key", name="uq_billing_charge_source"),
        CheckConstraint("quantity > 0", name="ck_billing_charge_qty_pos"),
        CheckConstraint("status IN ('unbilled', 'invoiced', 'waived', 'voided', 'price_exception')", name="ck_billing_charge_status"),
        Index("ix_billing_charges_pat", "hospital_id", "patient_id", "status"),
    )

    charge_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_key: Mapped[str] = mapped_column(String(180), nullable=False)
    service_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_service_catalog.service_id", ondelete="SET NULL"), nullable=True)
    product_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_products.product_id", ondelete="SET NULL"), nullable=True)
    batch_id: Mapped[UUID | None] = mapped_column(ForeignKey("inventory_batches.batch_id", ondelete="SET NULL"), nullable=True)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="unit")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unbilled")
    price_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    exception_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Invoice(Base):
    __tablename__ = "billing_invoices"
    __table_args__ = (
        UniqueConstraint("hospital_id", "invoice_number", name="uq_billing_inv_num"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_billing_inv_idemp"),
        CheckConstraint(
            "status IN ('draft', 'issued', 'unpaid', 'partially_paid', 'paid', 'overdue', 'voided')",
            name="ck_billing_inv_status",
        ),
        CheckConstraint("credit_status IN ('none', 'partially_credited', 'fully_credited')", name="ck_billing_inv_credit"),
        Index("ix_billing_inv_pat_status", "hospital_id", "patient_id", "status", "created_at"),
    )

    invoice_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True)
    encounter_id: Mapped[UUID | None] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="SET NULL"), nullable=True)
    invoice_number: Mapped[str] = mapped_column(String(32), nullable=False)
    invoice_type: Mapped[str] = mapped_column(String(24), nullable=False, default="combined")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="issued")
    credit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    rounding_adjustment: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    credited_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    outstanding_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InvoiceItem(Base):
    __tablename__ = "billing_invoice_items"
    __table_args__ = (
        UniqueConstraint("hospital_id", "charge_id", name="uq_billing_inv_item_charge"),
        Index("ix_billing_inv_items_inv", "invoice_id"),
    )

    invoice_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="CASCADE"), nullable=False)
    charge_id: Mapped[UUID] = mapped_column(ForeignKey("billing_charges.charge_id", ondelete="RESTRICT"), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    net_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    price_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)


class DiscountApproval(Base):
    __tablename__ = "billing_discount_approvals"
    __table_args__ = (
        CheckConstraint("discount_type IN ('fixed', 'percentage')", name="ck_billing_disc_type"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_billing_disc_status"),
    )

    discount_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="CASCADE"), nullable=False)
    discount_type: Mapped[str] = mapped_column(String(16), nullable=False, default="fixed")
    requested_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    computed_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CreditNote(Base):
    __tablename__ = "billing_credit_notes"
    __table_args__ = (
        UniqueConstraint("hospital_id", "credit_note_number", name="uq_billing_cn_num"),
        CheckConstraint("amount > 0", name="ck_billing_cn_amt_pos"),
    )

    credit_note_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="RESTRICT"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    credit_note_number: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="issued")
    issued_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CashierShift(Base):
    __tablename__ = "billing_cashier_shifts"
    __table_args__ = (
        UniqueConstraint("hospital_id", "shift_reference", name="uq_billing_shift_ref"),
        CheckConstraint("status IN ('open', 'closed', 'reviewed')", name="ck_billing_shift_status"),
        Index("ix_billing_shift_cashier", "hospital_id", "cashier_user_id", "status"),
    )

    shift_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    shift_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    cashier_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    workstation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    opening_cash: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    cash_collected: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    cash_refunded: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    digital_collected: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    expected_closing_cash: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    actual_counted_cash: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    variance_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    variance_explanation: Mapped[str | None] = mapped_column(String(400), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)


class CashDrawerMovement(Base):
    __tablename__ = "billing_cash_drawer_movements"

    movement_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    shift_id: Mapped[UUID] = mapped_column(ForeignKey("billing_cashier_shifts.shift_id", ondelete="CASCADE"), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(24), nullable=False)
    signed_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Payment(Base):
    __tablename__ = "billing_payments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "payment_reference", name="uq_billing_pay_ref"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_billing_pay_idemp"),
        CheckConstraint("amount > 0", name="ck_billing_pay_amt_pos"),
        CheckConstraint(
            "status IN ('created', 'pending', 'authorized', 'confirmed', 'failed', 'cancelled', 'expired', 'partially_refunded', 'refunded')",
            name="ck_billing_pay_status",
        ),
        Index("ix_billing_pay_inv", "hospital_id", "invoice_id", "status"),
    )

    payment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="RESTRICT"), nullable=False)
    shift_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_cashier_shifts.shift_id", ondelete="SET NULL"), nullable=True)
    payment_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    receipt_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(32), nullable=False, default="offline")
    provider_order_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="created")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    refunded_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    collected_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PaymentAttempt(Base):
    __tablename__ = "billing_payment_attempts"

    attempt_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    payment_id: Mapped[UUID] = mapped_column(ForeignKey("billing_payments.payment_id", ondelete="CASCADE"), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_order_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="created")
    raw_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PaymentAllocation(Base):
    __tablename__ = "billing_payment_allocations"

    allocation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    payment_id: Mapped[UUID] = mapped_column(ForeignKey("billing_payments.payment_id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="CASCADE"), nullable=False)
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PatientAdvance(Base):
    __tablename__ = "billing_patient_advances"
    __table_args__ = (
        UniqueConstraint("hospital_id", "advance_reference", name="uq_billing_adv_ref"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_billing_adv_idemp"),
        CheckConstraint("amount > 0", name="ck_billing_adv_amt_pos"),
        CheckConstraint("remaining_amount >= 0", name="ck_billing_adv_rem_nonneg"),
    )

    advance_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    advance_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    receipt_number: Mapped[str] = mapped_column(String(32), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(24), nullable=False, default="cash")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    remaining_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    shift_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_cashier_shifts.shift_id", ondelete="SET NULL"), nullable=True)
    collected_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Refund(Base):
    __tablename__ = "billing_refunds"
    __table_args__ = (
        UniqueConstraint("hospital_id", "refund_reference", name="uq_billing_ref_num"),
        UniqueConstraint("hospital_id", "idempotency_key", name="uq_billing_ref_idemp"),
        CheckConstraint("amount > 0", name="ck_billing_ref_amt_pos"),
        CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'pending_provider', 'confirmed', 'failed')",
            name="ck_billing_ref_status",
        ),
    )

    refund_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="RESTRICT"), nullable=False)
    payment_id: Mapped[UUID] = mapped_column(ForeignKey("billing_payments.payment_id", ondelete="RESTRICT"), nullable=False)
    credit_note_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_credit_notes.credit_note_id", ondelete="SET NULL"), nullable=True)
    shift_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_cashier_shifts.shift_id", ondelete="SET NULL"), nullable=True)
    refund_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    refund_method: Mapped[str] = mapped_column(String(24), nullable=False, default="cash")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="requested")
    provider_refund_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FinancialLedgerEntry(Base):
    __tablename__ = "billing_ledger_entries"
    __table_args__ = (
        CheckConstraint("debit_amount >= 0 AND credit_amount >= 0", name="ck_billing_ledger_nonneg"),
        Index("ix_billing_ledger_hosp_journal", "hospital_id", "journal_id", "created_at"),
    )

    entry_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    journal_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_code: Mapped[str] = mapped_column(String(48), nullable=False)
    debit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PaymentWebhookEvent(Base):
    __tablename__ = "billing_webhook_events"
    __table_args__ = (
        UniqueConstraint("hospital_id", "provider_name", "provider_event_id", name="uq_billing_webhook_evt"),
    )

    webhook_event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FinancialReconciliation(Base):
    __tablename__ = "billing_reconciliations"

    reconciliation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    reconciliation_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    total_invoiced: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_collected: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_refunded: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_outstanding: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discrepancies_json: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    run_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InvoiceAdjustment(Base):
    __tablename__ = "billing_invoice_adjustments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_billing_adj_amt_pos"),
        CheckConstraint("adjustment_type IN ('concession', 'write_off', 'correction', 'late_fee')", name="ck_billing_adj_type"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_billing_adj_status"),
        Index("ix_billing_adj_inv", "hospital_id", "invoice_id"),
    )

    adjustment_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("billing_invoices.invoice_id", ondelete="RESTRICT"), nullable=False)
    credit_note_id: Mapped[UUID | None] = mapped_column(ForeignKey("billing_credit_notes.credit_note_id", ondelete="SET NULL"), nullable=True)
    adjustment_type: Mapped[str] = mapped_column(String(24), nullable=False, default="concession")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="approved")
    created_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ReconciliationException(Base):
    __tablename__ = "billing_reconciliation_exceptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'under_investigation', 'resolved', 'approved_adjustment', 'escalated')",
            name="ck_billing_recon_exc_status",
        ),
        Index("ix_billing_recon_exc_hosp", "hospital_id", "status", "created_at"),
    )

    exception_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    reconciliation_id: Mapped[UUID] = mapped_column(ForeignKey("billing_reconciliations.reconciliation_id", ondelete="CASCADE"), nullable=False)
    exception_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="high")
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    expected_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(String(400), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    resolution_note: Mapped[str | None] = mapped_column(String(400), nullable=True)
    resolved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
