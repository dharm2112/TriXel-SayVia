"""Phase 5 models: pharmacy orders, order items, append-only dispenses, corrections, clarifications, and status events."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PharmacyOrder(Base):
    __tablename__ = "pharmacy_orders"
    __table_args__ = (
        UniqueConstraint("hospital_id", "pharmacy_reference", name="uq_pharmacy_orders_hospital_ref"),
        UniqueConstraint("prescription_version_id", name="uq_pharmacy_orders_rx_version"),
        CheckConstraint(
            "fulfillment_status IN ("
            "'pending', 'awaiting_patient_verification', 'under_review', 'preparing', "
            "'clarification_required', 'ready_for_collection', 'partially_dispensed', "
            "'dispensed', 'cancelled', 'superseded', 'expired', 'closed_external'"
            ")",
            name="ck_pharmacy_orders_status",
        ),
        Index("ix_pharmacy_orders_hospital_status", "hospital_id", "fulfillment_status", "created_at"),
        Index("ix_pharmacy_orders_hospital_patient", "hospital_id", "patient_id"),
    )

    pharmacy_order_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    prescription_id: Mapped[UUID] = mapped_column(ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False)
    prescription_version_id: Mapped[UUID] = mapped_column(ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False)
    patient_id: Mapped[UUID] = mapped_column(ForeignKey("patients.patient_id", ondelete="RESTRICT"), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(ForeignKey("encounters.encounter_id", ondelete="RESTRICT"), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="SET NULL"), nullable=True)
    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    pharmacy_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    fulfillment_status: Mapped[str] = mapped_column(String(36), nullable=False, default="pending")
    pharmacy_choice: Mapped[str] = mapped_column(String(24), nullable=False, default="hospital_pharmacy")
    assigned_pharmacist_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    patient_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    medicine_ready_notify_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    medicine_ready_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    prepared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PharmacyOrderItem(Base):
    __tablename__ = "pharmacy_order_items"
    __table_args__ = (
        UniqueConstraint("pharmacy_order_id", "prescription_version_item_id", name="uq_pharmacy_order_item_stable"),
        Index("ix_pharmacy_order_items_order", "pharmacy_order_id"),
    )

    pharmacy_order_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False)
    prescription_version_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    medication_catalog_id: Mapped[UUID | None] = mapped_column(ForeignKey("medication_catalog.catalog_id", ondelete="SET NULL"), nullable=True)
    medication_name: Mapped[str] = mapped_column(String(200), nullable=False)
    generic_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    formulation: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strength: Mapped[str | None] = mapped_column(String(32), nullable=True)
    strength_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dose: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dose_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timing: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    patient_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    prescribed_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    quantity_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supplied_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False, default=Decimal("0"))
    preparing_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False, default=Decimal("0"))
    preparation_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    partial_dispense_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    fulfillment_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    record_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class PharmacyDispense(Base):
    __tablename__ = "pharmacy_dispenses"
    __table_args__ = (
        UniqueConstraint("hospital_id", "receipt_reference", name="uq_pharmacy_dispenses_receipt"),
        UniqueConstraint("hospital_id", "pharmacy_order_id", "idempotency_key", name="uq_pharmacy_dispense_idempotency"),
        Index("ix_pharmacy_dispenses_order", "pharmacy_order_id", "handover_timestamp"),
    )

    dispense_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False)
    prescription_version_id: Mapped[UUID] = mapped_column(ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False)
    pharmacist_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    receipt_reference: Mapped[str] = mapped_column(String(32), nullable=False)
    verification_method: Mapped[str] = mapped_column(String(64), nullable=False)
    handover_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PharmacyDispenseItem(Base):
    __tablename__ = "pharmacy_dispense_items"
    __table_args__ = (Index("ix_pharmacy_dispense_items_dispense", "dispense_id"),)

    dispense_item_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    dispense_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_dispenses.dispense_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_item_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="RESTRICT"), nullable=False)
    supplied_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    quantity_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    medication_identity_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    batch_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PharmacyDispenseCorrection(Base):
    __tablename__ = "pharmacy_dispense_corrections"

    correction_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    dispense_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_dispenses.dispense_id", ondelete="RESTRICT"), nullable=False)
    dispense_item_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_dispense_items.dispense_item_id", ondelete="RESTRICT"), nullable=False)
    corrected_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    correction_type: Mapped[str] = mapped_column(String(32), nullable=False)  # data_entry_error, physical_return, lost_medicine, investigation
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    reason: Mapped[str] = mapped_column(String(400), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PharmacyClarification(Base):
    __tablename__ = "pharmacy_clarifications"
    __table_args__ = (
        Index("ix_pharmacy_clarifications_order", "pharmacy_order_id", "status"),
        Index("ix_pharmacy_clarifications_doctor", "hospital_id", "assigned_doctor_id", "status"),
    )

    clarification_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_item_id: Mapped[UUID | None] = mapped_column(ForeignKey("pharmacy_order_items.pharmacy_order_item_id", ondelete="SET NULL"), nullable=True)
    prescription_id: Mapped[UUID] = mapped_column(ForeignKey("prescriptions.prescription_id", ondelete="CASCADE"), nullable=False)
    prescription_version_id: Mapped[UUID] = mapped_column(ForeignKey("prescription_versions.version_id", ondelete="RESTRICT"), nullable=False)
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("staff_users.user_id", ondelete="RESTRICT"), nullable=False)
    assigned_doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason_category: Mapped[str] = mapped_column(String(48), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")  # open, resolved, dismissed
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    resolved_prescription_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("prescription_versions.version_id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PharmacyStatusEvent(Base):
    __tablename__ = "pharmacy_status_events"
    __table_args__ = (Index("ix_pharmacy_status_events_order", "pharmacy_order_id", "created_at"),)

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(ForeignKey("hospitals.hospital_id", ondelete="CASCADE"), nullable=False)
    pharmacy_order_id: Mapped[UUID] = mapped_column(ForeignKey("pharmacy_orders.pharmacy_order_id", ondelete="CASCADE"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(36), nullable=True)
    to_status: Mapped[str] = mapped_column(String(36), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("staff_users.user_id", ondelete="SET NULL"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
