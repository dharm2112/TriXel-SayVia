"""Phase 7 authenticated hospital billing, pricing, invoicing, payments, refunds, shifts, PDFs, and patient billing routes."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.models import (
    Appointment,
    BillableCharge,
    BillingAccount,
    CashierShift,
    CreditNote,
    DiscountApproval,
    FinancialLedgerEntry,
    FinancialReconciliation,
    Invoice,
    InvoiceItem,
    MedicationSellingPrice,
    Patient,
    PatientAdvance,
    Payment,
    ReconciliationException,
    Refund,
    ServiceCatalog,
    ServicePrice,
    TrackingSession,
)
from app.services.billing_engine import (
    apply_advance_to_invoice,
    close_cashier_shift,
    collect_patient_advance,
    collect_payment,
    confirm_refund,
    create_and_issue_invoice,
    create_digital_payment_order,
    fail_refund,
    open_cashier_shift,
    process_gateway_webhook,
    process_payment_webhook,
    reconcile_pending_payments,
    record_cash_drawer_movement,
    request_discount,
    request_refund,
    resolve_reconciliation_exception,
    review_closed_shift,
    review_discount,
    review_refund,
    run_financial_reconciliation,
    verify_checkout_payment,
)
from app.services.billing_pdf import (
    render_advance_receipt_pdf,
    render_credit_note_pdf,
    render_invoice_pdf,
    render_payment_receipt_pdf,
    render_shift_report_pdf,
)
from app.services.payment_providers import build_payment_provider
from app.services.billing_pricing import (
    create_service_catalog_item,
    get_or_create_billing_account,
    get_or_create_billing_config,
    parse_money,
    record_service_charge,
    resolve_price_exception,
    round_money,
    set_medication_selling_price,
    set_service_price,
)
from app.services.billing_voice import handle_patient_billing_voice_query, handle_staff_billing_voice_query
from app.services.tracking import hash_tracking_secret, resolve_active_tracking_session

router = APIRouter(prefix="/billing", tags=["billing"])


def _resolve_patient_tracking_context(
    db: Session,
    *,
    tracking_session: str,
    hospital_id: UUID | None,
    settings: Settings,
) -> tuple[TrackingSession, Appointment]:
    cleaned = tracking_session.strip()
    resolved_hid = hospital_id
    if resolved_hid is None and cleaned:
        t_row = db.scalar(
            select(TrackingSession).where(
                TrackingSession.session_token_hash == hash_tracking_secret(cleaned),
            )
        )
        resolved_hid = t_row.hospital_id if t_row is not None else settings.hospital_id
    elif resolved_hid is None:
        resolved_hid = settings.hospital_id
    sess, _cred = resolve_active_tracking_session(db, hospital_id=resolved_hid, session_token=tracking_session)
    appt = db.scalar(
        select(Appointment).where(
            Appointment.hospital_id == sess.hospital_id,
            Appointment.appointment_id == sess.appointment_id,
        )
    )
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment not found."})
    return sess, appt


class BillingConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currency: str = Field(default="INR", min_length=3, max_length=8)
    tax_enabled: bool = False
    default_tax_rate: str = Field(default="0.00", max_length=16)
    consultation_billing_mode: str = Field(default="after_consultation", max_length=32)
    allow_pay_later: bool = True
    discount_approval_threshold: str = Field(default="100.00", max_length=24)


class ServiceCatalogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_code: str = Field(..., min_length=2, max_length=48)
    display_name: str = Field(..., min_length=2, max_length=200)
    category: str = Field(..., max_length=32)
    tax_classification: str | None = Field(default=None, max_length=32)


class ServicePriceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_id: UUID
    unit_price: str = Field(..., min_length=1, max_length=24)
    department_id: UUID | None = None
    doctor_id: UUID | None = None
    tax_rate: str = Field(default="0.00", max_length=16)
    effective_from: date | None = None
    effective_to: date | None = None


class MedicationPriceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: UUID
    batch_id: UUID | None = None
    selling_price: str = Field(..., min_length=1, max_length=24)
    mrp_limit: str | None = Field(default=None, max_length=24)
    dispensing_unit: str = Field(default="tablets", max_length=32)
    tax_rate: str = Field(default="0.00", max_length=16)
    effective_from: date | None = None
    effective_to: date | None = None


class ChargeCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    appointment_id: UUID | None = None
    encounter_id: UUID | None = None
    service_id: UUID | None = None
    source_type: str = Field(default="service", max_length=32)
    source_key: str = Field(..., min_length=3, max_length=180)
    description: str = Field(..., min_length=2, max_length=240)
    quantity: str = Field(default="1", max_length=24)
    unit: str = Field(default="unit", max_length=32)
    unit_price: str = Field(..., min_length=1, max_length=24)
    tax_rate: str = Field(default="0.00", max_length=16)


class PriceExceptionResolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_price: str = Field(..., min_length=1, max_length=24)
    reason: str = Field(..., min_length=5, max_length=300)


class InvoiceCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    charge_ids: list[UUID] = Field(..., min_length=1)
    invoice_type: str = Field(default="combined", max_length=24)
    appointment_id: UUID | None = None
    encounter_id: UUID | None = None


class DiscountRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discount_type: str = Field(default="fixed", max_length=16)
    requested_value: str = Field(..., min_length=1, max_length=24)
    reason: str = Field(..., min_length=5, max_length=400)


class ReviewDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool
    note: str | None = Field(default=None, max_length=300)


class PaymentCollectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_id: UUID
    payment_method: str = Field(..., max_length=24)
    amount: str = Field(..., min_length=1, max_length=24)
    shift_id: UUID | None = None
    simulate_pending: bool = False


class PaymentWebhookInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_name: str = Field(default="fake_local", max_length=32)
    provider_event_id: str = Field(..., min_length=3, max_length=120)
    event_type: str = Field(default="payment.captured", max_length=64)
    payment_id: UUID
    provider_status: str = Field(..., max_length=32)
    amount: str = Field(..., min_length=1, max_length=24)


class AdvanceCollectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    amount: str = Field(..., min_length=1, max_length=24)
    payment_method: str = Field(default="cash", max_length=24)
    shift_id: UUID | None = None


class AdvanceApplyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_id: UUID
    amount: str = Field(..., min_length=1, max_length=24)


class RefundRequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    amount: str = Field(..., min_length=1, max_length=24)
    reason: str = Field(..., min_length=5, max_length=400)
    shift_id: UUID | None = None


class ShiftOpenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opening_cash: str = Field(default="0.00", max_length=24)
    workstation_id: str | None = Field(default=None, max_length=64)


class ShiftCloseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actual_counted_cash: str = Field(..., min_length=1, max_length=24)
    variance_explanation: str | None = Field(default=None, max_length=400)


class BillingVoiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(..., min_length=2, max_length=500)
    language: str = Field(default="en-IN", max_length=16)


class PaymentOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_id: UUID
    payment_method: str = Field(default="upi", max_length=24)
    amount: str = Field(..., min_length=1, max_length=24)


class PaymentVerifyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    provider_order_id: str = Field(..., min_length=3, max_length=120)
    provider_payment_id: str = Field(..., min_length=3, max_length=120)
    signature: str = Field(..., min_length=8, max_length=256)


class CashDrawerMovementInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    movement_type: str = Field(..., max_length=24)
    amount: str = Field(..., min_length=1, max_length=24)
    notes: str = Field(..., min_length=3, max_length=300)


class RefundConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shift_id: UUID | None = None


class RefundFailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=3, max_length=300)


class ReconciliationRunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date | None = None
    end_date: date | None = None


class ReconciliationExceptionResolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(..., max_length=24)
    resolution_note: str = Field(..., min_length=5, max_length=400)


def _serialize_invoice(db: Session, inv: Invoice) -> dict[str, object]:
    items = db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id == inv.invoice_id)).all()
    pat = db.get(Patient, inv.patient_id)
    return {
        "invoice_id": str(inv.invoice_id),
        "invoice_number": inv.invoice_number,
        "patient_id": str(inv.patient_id),
        "patient_name": pat.full_name if pat else None,
        "patient_mrn": pat.medical_record_number if pat else None,
        "appointment_id": str(inv.appointment_id) if inv.appointment_id else None,
        "encounter_id": str(inv.encounter_id) if inv.encounter_id else None,
        "invoice_type": inv.invoice_type,
        "status": inv.status,
        "credit_status": inv.credit_status,
        "currency": inv.currency,
        "subtotal_amount": str(inv.subtotal_amount),
        "discount_amount": str(inv.discount_amount),
        "tax_amount": str(inv.tax_amount),
        "rounding_adjustment": str(inv.rounding_adjustment),
        "net_amount": str(inv.net_amount),
        "paid_amount": str(inv.paid_amount),
        "credited_amount": str(inv.credited_amount),
        "outstanding_amount": str(inv.outstanding_amount),
        "issued_at": inv.issued_at.isoformat() if inv.issued_at else None,
        "record_version": inv.record_version,
        "items": [
            {
                "invoice_item_id": str(it.invoice_item_id),
                "charge_id": str(it.charge_id),
                "description": it.description,
                "quantity": str(it.quantity),
                "unit": it.unit,
                "unit_price": str(it.unit_price),
                "gross_amount": str(it.gross_amount),
                "tax_amount": str(it.tax_amount),
                "net_amount": str(it.net_amount),
            }
            for it in items
        ],
    }


def _serialize_payment(p: Payment) -> dict[str, object]:
    return {
        "payment_id": str(p.payment_id),
        "invoice_id": str(p.invoice_id),
        "patient_id": str(p.patient_id),
        "payment_reference": p.payment_reference,
        "receipt_number": p.receipt_number,
        "payment_method": p.payment_method,
        "provider_name": p.provider_name,
        "provider_order_id": p.provider_order_id,
        "provider_payment_id": p.provider_payment_id,
        "status": p.status,
        "amount": str(p.amount),
        "refunded_amount": str(p.refunded_amount),
        "currency": p.currency,
        "confirmed_at": p.confirmed_at.isoformat() if p.confirmed_at else None,
        "created_at": p.created_at.isoformat(),
    }


@router.get("/gateway-status")
def get_gateway_status(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    provider = build_payment_provider(settings)
    return {
        "payment_provider": settings.payment_provider,
        "payment_mode": settings.payment_mode,
        "online_enabled": provider.is_configured(),
        "cash_enabled": True,
        "test_simulation_allowed": settings.app_environment != "production",
    }


@router.get("/dashboard")
def get_billing_dashboard(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hid = staff.hospital.hospital_id
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    invs = db.scalars(select(Invoice).where(Invoice.hospital_id == hid, Invoice.status != "voided")).all()
    pays = db.scalars(select(Payment).where(Payment.hospital_id == hid)).all()
    refs = db.scalars(select(Refund).where(Refund.hospital_id == hid)).all()
    excs = db.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hid, BillableCharge.status == "price_exception")).all()
    open_shift = db.scalar(
        select(CashierShift).where(
            CashierShift.hospital_id == hid,
            CashierShift.cashier_user_id == staff.user.user_id,
            CashierShift.status == "open",
        )
    )
    today_invoiced = round_money(sum((Decimal(i.net_amount) for i in invs if (i.issued_at or i.created_at).replace(tzinfo=timezone.utc) >= today_start), Decimal("0.00")))
    confirmed_today = [
        p for p in pays if p.status in {"confirmed", "partially_refunded", "refunded"} and p.confirmed_at and p.confirmed_at.replace(tzinfo=timezone.utc) >= today_start
    ]
    today_collections = round_money(sum((Decimal(p.amount) for p in confirmed_today), Decimal("0.00")))
    cash_collections = round_money(sum((Decimal(p.amount) for p in confirmed_today if p.payment_method == "cash"), Decimal("0.00")))
    digital_collections = round_money(sum((Decimal(p.amount) for p in confirmed_today if p.payment_method != "cash"), Decimal("0.00")))
    outstanding = round_money(sum((Decimal(i.outstanding_amount) for i in invs), Decimal("0.00")))
    return {
        "today_invoiced": str(today_invoiced),
        "today_collections": str(today_collections),
        "cash_collections": str(cash_collections),
        "digital_collections": str(digital_collections),
        "outstanding_amount": str(outstanding),
        "pending_payments": sum(1 for p in pays if p.status == "pending"),
        "pending_refunds": sum(1 for r in refs if r.status == "requested"),
        "pending_price_exceptions": len(excs),
        "open_shift": (
            {
                "shift_id": str(open_shift.shift_id),
                "shift_reference": open_shift.shift_reference,
                "opening_cash": str(open_shift.opening_cash),
                "expected_closing_cash": str(open_shift.expected_closing_cash),
            }
            if open_shift
            else None
        ),
        "recent_invoices": [_serialize_invoice(db, i) for i in sorted(invs, key=lambda x: x.created_at, reverse=True)[:15]],
    }


@router.get("/config")
def get_config(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    cfg = get_or_create_billing_config(db, staff.hospital.hospital_id)
    db.commit()
    return {
        "currency": cfg.currency,
        "tax_enabled": cfg.tax_enabled,
        "default_tax_rate": str(cfg.default_tax_rate),
        "consultation_billing_mode": cfg.consultation_billing_mode,
        "allow_pay_later": cfg.allow_pay_later,
        "discount_approval_threshold": str(cfg.discount_approval_threshold),
        "live_gateway_enabled": cfg.live_gateway_enabled,
        "payment_provider": cfg.payment_provider,
    }


@router.post("/config")
def update_config(
    payload: BillingConfigInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:price:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    cfg = get_or_create_billing_config(db, staff.hospital.hospital_id)
    cfg.currency = payload.currency.strip().upper()
    cfg.tax_enabled = payload.tax_enabled
    cfg.default_tax_rate = parse_money(payload.default_tax_rate, field_name="default_tax_rate", allow_zero=True)
    cfg.consultation_billing_mode = payload.consultation_billing_mode
    cfg.allow_pay_later = payload.allow_pay_later
    cfg.discount_approval_threshold = parse_money(payload.discount_approval_threshold, field_name="discount_approval_threshold", allow_zero=True)
    db.commit()
    return {"status": "updated", "currency": cfg.currency, "tax_enabled": cfg.tax_enabled}


@router.get("/services")
def list_services(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    svcs = db.scalars(select(ServiceCatalog).where(ServiceCatalog.hospital_id == staff.hospital.hospital_id)).all()
    prices = db.scalars(select(ServicePrice).where(ServicePrice.hospital_id == staff.hospital.hospital_id, ServicePrice.is_active.is_(True))).all()
    return [
        {
            "service_id": str(s.service_id),
            "service_code": s.service_code,
            "display_name": s.display_name,
            "category": s.category,
            "is_active": s.is_active,
            "prices": [
                {
                    "service_price_id": str(p.service_price_id),
                    "department_id": str(p.department_id) if p.department_id else None,
                    "doctor_id": str(p.doctor_id) if p.doctor_id else None,
                    "unit_price": str(p.unit_price),
                    "currency": p.currency,
                    "version": p.version,
                }
                for p in prices
                if p.service_id == s.service_id
            ],
        }
        for s in svcs
    ]


@router.post("/services")
def post_service(
    payload: ServiceCatalogInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:price:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    svc = create_service_catalog_item(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )
    return {"service_id": str(svc.service_id), "service_code": svc.service_code, "display_name": svc.display_name, "category": svc.category}


@router.post("/service-prices")
def post_service_price(
    payload: ServicePriceInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:price:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sp = set_service_price(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )
    return {"service_price_id": str(sp.service_price_id), "unit_price": str(sp.unit_price), "version": sp.version}


@router.get("/medication-prices")
def list_medication_prices(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    rows = db.scalars(
        select(MedicationSellingPrice).where(MedicationSellingPrice.hospital_id == staff.hospital.hospital_id, MedicationSellingPrice.is_active.is_(True))
    ).all()
    return [
        {
            "med_price_id": str(r.med_price_id),
            "product_id": str(r.product_id),
            "batch_id": str(r.batch_id) if r.batch_id else None,
            "selling_price": str(r.selling_price),
            "mrp_limit": str(r.mrp_limit) if r.mrp_limit is not None else None,
            "dispensing_unit": r.dispensing_unit,
            "version": r.version,
        }
        for r in rows
    ]


@router.post("/medication-prices")
def post_medication_price(
    payload: MedicationPriceInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:price:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    mp = set_medication_selling_price(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )
    return {"med_price_id": str(mp.med_price_id), "selling_price": str(mp.selling_price), "version": mp.version}


@router.get("/patients/{patient_id}/summary")
def get_patient_billing_summary(
    patient_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    hid = staff.hospital.hospital_id
    acct = get_or_create_billing_account(db, hid, patient_id)
    db.commit()
    charges = db.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hid, BillableCharge.patient_id == patient_id).order_by(BillableCharge.created_at.desc())).all()
    invs = db.scalars(select(Invoice).where(Invoice.hospital_id == hid, Invoice.patient_id == patient_id).order_by(Invoice.created_at.desc())).all()
    pays = db.scalars(select(Payment).where(Payment.hospital_id == hid, Payment.patient_id == patient_id).order_by(Payment.created_at.desc())).all()
    advs = db.scalars(select(PatientAdvance).where(PatientAdvance.hospital_id == hid, PatientAdvance.patient_id == patient_id).order_by(PatientAdvance.created_at.desc())).all()
    refs = db.scalars(select(Refund).where(Refund.hospital_id == hid, Refund.patient_id == patient_id).order_by(Refund.created_at.desc())).all()
    return {
        "patient_id": str(patient_id),
        "account": {
            "total_billed": str(acct.total_billed),
            "total_paid": str(acct.total_paid),
            "total_credited": str(acct.total_credited),
            "available_advance": str(acct.available_advance),
            "outstanding_balance": str(acct.outstanding_balance),
        },
        "charges": [
            {
                "charge_id": str(c.charge_id),
                "source_type": c.source_type,
                "description": c.description,
                "quantity": str(c.quantity),
                "unit": c.unit,
                "unit_price": str(c.unit_price),
                "net_amount": str(c.net_amount),
                "status": c.status,
                "exception_reason": c.exception_reason,
            }
            for c in charges
        ],
        "invoices": [_serialize_invoice(db, i) for i in invs],
        "payments": [_serialize_payment(p) for p in pays],
        "advances": [
            {
                "advance_id": str(a.advance_id),
                "advance_reference": a.advance_reference,
                "amount": str(a.amount),
                "remaining_amount": str(a.remaining_amount),
                "status": a.status,
            }
            for a in advs
        ],
        "refunds": [
            {
                "refund_id": str(r.refund_id),
                "refund_reference": r.refund_reference,
                "amount": str(r.amount),
                "status": r.status,
                "reason": r.reason,
            }
            for r in refs
        ],
    }


@router.post("/charges")
def post_manual_charge(
    payload: ChargeCreateInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:create")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ch = record_service_charge(
        db,
        hospital_id=staff.hospital.hospital_id,
        patient_id=payload.patient_id,
        source_type=payload.source_type,
        source_key=payload.source_key,
        description=payload.description,
        unit_price=parse_money(payload.unit_price, field_name="unit_price", allow_zero=True),
        quantity=Decimal(payload.quantity),
        unit=payload.unit,
        service_id=payload.service_id,
        appointment_id=payload.appointment_id,
        encounter_id=payload.encounter_id,
        tax_rate=parse_money(payload.tax_rate, field_name="tax_rate", allow_zero=True),
        actor_user_id=staff.user.user_id,
        commit=True,
    )
    return {"charge_id": str(ch.charge_id), "status": ch.status, "net_amount": str(ch.net_amount)}


@router.post("/charges/{charge_id}/resolve-exception")
def post_resolve_exception(
    charge_id: UUID,
    payload: PriceExceptionResolveInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:price:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ch = resolve_price_exception(
        db,
        hospital_id=staff.hospital.hospital_id,
        charge_id=charge_id,
        actor_user_id=staff.user.user_id,
        unit_price=payload.unit_price,
        reason=payload.reason,
    )
    return {"charge_id": str(ch.charge_id), "status": ch.status, "net_amount": str(ch.net_amount)}


@router.get("/invoices")
def list_invoices(
    response: Response,
    status: str | None = Query(default=None),
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    stmt = select(Invoice).where(Invoice.hospital_id == staff.hospital.hospital_id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    rows = db.scalars(stmt.order_by(Invoice.created_at.desc()).limit(100)).all()
    return [_serialize_invoice(db, i) for i in rows]


@router.post("/invoices")
def post_create_invoice(
    payload: InvoiceCreateInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:invoice:issue")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    inv = create_and_issue_invoice(
        db,
        hospital_id=staff.hospital.hospital_id,
        patient_id=payload.patient_id,
        charge_ids=payload.charge_ids,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        invoice_type=payload.invoice_type,
        appointment_id=payload.appointment_id,
        encounter_id=payload.encounter_id,
    )
    return _serialize_invoice(db, inv)


@router.get("/invoices/{invoice_id}")
def get_invoice_detail(
    invoice_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == staff.hospital.hospital_id, Invoice.invoice_id == invoice_id))
    if inv is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    return _serialize_invoice(db, inv)


@router.get("/invoices/{invoice_id}/pdf")
def get_invoice_pdf_route(
    invoice_id: UUID,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_invoice_pdf(db, hospital_id=staff.hospital.hospital_id, invoice_id=invoice_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/invoices/{invoice_id}/discounts")
def post_request_discount(
    invoice_id: UUID,
    payload: DiscountRequestInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:discount:request")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    disc = request_discount(
        db,
        hospital_id=staff.hospital.hospital_id,
        invoice_id=invoice_id,
        actor_user_id=staff.user.user_id,
        **payload.model_dump(),
    )
    return {"discount_id": str(disc.discount_id), "computed_amount": str(disc.computed_amount), "status": disc.status}


@router.post("/discounts/{discount_id}/review")
def post_review_discount(
    discount_id: UUID,
    payload: ReviewDecisionInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:discount:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    disc = review_discount(
        db,
        hospital_id=staff.hospital.hospital_id,
        discount_id=discount_id,
        actor_user_id=staff.user.user_id,
        approve=payload.approve,
        note=payload.note,
    )
    return {"discount_id": str(disc.discount_id), "status": disc.status}


@router.post("/payments")
def post_collect_payment(
    payload: PaymentCollectInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    pay = collect_payment(
        db,
        hospital_id=staff.hospital.hospital_id,
        invoice_id=payload.invoice_id,
        payment_method=payload.payment_method,
        amount=payload.amount,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        shift_id=payload.shift_id,
        simulate_pending=payload.simulate_pending,
        settings=settings,
    )
    return _serialize_payment(pay)


@router.post("/payments/order")
def post_create_payment_order(
    payload: PaymentOrderInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return create_digital_payment_order(
        db,
        settings=settings,
        hospital_id=staff.hospital.hospital_id,
        invoice_id=payload.invoice_id,
        payment_method=payload.payment_method,
        amount=payload.amount,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
    )


@router.post("/payments/verify")
def post_verify_payment(
    payload: PaymentVerifyInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    pay = verify_checkout_payment(
        db,
        settings=settings,
        hospital_id=staff.hospital.hospital_id,
        payment_id=payload.payment_id,
        provider_order_id=payload.provider_order_id,
        provider_payment_id=payload.provider_payment_id,
        signature=payload.signature,
    )
    return _serialize_payment(pay)


@router.post("/webhooks/{provider_name}")
async def post_gateway_webhook(
    provider_name: str,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    raw_body = await request.body()
    return process_gateway_webhook(
        db,
        settings=settings,
        provider_name=provider_name,
        raw_body=raw_body,
        headers=dict(request.headers),
    )


@router.post("/payments/webhook")
def post_payment_webhook(
    payload: PaymentWebhookInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    pay = process_payment_webhook(
        db,
        hospital_id=staff.hospital.hospital_id,
        provider_name=payload.provider_name,
        provider_event_id=payload.provider_event_id,
        event_type=payload.event_type,
        payment_id=payload.payment_id,
        provider_status=payload.provider_status,
        amount=payload.amount,
        payload=payload.model_dump(mode="json"),
        settings=settings,
    )
    return _serialize_payment(pay)


@router.get("/payments/{payment_id}/receipt-pdf")
def get_payment_receipt_pdf_route(
    payment_id: UUID,
    staff: StaffContext = Depends(require_permission("billing:payment:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_payment_receipt_pdf(db, hospital_id=staff.hospital.hospital_id, payment_id=payment_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/advances")
def post_collect_advance(
    payload: AdvanceCollectInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:advance:collect")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    adv = collect_patient_advance(
        db,
        hospital_id=staff.hospital.hospital_id,
        patient_id=payload.patient_id,
        amount=payload.amount,
        payment_method=payload.payment_method,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        shift_id=payload.shift_id,
    )
    return {"advance_id": str(adv.advance_id), "advance_reference": adv.advance_reference, "remaining_amount": str(adv.remaining_amount)}


@router.get("/advances/{advance_id}/receipt-pdf")
def get_advance_receipt_pdf_route(
    advance_id: UUID,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_advance_receipt_pdf(db, hospital_id=staff.hospital.hospital_id, advance_id=advance_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/advances/{advance_id}/apply")
def post_apply_advance(
    advance_id: UUID,
    payload: AdvanceApplyInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:credit:apply")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    pay = apply_advance_to_invoice(
        db,
        hospital_id=staff.hospital.hospital_id,
        advance_id=advance_id,
        invoice_id=payload.invoice_id,
        amount=payload.amount,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
    )
    return _serialize_payment(pay)


@router.get("/refunds")
def list_refunds(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    rows = db.scalars(select(Refund).where(Refund.hospital_id == staff.hospital.hospital_id).order_by(Refund.created_at.desc())).all()
    return [
        {
            "refund_id": str(r.refund_id),
            "refund_reference": r.refund_reference,
            "invoice_id": str(r.invoice_id),
            "payment_id": str(r.payment_id),
            "credit_note_id": str(r.credit_note_id) if r.credit_note_id else None,
            "amount": str(r.amount),
            "reason": r.reason,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/refunds")
def post_request_refund(
    payload: RefundRequestInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    staff: StaffContext = Depends(require_permission("billing:refund:request")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ref = request_refund(
        db,
        hospital_id=staff.hospital.hospital_id,
        payment_id=payload.payment_id,
        amount=payload.amount,
        reason=payload.reason,
        actor_user_id=staff.user.user_id,
        idempotency_key=idempotency_key,
        shift_id=payload.shift_id,
    )
    return {"refund_id": str(ref.refund_id), "refund_reference": ref.refund_reference, "status": ref.status}


@router.post("/refunds/{refund_id}/review")
def post_review_refund(
    refund_id: UUID,
    payload: ReviewDecisionInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:refund:approve")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ref = review_refund(
        db,
        hospital_id=staff.hospital.hospital_id,
        refund_id=refund_id,
        actor_user_id=staff.user.user_id,
        approve=payload.approve,
        settings=settings,
    )
    return {"refund_id": str(ref.refund_id), "status": ref.status, "provider_refund_id": ref.provider_refund_id, "credit_note_id": str(ref.credit_note_id) if ref.credit_note_id else None}


@router.post("/refunds/{refund_id}/confirm")
def post_confirm_refund(
    refund_id: UUID,
    response: Response,
    payload: RefundConfirmInput | None = None,
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ref = confirm_refund(
        db,
        hospital_id=staff.hospital.hospital_id,
        refund_id=refund_id,
        actor_user_id=staff.user.user_id,
        shift_id=payload.shift_id if payload else None,
    )
    return {"refund_id": str(ref.refund_id), "status": ref.status, "credit_note_id": str(ref.credit_note_id) if ref.credit_note_id else None}


@router.post("/refunds/{refund_id}/fail")
def post_fail_refund(
    refund_id: UUID,
    payload: RefundFailInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:refund:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    ref = fail_refund(db, hospital_id=staff.hospital.hospital_id, refund_id=refund_id, reason=payload.reason)
    return {"refund_id": str(ref.refund_id), "status": ref.status, "failure_reason": ref.failure_reason}


@router.get("/credit-notes/{credit_note_id}/pdf")
def get_credit_note_pdf_route(
    credit_note_id: UUID,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_credit_note_pdf(db, hospital_id=staff.hospital.hospital_id, credit_note_id=credit_note_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.get("/shifts")
def list_shifts(
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    rows = db.scalars(select(CashierShift).where(CashierShift.hospital_id == staff.hospital.hospital_id).order_by(CashierShift.opened_at.desc())).all()
    return [
        {
            "shift_id": str(s.shift_id),
            "shift_reference": s.shift_reference,
            "status": s.status,
            "opening_cash": str(s.opening_cash),
            "cash_collected": str(s.cash_collected),
            "cash_refunded": str(s.cash_refunded),
            "digital_collected": str(s.digital_collected),
            "expected_closing_cash": str(s.expected_closing_cash),
            "actual_counted_cash": str(s.actual_counted_cash) if s.actual_counted_cash is not None else None,
            "variance_amount": str(s.variance_amount) if s.variance_amount is not None else None,
        }
        for s in rows
    ]


@router.post("/shifts/open")
def post_open_shift(
    payload: ShiftOpenInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:shift:open")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sh = open_cashier_shift(
        db,
        hospital_id=staff.hospital.hospital_id,
        cashier_user_id=staff.user.user_id,
        opening_cash=payload.opening_cash,
        workstation_id=payload.workstation_id,
    )
    return {"shift_id": str(sh.shift_id), "shift_reference": sh.shift_reference, "status": sh.status, "opening_cash": str(sh.opening_cash)}


@router.post("/shifts/{shift_id}/close")
def post_close_shift(
    shift_id: UUID,
    payload: ShiftCloseInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:shift:close")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sh = close_cashier_shift(
        db,
        hospital_id=staff.hospital.hospital_id,
        shift_id=shift_id,
        actor_user_id=staff.user.user_id,
        actual_counted_cash=payload.actual_counted_cash,
        variance_explanation=payload.variance_explanation,
    )
    return {
        "shift_id": str(sh.shift_id),
        "status": sh.status,
        "expected_closing_cash": str(sh.expected_closing_cash),
        "actual_counted_cash": str(sh.actual_counted_cash),
        "variance_amount": str(sh.variance_amount),
    }


@router.get("/shifts/{shift_id}/pdf")
def get_shift_pdf_route(
    shift_id: UUID,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> Response:
    pdf = render_shift_report_pdf(db, hospital_id=staff.hospital.hospital_id, shift_id=shift_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/shifts/{shift_id}/movements")
def post_cash_drawer_movement(
    shift_id: UUID,
    payload: CashDrawerMovementInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:payment:collect")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    mv = record_cash_drawer_movement(
        db,
        hospital_id=staff.hospital.hospital_id,
        shift_id=shift_id,
        movement_type=payload.movement_type,
        amount=payload.amount,
        actor_user_id=staff.user.user_id,
        notes=payload.notes,
    )
    return {"movement_id": str(mv.movement_id), "signed_amount": str(mv.signed_amount)}


@router.post("/shifts/{shift_id}/review")
def post_review_shift(
    shift_id: UUID,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:reconciliation:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sh = review_closed_shift(db, hospital_id=staff.hospital.hospital_id, shift_id=shift_id, actor_user_id=staff.user.user_id)
    return {"shift_id": str(sh.shift_id), "status": sh.status}


@router.post("/reconciliation")
def post_reconciliation(
    response: Response,
    payload: ReconciliationRunInput | None = None,
    staff: StaffContext = Depends(require_permission("billing:reconciliation:manage")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    reconcile_pending_payments(db, settings=settings, hospital_id=staff.hospital.hospital_id)
    rec = run_financial_reconciliation(
        db,
        hospital_id=staff.hospital.hospital_id,
        actor_user_id=staff.user.user_id,
        start_date=payload.start_date if payload else None,
        end_date=payload.end_date if payload else None,
    )
    return {
        "reconciliation_id": str(rec.reconciliation_id),
        "status": rec.status,
        "total_invoiced": str(rec.total_invoiced),
        "total_collected": str(rec.total_collected),
        "total_refunded": str(rec.total_refunded),
        "total_outstanding": str(rec.total_outstanding),
        "discrepancies": rec.discrepancies_json,
    }


@router.get("/reconciliation/exceptions")
def list_reconciliation_exceptions(
    response: Response,
    status: str | None = Query(default=None),
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    stmt = select(ReconciliationException).where(ReconciliationException.hospital_id == staff.hospital.hospital_id)
    if status:
        stmt = stmt.where(ReconciliationException.status == status)
    rows = db.scalars(stmt.order_by(ReconciliationException.created_at.desc()).limit(100)).all()
    return [
        {
            "exception_id": str(e.exception_id),
            "exception_type": e.exception_type,
            "severity": e.severity,
            "reference_type": e.reference_type,
            "reference_id": str(e.reference_id),
            "expected_value": e.expected_value,
            "actual_value": e.actual_value,
            "description": e.description,
            "status": e.status,
            "resolution_note": e.resolution_note,
        }
        for e in rows
    ]


@router.post("/reconciliation/exceptions/{exception_id}/resolve")
def post_resolve_reconciliation_exception(
    exception_id: UUID,
    payload: ReconciliationExceptionResolveInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:reconciliation:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    exc = resolve_reconciliation_exception(
        db,
        hospital_id=staff.hospital.hospital_id,
        exception_id=exception_id,
        status=payload.status,
        resolution_note=payload.resolution_note,
        actor_user_id=staff.user.user_id,
    )
    return {"exception_id": str(exc.exception_id), "status": exc.status}


@router.post("/voice-query")
def post_staff_billing_voice(
    payload: BillingVoiceInput,
    response: Response,
    staff: StaffContext = Depends(require_permission("billing:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return handle_staff_billing_voice_query(
        db,
        hospital_id=staff.hospital.hospital_id,
        transcript=payload.transcript,
        language=payload.language,
    )


# Patient-scoped billing endpoints (authorized ONLY by active tracking session & scoped strictly to appt.appointment_id!)
@router.get("/patient/summary")
def get_patient_tracking_billing(
    response: Response,
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    hid = sess.hospital_id
    invs = db.scalars(
        select(Invoice)
        .where(Invoice.hospital_id == hid, Invoice.patient_id == appt.patient_id, Invoice.appointment_id == appt.appointment_id, Invoice.status != "voided")
        .order_by(Invoice.created_at.desc())
    ).all()
    inv_ids = [i.invoice_id for i in invs]
    charges = db.scalars(
        select(BillableCharge).where(BillableCharge.hospital_id == hid, BillableCharge.patient_id == appt.patient_id, BillableCharge.appointment_id == appt.appointment_id)
    ).all()
    pays = (
        db.scalars(select(Payment).where(Payment.hospital_id == hid, Payment.invoice_id.in_(inv_ids)).order_by(Payment.created_at.desc())).all()
        if inv_ids
        else []
    )
    refs = (
        db.scalars(select(Refund).where(Refund.hospital_id == hid, Refund.invoice_id.in_(inv_ids)).order_by(Refund.created_at.desc())).all()
        if inv_ids
        else []
    )
    return {
        "appointment_id": str(appt.appointment_id),
        "charges": [
            {"charge_id": str(c.charge_id), "source_type": c.source_type, "description": c.description, "quantity": str(c.quantity), "unit": c.unit, "net_amount": str(c.net_amount), "status": c.status}
            for c in charges
        ],
        "invoices": [_serialize_invoice(db, i) for i in invs],
        "payments": [_serialize_payment(p) for p in pays],
        "refunds": [
            {"refund_id": str(r.refund_id), "refund_reference": r.refund_reference, "amount": str(r.amount), "status": r.status}
            for r in refs
        ],
    }


@router.post("/patient/payments/order")
def post_patient_payment_order(
    payload: PaymentOrderInput,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    return create_digital_payment_order(
        db,
        settings=settings,
        hospital_id=sess.hospital_id,
        invoice_id=payload.invoice_id,
        payment_method=payload.payment_method,
        amount=payload.amount,
        actor_user_id=None,
        idempotency_key=idempotency_key,
        appointment_id=appt.appointment_id,
    )


@router.post("/patient/payments/verify")
def post_patient_payment_verify(
    payload: PaymentVerifyInput,
    response: Response,
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    pay_chk = db.get(Payment, payload.payment_id)
    if pay_chk is None or pay_chk.hospital_id != sess.hospital_id:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    inv_chk = db.get(Invoice, pay_chk.invoice_id)
    if inv_chk is None or inv_chk.appointment_id != appt.appointment_id:
        raise HTTPException(status_code=403, detail={"code": "APPOINTMENT_SCOPE_DENIED", "message": "Payment not authorized for this tracking session."})
    pay = verify_checkout_payment(
        db,
        settings=settings,
        hospital_id=sess.hospital_id,
        payment_id=payload.payment_id,
        provider_order_id=payload.provider_order_id,
        provider_payment_id=payload.provider_payment_id,
        signature=payload.signature,
    )
    return _serialize_payment(pay)


@router.get("/patient/invoices/{invoice_id}/pdf")
def get_patient_invoice_pdf(
    invoice_id: UUID,
    tracking_session: str = Query(...),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=None, settings=settings)
    inv = db.scalar(
        select(Invoice).where(
            Invoice.hospital_id == sess.hospital_id,
            Invoice.invoice_id == invoice_id,
            Invoice.patient_id == appt.patient_id,
            Invoice.appointment_id == appt.appointment_id,
        )
    )
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    pdf = render_invoice_pdf(db, hospital_id=sess.hospital_id, invoice_id=inv.invoice_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.get("/patient/payments/{payment_id}/receipt-pdf")
def get_patient_receipt_pdf(
    payment_id: UUID,
    tracking_session: str = Query(...),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=None, settings=settings)
    pay = db.scalar(select(Payment).where(Payment.hospital_id == sess.hospital_id, Payment.payment_id == payment_id))
    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    inv = db.get(Invoice, pay.invoice_id)
    if inv is None or inv.appointment_id != appt.appointment_id:
        raise HTTPException(status_code=403, detail={"code": "APPOINTMENT_SCOPE_DENIED", "message": "Receipt not authorized for this tracking session."})
    pdf = render_payment_receipt_pdf(db, hospital_id=sess.hospital_id, payment_id=pay.payment_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@router.post("/patient/voice-query")
def post_patient_billing_voice(
    payload: BillingVoiceInput,
    response: Response,
    tracking_session: str = Header(..., alias="X-Tracking-Session"),
    hospital_id: UUID | None = Header(default=None, alias="X-Hospital-ID"),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    sess, appt = _resolve_patient_tracking_context(db, tracking_session=tracking_session, hospital_id=hospital_id, settings=settings)
    return handle_patient_billing_voice_query(
        db,
        hospital_id=sess.hospital_id,
        patient_id=appt.patient_id,
        appointment_id=appt.appointment_id,
        transcript=payload.transcript,
        language=payload.language,
    )
