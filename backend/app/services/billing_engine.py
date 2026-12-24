"""Phase 7 & 7.5 invoice, payment, gateway adapter, advance, discount, refund, cashier shift, reconciliation, and double-entry ledger engine."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import (
    BillableCharge,
    BillingAccount,
    CashDrawerMovement,
    CashierShift,
    CreditNote,
    DiscountApproval,
    FinancialLedgerEntry,
    FinancialReconciliation,
    Hospital,
    Invoice,
    InvoiceAdjustment,
    InvoiceItem,
    PatientAdvance,
    Payment,
    PaymentAllocation,
    PaymentAttempt,
    PaymentWebhookEvent,
    PharmacyDispenseItem,
    ReconciliationException,
    Refund,
)
from app.services.audit import record_audit_event
from app.services.billing_pricing import (
    emit_billing_ws_event,
    get_or_create_billing_account,
    get_or_create_billing_config,
    next_billing_ref,
    parse_money,
    round_money,
)
from app.services.payment_providers import build_payment_provider


def _req_hash(payload: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _post_ledger_pair(
    db: Session,
    *,
    hospital_id: UUID,
    currency: str,
    reference_type: str,
    reference_id: UUID,
    actor_user_id: UUID | None,
    description: str,
    lines: list[tuple[str, Decimal, Decimal]],
) -> UUID:
    """Post balanced double-entry journal lines (SUM(debit) == SUM(credit))."""
    total_d = sum((d for _, d, _ in lines), Decimal("0.00"))
    total_c = sum((c for _, _, c in lines), Decimal("0.00"))
    if round_money(total_d) != round_money(total_c):
        raise HTTPException(
            status_code=500,
            detail={"code": "UNBALANCED_LEDGER_POSTING", "message": f"Debit ({total_d}) != Credit ({total_c})."},
        )
    journal_id = uuid4()
    for acct_code, debit, credit in lines:
        if debit == Decimal("0.00") and credit == Decimal("0.00"):
            continue
        db.add(
            FinancialLedgerEntry(
                hospital_id=hospital_id,
                journal_id=journal_id,
                account_code=acct_code,
                debit_amount=round_money(debit),
                credit_amount=round_money(credit),
                currency=currency,
                reference_type=reference_type,
                reference_id=reference_id,
                actor_user_id=actor_user_id,
                description=description[:300],
            )
        )
    return journal_id


def _recompute_account_balances(db: Session, *, hospital_id: UUID, patient_id: UUID) -> BillingAccount:
    acct = get_or_create_billing_account(db, hospital_id, patient_id, lock=True)
    invs = db.scalars(
        select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.patient_id == patient_id, Invoice.status != "voided")
    ).all()
    advs = db.scalars(
        select(PatientAdvance).where(PatientAdvance.hospital_id == hospital_id, PatientAdvance.patient_id == patient_id, PatientAdvance.status == "active")
    ).all()
    acct.total_billed = round_money(sum((Decimal(i.net_amount) for i in invs), Decimal("0.00")))
    acct.total_paid = round_money(sum((Decimal(i.paid_amount) for i in invs), Decimal("0.00")))
    acct.total_credited = round_money(sum((Decimal(i.credited_amount) for i in invs), Decimal("0.00")))
    acct.outstanding_balance = round_money(sum((Decimal(i.outstanding_amount) for i in invs), Decimal("0.00")))
    acct.available_advance = round_money(sum((Decimal(a.remaining_amount) for a in advs), Decimal("0.00")))
    acct.record_version += 1
    return acct


def create_and_issue_invoice(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    charge_ids: list[UUID],
    actor_user_id: UUID,
    idempotency_key: str,
    invoice_type: str = "combined",
    appointment_id: UUID | None = None,
    encounter_id: UUID | None = None,
) -> Invoice:
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key is required."})
    if not charge_ids:
        raise HTTPException(status_code=422, detail={"code": "NO_CHARGES_SELECTED", "message": "Select at least one billable charge."})

    r_hash = _req_hash({"patient_id": str(patient_id), "charge_ids": sorted(str(c) for c in charge_ids), "invoice_type": invoice_type})
    existing = db.scalar(
        select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.idempotency_key == idempotency_key.strip())
    )
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different invoice parameters."})
        return existing

    charges = db.scalars(
        select(BillableCharge)
        .where(BillableCharge.hospital_id == hospital_id, BillableCharge.charge_id.in_(charge_ids))
        .order_by(BillableCharge.charge_id.asc())
        .with_for_update()
    ).all()
    if len(charges) != len(set(charge_ids)):
        raise HTTPException(status_code=404, detail={"code": "CHARGE_NOT_FOUND", "message": "One or more billable charges were not found."})

    for ch in charges:
        if ch.patient_id != patient_id:
            raise HTTPException(status_code=422, detail={"code": "PATIENT_MISMATCH", "message": "Charge belongs to a different patient."})
        if ch.status == "price_exception":
            raise HTTPException(status_code=409, detail={"code": "PRICE_EXCEPTION_UNRESOLVED", "message": f"Resolve pricing exception on '{ch.description}' before invoicing."})
        if ch.status != "unbilled":
            raise HTTPException(status_code=409, detail={"code": "CHARGE_ALREADY_BILLED", "message": f"Charge '{ch.description}' is already '{ch.status}'."})

    cfg = get_or_create_billing_config(db, hospital_id)
    subtotal = round_money(sum((Decimal(c.gross_amount) for c in charges), Decimal("0.00")))
    tax_total = round_money(sum((Decimal(c.tax_amount) for c in charges), Decimal("0.00")))
    net_total = round_money(subtotal + tax_total)
    now = datetime.now(timezone.utc)

    inv = Invoice(
        hospital_id=hospital_id,
        patient_id=patient_id,
        appointment_id=appointment_id or charges[0].appointment_id,
        encounter_id=encounter_id or charges[0].encounter_id,
        invoice_number=next_billing_ref(db, hospital_id, "INV", "SV-INV"),
        invoice_type=invoice_type,
        status="paid" if net_total == Decimal("0.00") else "issued",
        credit_status="none",
        currency=cfg.currency,
        subtotal_amount=subtotal,
        discount_amount=Decimal("0.00"),
        tax_amount=tax_total,
        rounding_adjustment=Decimal("0.00"),
        net_amount=net_total,
        paid_amount=Decimal("0.00"),
        credited_amount=Decimal("0.00"),
        outstanding_amount=net_total,
        issued_at=now,
        issued_by_user_id=actor_user_id,
        idempotency_key=idempotency_key.strip(),
        request_hash=r_hash,
    )
    db.add(inv)
    db.flush()

    rev_consult = Decimal("0.00")
    rev_pharm = Decimal("0.00")
    rev_service = Decimal("0.00")

    for ch in charges:
        db.add(
            InvoiceItem(
                hospital_id=hospital_id,
                invoice_id=inv.invoice_id,
                charge_id=ch.charge_id,
                description=ch.description,
                quantity=ch.quantity,
                unit=ch.unit,
                unit_price=ch.unit_price,
                gross_amount=ch.gross_amount,
                discount_amount=Decimal("0.00"),
                tax_amount=ch.tax_amount,
                net_amount=ch.net_amount,
                price_snapshot=ch.price_snapshot,
            )
        )
        ch.status = "invoiced"
        if ch.source_type in {"consultation", "registration"}:
            rev_consult += Decimal(ch.gross_amount)
        elif ch.source_type == "pharmacy_dispense":
            rev_pharm += Decimal(ch.gross_amount)
        else:
            rev_service += Decimal(ch.gross_amount)

    ledger_lines: list[tuple[str, Decimal, Decimal]] = [("AR", net_total, Decimal("0.00"))]
    if rev_consult > Decimal("0.00"):
        ledger_lines.append(("REVENUE_CONSULTATION", Decimal("0.00"), rev_consult))
    if rev_pharm > Decimal("0.00"):
        ledger_lines.append(("REVENUE_PHARMACY", Decimal("0.00"), rev_pharm))
    if rev_service > Decimal("0.00"):
        ledger_lines.append(("REVENUE_SERVICE", Decimal("0.00"), rev_service))
    if tax_total > Decimal("0.00"):
        ledger_lines.append(("TAX_PAYABLE", Decimal("0.00"), tax_total))

    if net_total > Decimal("0.00"):
        _post_ledger_pair(
            db,
            hospital_id=hospital_id,
            currency=cfg.currency,
            reference_type="invoice",
            reference_id=inv.invoice_id,
            actor_user_id=actor_user_id,
            description=f"Invoice {inv.invoice_number} issued",
            lines=ledger_lines,
        )

    _recompute_account_balances(db, hospital_id=hospital_id, patient_id=patient_id)
    record_audit_event(
        db,
        "billing.invoice.issued",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_invoice",
        target_id=inv.invoice_id,
        details={"invoice_number": inv.invoice_number, "net_amount": str(net_total)},
        commit=False,
    )
    db.commit()
    emit_billing_ws_event(
        hospital_id,
        "billing.invoice_issued",
        {"invoice_id": str(inv.invoice_id), "invoice_number": inv.invoice_number, "patient_id": str(patient_id), "net_amount": str(net_total)},
        appointment_id=inv.appointment_id,
    )
    return inv


def request_discount(
    db: Session,
    *,
    hospital_id: UUID,
    invoice_id: UUID,
    actor_user_id: UUID,
    discount_type: str,
    requested_value: object,
    reason: str,
) -> DiscountApproval:
    if discount_type not in {"fixed", "percentage"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_DISCOUNT_TYPE", "message": "discount_type must be 'fixed' or 'percentage'."})
    val = parse_money(requested_value, field_name="requested_value", allow_zero=False)
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == invoice_id).with_for_update())
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    if inv.status in {"voided", "paid"}:
        raise HTTPException(status_code=409, detail={"code": "INVOICE_NOT_DISCOUNTABLE", "message": f"Cannot discount invoice in '{inv.status}' status."})

    if discount_type == "percentage":
        if val > Decimal("100.00"):
            raise HTTPException(status_code=422, detail={"code": "INVALID_PERCENTAGE", "message": "Percentage discount cannot exceed 100%."})
        computed = round_money(Decimal(inv.outstanding_amount) * val / Decimal("100"))
    else:
        computed = val

    if computed > Decimal(inv.outstanding_amount):
        raise HTTPException(status_code=422, detail={"code": "DISCOUNT_EXCEEDS_BALANCE", "message": "Discount exceeds outstanding invoice balance."})

    disc = DiscountApproval(
        hospital_id=hospital_id,
        invoice_id=inv.invoice_id,
        discount_type=discount_type,
        requested_value=val,
        computed_amount=computed,
        reason=reason.strip()[:400],
        status="pending",
        requested_by_user_id=actor_user_id,
    )
    db.add(disc)
    record_audit_event(
        db,
        "billing.discount.requested",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_invoice",
        target_id=inv.invoice_id,
        details={"computed_amount": str(computed), "reason": reason.strip()},
        commit=False,
    )
    db.commit()
    return disc


def review_discount(
    db: Session,
    *,
    hospital_id: UUID,
    discount_id: UUID,
    actor_user_id: UUID,
    approve: bool,
    note: str | None = None,
) -> DiscountApproval:
    disc = db.scalar(
        select(DiscountApproval).where(DiscountApproval.hospital_id == hospital_id, DiscountApproval.discount_id == discount_id).with_for_update()
    )
    if disc is None:
        raise HTTPException(status_code=404, detail={"code": "DISCOUNT_NOT_FOUND", "message": "Discount request not found."})
    if disc.status != "pending":
        raise HTTPException(status_code=409, detail={"code": "DISCOUNT_ALREADY_REVIEWED", "message": f"Discount is already '{disc.status}'."})
    if disc.requested_by_user_id == actor_user_id:
        raise HTTPException(status_code=403, detail={"code": "SEPARATION_OF_DUTIES", "message": "Requester cannot approve or reject their own discount."})

    now = datetime.now(timezone.utc)
    disc.reviewed_by_user_id = actor_user_id
    disc.reviewed_at = now
    disc.review_note = note

    if not approve:
        disc.status = "rejected"
        record_audit_event(
            db,
            "billing.discount.rejected",
            "success",
            hospital_id=hospital_id,
            actor_user_id=actor_user_id,
            target_type="billing_discount",
            target_id=disc.discount_id,
            details={"note": note},
            commit=False,
        )
        db.commit()
        return disc

    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == disc.invoice_id).with_for_update())
    assert inv is not None
    amt = Decimal(disc.computed_amount)
    if amt > Decimal(inv.outstanding_amount):
        raise HTTPException(status_code=409, detail={"code": "DISCOUNT_EXCEEDS_BALANCE", "message": "Outstanding balance is now less than approved discount."})

    disc.status = "approved"
    if inv.status == "draft":
        inv.discount_amount = round_money(Decimal(inv.discount_amount) + amt)
        inv.net_amount = round_money(Decimal(inv.net_amount) - amt)
        inv.outstanding_amount = round_money(Decimal(inv.outstanding_amount) - amt)
    else:
        # Issued invoice immutability: preserve original net_amount & line snapshots; record CreditNote + InvoiceAdjustment
        cn = CreditNote(
            hospital_id=hospital_id,
            invoice_id=inv.invoice_id,
            patient_id=inv.patient_id,
            credit_note_number=next_billing_ref(db, hospital_id, "CN", "SV-CN"),
            amount=amt,
            reason=f"Concession: {disc.reason}",
            status="applied",
            issued_by_user_id=actor_user_id,
        )
        db.add(cn)
        db.flush()
        db.add(
            InvoiceAdjustment(
                hospital_id=hospital_id,
                invoice_id=inv.invoice_id,
                credit_note_id=cn.credit_note_id,
                adjustment_type="concession",
                amount=amt,
                reason=disc.reason,
                status="approved",
                created_by_user_id=disc.requested_by_user_id,
                approved_by_user_id=actor_user_id,
            )
        )
        inv.credited_amount = round_money(Decimal(inv.credited_amount) + amt)
        inv.credit_status = "fully_credited" if inv.credited_amount >= Decimal(inv.net_amount) else "partially_credited"
        inv.outstanding_amount = round_money(Decimal(inv.outstanding_amount) - amt)

    if inv.outstanding_amount == Decimal("0.00"):
        inv.status = "paid"
    inv.record_version += 1

    _post_ledger_pair(
        db,
        hospital_id=hospital_id,
        currency=inv.currency,
        reference_type="discount",
        reference_id=disc.discount_id,
        actor_user_id=actor_user_id,
        description=f"Concession approved on {inv.invoice_number}",
        lines=[("DISCOUNT_EXPENSE", amt, Decimal("0.00")), ("AR", Decimal("0.00"), amt)],
    )
    _recompute_account_balances(db, hospital_id=hospital_id, patient_id=inv.patient_id)
    record_audit_event(
        db,
        "billing.discount.approved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_invoice",
        target_id=inv.invoice_id,
        details={"amount": str(amt)},
        commit=False,
    )
    db.commit()
    emit_billing_ws_event(
        hospital_id,
        "billing.balance_updated",
        {"invoice_id": str(inv.invoice_id), "outstanding_amount": str(inv.outstanding_amount)},
        appointment_id=inv.appointment_id,
    )
    return disc


def open_cashier_shift(
    db: Session,
    *,
    hospital_id: UUID,
    cashier_user_id: UUID,
    opening_cash: object,
    workstation_id: str | None = None,
) -> CashierShift:
    existing_open = db.scalar(
        select(CashierShift).where(
            CashierShift.hospital_id == hospital_id,
            CashierShift.cashier_user_id == cashier_user_id,
            CashierShift.status == "open",
        )
    )
    if existing_open is not None:
        raise HTTPException(status_code=409, detail={"code": "SHIFT_ALREADY_OPEN", "message": "Cashier already has an open shift."})
    op_amt = parse_money(opening_cash, field_name="opening_cash", allow_zero=True)
    sh = CashierShift(
        hospital_id=hospital_id,
        shift_reference=next_billing_ref(db, hospital_id, "SHF", "SV-SHF"),
        cashier_user_id=cashier_user_id,
        workstation_id=workstation_id,
        status="open",
        opening_cash=op_amt,
        expected_closing_cash=op_amt,
    )
    db.add(sh)
    db.flush()
    db.add(
        CashDrawerMovement(
            hospital_id=hospital_id,
            shift_id=sh.shift_id,
            movement_type="opening",
            signed_amount=op_amt,
            reference_type="shift",
            reference_id=sh.shift_id,
            actor_user_id=cashier_user_id,
            notes="Opening float",
        )
    )
    db.commit()
    return sh


def record_cash_drawer_movement(
    db: Session,
    *,
    hospital_id: UUID,
    shift_id: UUID,
    movement_type: str,
    amount: object,
    actor_user_id: UUID,
    notes: str,
) -> CashDrawerMovement:
    if movement_type not in {"cash_addition", "cash_removal"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_MOVEMENT_TYPE", "message": "movement_type must be 'cash_addition' or 'cash_removal'."})
    amt = parse_money(amount, field_name="amount", allow_zero=False)
    sh = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())
    if sh is None:
        raise HTTPException(status_code=404, detail={"code": "SHIFT_NOT_FOUND", "message": "Cashier shift not found."})
    if sh.status != "open":
        raise HTTPException(status_code=409, detail={"code": "SHIFT_NOT_OPEN", "message": "Cannot record drawer movement on a closed shift."})
    if sh.cashier_user_id != actor_user_id:
        raise HTTPException(status_code=403, detail={"code": "SHIFT_OWNERSHIP_MISMATCH", "message": "Only the shift owner can record drawer movements."})

    signed = amt if movement_type == "cash_addition" else -amt
    if Decimal(sh.expected_closing_cash) + signed < Decimal("0.00"):
        raise HTTPException(status_code=409, detail={"code": "INSUFFICIENT_DRAWER_CASH", "message": "Drawer removal exceeds expected cash."})
    sh.expected_closing_cash = round_money(Decimal(sh.expected_closing_cash) + signed)
    mv = CashDrawerMovement(
        hospital_id=hospital_id,
        shift_id=sh.shift_id,
        movement_type=movement_type,
        signed_amount=signed,
        reference_type="manual_drawer",
        reference_id=sh.shift_id,
        actor_user_id=actor_user_id,
        notes=notes.strip()[:300],
    )
    db.add(mv)
    db.commit()
    return mv


def close_cashier_shift(
    db: Session,
    *,
    hospital_id: UUID,
    shift_id: UUID,
    actor_user_id: UUID,
    actual_counted_cash: object,
    variance_explanation: str | None = None,
) -> CashierShift:
    sh = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())
    if sh is None:
        raise HTTPException(status_code=404, detail={"code": "SHIFT_NOT_FOUND", "message": "Cashier shift not found."})
    if sh.status != "open":
        raise HTTPException(status_code=409, detail={"code": "SHIFT_NOT_OPEN", "message": f"Shift is '{sh.status}'."})
    counted = parse_money(actual_counted_cash, field_name="actual_counted_cash", allow_zero=True)
    mvs_sum = db.scalar(
        select(func.coalesce(func.sum(CashDrawerMovement.signed_amount), 0)).where(CashDrawerMovement.shift_id == sh.shift_id)
    )
    expected = round_money(Decimal(str(mvs_sum or 0)))
    variance = round_money(counted - expected)
    if variance != Decimal("0.00") and (not variance_explanation or len(variance_explanation.strip()) < 5):
        raise HTTPException(
            status_code=422,
            detail={"code": "VARIANCE_EXPLANATION_REQUIRED", "message": "Explain cash drawer variance (min 5 chars)."},
        )
    sh.expected_closing_cash = expected
    sh.actual_counted_cash = counted
    sh.variance_amount = variance
    sh.variance_explanation = variance_explanation.strip()[:400] if variance_explanation else None
    sh.status = "closed"
    sh.closed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "billing.shift.closed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="cashier_shift",
        target_id=sh.shift_id,
        details={"expected": str(expected), "counted": str(counted), "variance": str(variance)},
        commit=False,
    )
    db.commit()
    emit_billing_ws_event(hospital_id, "billing.shift_closed", {"shift_id": str(sh.shift_id), "variance": str(variance)})
    return sh


def review_closed_shift(
    db: Session,
    *,
    hospital_id: UUID,
    shift_id: UUID,
    actor_user_id: UUID,
) -> CashierShift:
    sh = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())
    if sh is None:
        raise HTTPException(status_code=404, detail={"code": "SHIFT_NOT_FOUND", "message": "Cashier shift not found."})
    if sh.status != "closed":
        raise HTTPException(status_code=409, detail={"code": "SHIFT_NOT_CLOSED", "message": "Only closed shifts can be reviewed."})
    if sh.cashier_user_id == actor_user_id:
        raise HTTPException(status_code=403, detail={"code": "SEPARATION_OF_DUTIES", "message": "Cashier cannot review their own shift."})
    sh.status = "reviewed"
    sh.reviewed_by_user_id = actor_user_id
    sh.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    return sh


def _resolve_open_cash_shift(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID | None,
    shift_id: UUID | None,
) -> CashierShift:
    if shift_id is not None:
        sh = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())
        if sh is None or sh.status != "open":
            raise HTTPException(status_code=409, detail={"code": "SHIFT_NOT_OPEN", "message": "Provided cashier shift is not open."})
        if actor_user_id is not None and sh.cashier_user_id != actor_user_id:
            raise HTTPException(status_code=403, detail={"code": "SHIFT_OWNERSHIP_MISMATCH", "message": "Cannot post cash to another cashier's shift."})
        return sh
    if actor_user_id is not None:
        sh = db.scalar(
            select(CashierShift)
            .where(CashierShift.hospital_id == hospital_id, CashierShift.cashier_user_id == actor_user_id, CashierShift.status == "open")
            .with_for_update()
        )
        if sh is not None:
            return sh
    raise HTTPException(status_code=409, detail={"code": "OPEN_SHIFT_REQUIRED", "message": "An open cashier shift is required for cash operations."})


def _apply_confirmed_payment_to_invoice(
    db: Session,
    *,
    pay: Payment,
    inv: Invoice,
    actor_user_id: UUID | None,
    shift: CashierShift | None,
) -> None:
    amt = Decimal(pay.amount)
    if amt > Decimal(inv.outstanding_amount):
        raise HTTPException(status_code=409, detail={"code": "OVERPAYMENT_NOT_ALLOWED", "message": f"Payment ({amt}) exceeds outstanding balance ({inv.outstanding_amount})."})

    now = datetime.now(timezone.utc)
    pay.status = "confirmed"
    pay.confirmed_at = now
    if not pay.receipt_number:
        pay.receipt_number = next_billing_ref(db, pay.hospital_id, "RCT", "SV-RCT")

    db.add(
        PaymentAllocation(
            hospital_id=pay.hospital_id,
            payment_id=pay.payment_id,
            invoice_id=inv.invoice_id,
            allocated_amount=amt,
        )
    )
    inv.paid_amount = round_money(Decimal(inv.paid_amount) + amt)
    inv.outstanding_amount = round_money(Decimal(inv.outstanding_amount) - amt)
    inv.status = "paid" if inv.outstanding_amount == Decimal("0.00") else "partially_paid"
    inv.record_version += 1

    if shift is not None:
        if pay.payment_method == "cash":
            shift.cash_collected = round_money(Decimal(shift.cash_collected) + amt)
            shift.expected_closing_cash = round_money(Decimal(shift.expected_closing_cash) + amt)
            db.add(
                CashDrawerMovement(
                    hospital_id=pay.hospital_id,
                    shift_id=shift.shift_id,
                    movement_type="collection",
                    signed_amount=amt,
                    reference_type="payment",
                    reference_id=pay.payment_id,
                    actor_user_id=actor_user_id,
                    notes=f"Cash payment {pay.receipt_number}",
                )
            )
        elif pay.payment_method in {"upi", "card", "bank_transfer", "payment_link"}:
            shift.digital_collected = round_money(Decimal(shift.digital_collected) + amt)

    if pay.payment_method == "cash":
        debit_acct = "CASH"
    elif pay.payment_method == "advance":
        debit_acct = "ADVANCE_LIABILITY"
    elif pay.payment_method == "hospital_credit":
        debit_acct = "HOSPITAL_CREDIT_EXPENSE"
    else:
        debit_acct = "DIGITAL_CLEARING"

    _post_ledger_pair(
        db,
        hospital_id=pay.hospital_id,
        currency=pay.currency,
        reference_type="payment",
        reference_id=pay.payment_id,
        actor_user_id=actor_user_id,
        description=f"Payment {pay.payment_reference} ({pay.payment_method}) for {inv.invoice_number}",
        lines=[(debit_acct, amt, Decimal("0.00")), ("AR", Decimal("0.00"), amt)],
    )
    _recompute_account_balances(db, hospital_id=pay.hospital_id, patient_id=inv.patient_id)


def collect_payment(
    db: Session,
    *,
    hospital_id: UUID,
    invoice_id: UUID,
    payment_method: str,
    amount: object,
    actor_user_id: UUID | None,
    idempotency_key: str,
    shift_id: UUID | None = None,
    simulate_pending: bool = False,
    settings: Settings | None = None,
) -> Payment:
    if payment_method not in {"cash", "upi", "card", "bank_transfer", "payment_link", "hospital_credit"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_PAYMENT_METHOD", "message": f"Unsupported payment method '{payment_method}'."})
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key is required."})

    cfg_settings = settings or get_settings()
    amt = parse_money(amount, field_name="amount", allow_zero=False)
    req_hash = _req_hash({"op": "collect_payment", "invoice_id": str(invoice_id), "method": payment_method, "amount": str(amt)})

    existing = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.idempotency_key == idempotency_key.strip()))
    if existing is not None:
        if existing.request_hash and existing.request_hash != req_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different payment parameters."})
        return existing

    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == invoice_id).with_for_update())
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    if inv.status in {"voided", "paid"}:
        raise HTTPException(status_code=409, detail={"code": "INVOICE_ALREADY_SETTLED", "message": f"Invoice is '{inv.status}'."})
    if amt > Decimal(inv.outstanding_amount):
        raise HTTPException(status_code=409, detail={"code": "OVERPAYMENT_NOT_ALLOWED", "message": f"Payment ({amt}) exceeds outstanding balance ({inv.outstanding_amount})."})

    shift: CashierShift | None = None
    if payment_method == "cash":
        shift = _resolve_open_cash_shift(db, hospital_id=hospital_id, actor_user_id=actor_user_id, shift_id=shift_id)
    elif shift_id is not None:
        shift = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())
        if shift is None or shift.status != "open":
            raise HTTPException(status_code=409, detail={"code": "SHIFT_NOT_OPEN", "message": "Provided cashier shift is not open."})

    is_gateway = payment_method in {"upi", "card", "payment_link"}
    if is_gateway:
        if cfg_settings.app_environment == "production" and simulate_pending:
            raise HTTPException(status_code=403, detail={"code": "SIMULATION_FORBIDDEN_IN_PROD", "message": "Simulated pending payments are forbidden in production."})
        provider = build_payment_provider(cfg_settings)
        if not provider.is_configured():
            raise HTTPException(
                status_code=503,
                detail={"code": "ONLINE_PAYMENT_UNAVAILABLE", "message": "Online payment gateway is disabled or unconfigured. Cash collection remains available."},
            )
        if provider.name == "razorpay" or simulate_pending:
            order_res = provider.create_order(
                amount=amt,
                currency=inv.currency,
                receipt=inv.invoice_number,
                notes={"hospital_id": str(hospital_id), "invoice_id": str(inv.invoice_id)},
            )
            pay = Payment(
                hospital_id=hospital_id,
                patient_id=inv.patient_id,
                invoice_id=inv.invoice_id,
                shift_id=shift.shift_id if shift else None,
                payment_reference=next_billing_ref(db, hospital_id, "PAY", "SV-PAY"),
                payment_method=payment_method,
                provider_name=provider.name,
                provider_order_id=order_res.provider_order_id,
                status="pending",
                amount=amt,
                refunded_amount=Decimal("0.00"),
                currency=inv.currency,
                idempotency_key=idempotency_key.strip(),
                request_hash=req_hash,
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=cfg_settings.payment_order_ttl_minutes),
                collected_by_user_id=actor_user_id,
            )
            db.add(pay)
            db.flush()
            db.add(
                PaymentAttempt(
                    hospital_id=hospital_id,
                    payment_id=pay.payment_id,
                    provider_name=provider.name,
                    provider_order_id=order_res.provider_order_id,
                    status="pending",
                    raw_status=order_res.raw_status,
                )
            )
            db.commit()
            emit_billing_ws_event(
                hospital_id,
                "billing.payment_pending",
                {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "amount": str(amt)},
                appointment_id=inv.appointment_id,
            )
            return pay

        # fake_local synchronous test capture when simulate_pending=False
        order_res = provider.create_order(
            amount=amt,
            currency=inv.currency,
            receipt=inv.invoice_number,
            notes={"hospital_id": str(hospital_id), "invoice_id": str(inv.invoice_id)},
        )
        pay = Payment(
            hospital_id=hospital_id,
            patient_id=inv.patient_id,
            invoice_id=inv.invoice_id,
            shift_id=shift.shift_id if shift else None,
            payment_reference=next_billing_ref(db, hospital_id, "PAY", "SV-PAY"),
            payment_method=payment_method,
            provider_name="fake_local",
            provider_order_id=order_res.provider_order_id,
            provider_payment_id=f"fl_pay_{uuid4().hex[:12]}",
            status="created",
            amount=amt,
            refunded_amount=Decimal("0.00"),
            currency=inv.currency,
            idempotency_key=idempotency_key.strip(),
            request_hash=req_hash,
            collected_by_user_id=actor_user_id,
        )
        db.add(pay)
        db.flush()
        db.add(
            PaymentAttempt(
                hospital_id=hospital_id,
                payment_id=pay.payment_id,
                provider_name="fake_local",
                provider_order_id=order_res.provider_order_id,
                provider_payment_id=pay.provider_payment_id,
                status="captured",
                raw_status="captured",
            )
        )
    else:
        pay = Payment(
            hospital_id=hospital_id,
            patient_id=inv.patient_id,
            invoice_id=inv.invoice_id,
            shift_id=shift.shift_id if shift else None,
            payment_reference=next_billing_ref(db, hospital_id, "PAY", "SV-PAY"),
            payment_method=payment_method,
            provider_name="offline",
            status="created",
            amount=amt,
            refunded_amount=Decimal("0.00"),
            currency=inv.currency,
            idempotency_key=idempotency_key.strip(),
            request_hash=req_hash,
            collected_by_user_id=actor_user_id,
        )
        db.add(pay)
        db.flush()

    _apply_confirmed_payment_to_invoice(db, pay=pay, inv=inv, actor_user_id=actor_user_id, shift=shift)
    record_audit_event(
        db,
        "billing.payment.confirmed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_payment",
        target_id=pay.payment_id,
        details={"receipt": pay.receipt_number, "method": payment_method, "amount": str(amt)},
        commit=False,
    )
    db.commit()
    emit_billing_ws_event(
        hospital_id,
        "billing.payment_confirmed",
        {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "receipt_number": pay.receipt_number, "amount": str(amt)},
        appointment_id=inv.appointment_id,
    )
    return pay


def create_digital_payment_order(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    invoice_id: UUID,
    payment_method: str,
    amount: object,
    actor_user_id: UUID | None,
    idempotency_key: str,
    appointment_id: UUID | None = None,
) -> dict[str, object]:
    if payment_method not in {"upi", "card", "payment_link"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_GATEWAY_METHOD", "message": "Digital payment order requires upi, card, or payment_link."})
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(status_code=422, detail={"code": "IDEMPOTENCY_KEY_REQUIRED", "message": "Idempotency-Key is required."})

    amt = parse_money(amount, field_name="amount", allow_zero=False)
    r_hash = _req_hash({"op": "digital_order", "invoice_id": str(invoice_id), "method": payment_method, "amount": str(amt)})
    existing = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.idempotency_key == idempotency_key.strip()))
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different order parameters."})
        return {
            "payment_id": str(existing.payment_id),
            "payment_reference": existing.payment_reference,
            "provider_name": existing.provider_name,
            "provider_order_id": existing.provider_order_id,
            "amount": str(existing.amount),
            "currency": existing.currency,
            "status": existing.status,
            "checkout_key_id": settings.razorpay_key_id if existing.provider_name == "razorpay" else None,
        }

    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == invoice_id).with_for_update())
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    if appointment_id is not None and inv.appointment_id != appointment_id:
        raise HTTPException(status_code=403, detail={"code": "APPOINTMENT_SCOPE_DENIED", "message": "Invoice does not belong to this appointment."})
    if inv.status in {"voided", "paid"}:
        raise HTTPException(status_code=409, detail={"code": "INVOICE_ALREADY_SETTLED", "message": f"Invoice is '{inv.status}'."})
    if amt > Decimal(inv.outstanding_amount):
        raise HTTPException(status_code=409, detail={"code": "OVERPAYMENT_NOT_ALLOWED", "message": "Amount exceeds invoice outstanding balance."})

    provider = build_payment_provider(settings)
    pay = Payment(
        hospital_id=hospital_id,
        patient_id=inv.patient_id,
        invoice_id=inv.invoice_id,
        payment_reference=next_billing_ref(db, hospital_id, "PAY", "SV-PAY"),
        payment_method=payment_method,
        provider_name=provider.name,
        status="created",
        amount=amt,
        refunded_amount=Decimal("0.00"),
        currency=inv.currency,
        idempotency_key=idempotency_key.strip(),
        request_hash=r_hash,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.payment_order_ttl_minutes),
        collected_by_user_id=actor_user_id,
    )
    db.add(pay)
    db.flush()

    order_res = provider.create_order(
        amount=amt,
        currency=inv.currency,
        receipt=inv.invoice_number,
        notes={"hospital_id": str(hospital_id), "invoice_id": str(inv.invoice_id), "payment_id": str(pay.payment_id)},
    )
    pay.provider_order_id = order_res.provider_order_id
    pay.status = "pending"
    db.add(
        PaymentAttempt(
            hospital_id=hospital_id,
            payment_id=pay.payment_id,
            provider_name=provider.name,
            provider_order_id=order_res.provider_order_id,
            status="pending",
            raw_status=order_res.raw_status,
        )
    )
    db.commit()
    emit_billing_ws_event(
        hospital_id,
        "billing.payment_pending",
        {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "amount": str(amt)},
        appointment_id=inv.appointment_id,
    )
    return {
        "payment_id": str(pay.payment_id),
        "payment_reference": pay.payment_reference,
        "provider_name": provider.name,
        "provider_order_id": order_res.provider_order_id,
        "amount": str(pay.amount),
        "currency": pay.currency,
        "status": pay.status,
        "checkout_key_id": order_res.checkout_key_id,
    }


def _converge_gateway_payment_status(
    db: Session,
    *,
    pay: Payment,
    inv: Invoice,
    target_status: str,
    provider_payment_id: str | None,
) -> None:
    if provider_payment_id and not pay.provider_payment_id:
        pay.provider_payment_id = provider_payment_id

    if target_status == "captured":
        if pay.status in {"confirmed", "partially_refunded", "refunded"}:
            return
        shift = db.get(CashierShift, pay.shift_id) if pay.shift_id else None
        if Decimal(pay.amount) > Decimal(inv.outstanding_amount):
            excess = round_money(Decimal(pay.amount) - Decimal(inv.outstanding_amount))
            if Decimal(inv.outstanding_amount) > Decimal("0.00"):
                pay.amount = Decimal(inv.outstanding_amount)
                _apply_confirmed_payment_to_invoice(db, pay=pay, inv=inv, actor_user_id=None, shift=shift)
            else:
                pay.status = "confirmed"
                pay.confirmed_at = datetime.now(timezone.utc)
                if not pay.receipt_number:
                    pay.receipt_number = next_billing_ref(db, pay.hospital_id, "RCT", "SV-RCT")
            adv = PatientAdvance(
                hospital_id=pay.hospital_id,
                patient_id=pay.patient_id,
                advance_reference=next_billing_ref(db, pay.hospital_id, "ADV", "SV-ADV"),
                receipt_number=next_billing_ref(db, pay.hospital_id, "RCT", "SV-RCT"),
                payment_method=pay.payment_method,
                amount=excess,
                remaining_amount=excess,
                status="active",
                idempotency_key=f"overpay:{pay.payment_id}",
                request_hash=_req_hash({"op": "overpay", "payment_id": str(pay.payment_id)}),
            )
            db.add(adv)
            _post_ledger_pair(
                db,
                hospital_id=pay.hospital_id,
                currency=pay.currency,
                reference_type="overpayment_advance",
                reference_id=pay.payment_id,
                actor_user_id=None,
                description=f"Late/excess payment credited as advance {adv.advance_reference}",
                lines=[("DIGITAL_CLEARING", excess, Decimal("0.00")), ("ADVANCE_LIABILITY", Decimal("0.00"), excess)],
            )
            _recompute_account_balances(db, hospital_id=pay.hospital_id, patient_id=pay.patient_id)
        else:
            _apply_confirmed_payment_to_invoice(db, pay=pay, inv=inv, actor_user_id=None, shift=shift)
    elif target_status == "authorized":
        if pay.status in {"created", "pending"}:
            pay.status = "authorized"
    elif target_status in {"failed", "cancelled"}:
        # Never regress a confirmed payment
        if pay.status not in {"confirmed", "partially_refunded", "refunded"}:
            pay.status = target_status


def verify_checkout_payment(
    db: Session,
    *,
    settings: Settings,
    hospital_id: UUID,
    payment_id: UUID,
    provider_order_id: str,
    provider_payment_id: str,
    signature: str,
) -> Payment:
    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == payment_id).with_for_update())
    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    if pay.status in {"confirmed", "partially_refunded", "refunded"}:
        return pay
    if pay.provider_order_id and pay.provider_order_id != provider_order_id:
        raise HTTPException(status_code=422, detail={"code": "ORDER_MISMATCH", "message": "Order ID does not match payment."})

    provider = build_payment_provider(settings)
    if not provider.verify_checkout_signature(
        provider_order_id=provider_order_id,
        provider_payment_id=provider_payment_id,
        signature=signature,
    ):
        raise HTTPException(status_code=400, detail={"code": "INVALID_PAYMENT_SIGNATURE", "message": "Checkout signature verification failed."})

    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == pay.invoice_id).with_for_update())
    assert inv is not None
    if provider.name == "razorpay":
        gp = provider.fetch_payment(provider_payment_id=provider_payment_id)
        if gp.status == "authorized":
            gp = provider.capture_payment(provider_payment_id=provider_payment_id, amount=Decimal(pay.amount), currency=pay.currency)
        target_status = gp.status
    else:
        target_status = "captured"

    db.add(
        PaymentAttempt(
            hospital_id=hospital_id,
            payment_id=pay.payment_id,
            provider_name=provider.name,
            provider_order_id=provider_order_id,
            provider_payment_id=provider_payment_id,
            status=target_status,
            raw_status=target_status,
        )
    )
    _converge_gateway_payment_status(db, pay=pay, inv=inv, target_status=target_status, provider_payment_id=provider_payment_id)
    db.commit()
    if pay.status == "confirmed":
        emit_billing_ws_event(
            hospital_id,
            "billing.payment_confirmed",
            {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "receipt_number": pay.receipt_number},
            appointment_id=inv.appointment_id,
        )
    return pay


def process_gateway_webhook(
    db: Session,
    *,
    settings: Settings,
    provider_name: str,
    raw_body: bytes,
    headers: dict[str, str],
) -> dict[str, object]:
    """Authentic raw-body webhook handler supporting out-of-order & duplicate delivery."""
    if settings.app_environment == "production" and provider_name == "fake_local":
        raise HTTPException(status_code=403, detail={"code": "FAKE_PROVIDER_FORBIDDEN", "message": "fake_local webhooks forbidden in production."})
    if provider_name != settings.payment_provider:
        raise HTTPException(status_code=400, detail={"code": "PROVIDER_MISMATCH", "message": f"Active payment provider is '{settings.payment_provider}'."})

    provider = build_payment_provider(settings)
    sig = headers.get("x-razorpay-signature") or headers.get("X-Razorpay-Signature") or headers.get("x-fake-signature") or ""
    if not provider.verify_webhook_signature(raw_body=raw_body, signature=sig):
        raise HTTPException(status_code=400, detail={"code": "INVALID_WEBHOOK_SIGNATURE", "message": "Webhook signature verification failed."})

    parsed = provider.parse_webhook(raw_body=raw_body, headers={k.lower(): v for k, v in headers.items()})

    # Locate Payment or Refund
    pay: Payment | None = None
    ref: Refund | None = None
    if parsed.provider_refund_id:
        ref = db.scalar(select(Refund).where(Refund.provider_refund_id == parsed.provider_refund_id).with_for_update())
    if ref is None and parsed.payment_id:
        try:
            pay = db.scalar(select(Payment).where(Payment.payment_id == UUID(parsed.payment_id)).with_for_update())
        except ValueError:
            pay = None
    if pay is None and parsed.provider_order_id:
        pay = db.scalar(select(Payment).where(Payment.provider_order_id == parsed.provider_order_id).with_for_update())
    if pay is None and parsed.provider_payment_id:
        pay = db.scalar(select(Payment).where(Payment.provider_payment_id == parsed.provider_payment_id).with_for_update())

    if ref is not None:
        existing_evt = db.scalar(
            select(PaymentWebhookEvent).where(
                PaymentWebhookEvent.hospital_id == ref.hospital_id,
                PaymentWebhookEvent.provider_name == provider_name,
                PaymentWebhookEvent.provider_event_id == parsed.provider_event_id,
            )
        )
        if existing_evt is not None:
            return {"status": "duplicate_ignored", "refund_id": str(ref.refund_id)}
        pay_ref = db.scalar(select(Payment).where(Payment.hospital_id == ref.hospital_id, Payment.payment_id == ref.payment_id).with_for_update())
        inv_ref = db.scalar(select(Invoice).where(Invoice.hospital_id == ref.hospital_id, Invoice.invoice_id == ref.invoice_id).with_for_update())
        if parsed.hospital_id and str(ref.hospital_id) != parsed.hospital_id:
            raise HTTPException(status_code=403, detail={"code": "HOSPITAL_MISMATCH", "message": "Webhook hospital mismatch."})
        if parsed.provider_payment_id and pay_ref and pay_ref.provider_payment_id and parsed.provider_payment_id != pay_ref.provider_payment_id:
            raise HTTPException(status_code=422, detail={"code": "WEBHOOK_PAYMENT_MISMATCH", "message": "Webhook payment mismatch for refund."})
        if parsed.amount_paise is not None:
            expected_ref_paise = int((Decimal(ref.amount) * Decimal("100")).quantize(Decimal("1")))
            if parsed.amount_paise != expected_ref_paise:
                raise HTTPException(status_code=422, detail={"code": "WEBHOOK_AMOUNT_MISMATCH", "message": "Webhook refund amount mismatch."})
        if parsed.currency and inv_ref and parsed.currency.upper() != inv_ref.currency.upper():
            raise HTTPException(status_code=422, detail={"code": "WEBHOOK_CURRENCY_MISMATCH", "message": "Webhook refund currency mismatch."})
        db.add(
            PaymentWebhookEvent(
                hospital_id=ref.hospital_id,
                provider_name=provider_name,
                provider_event_id=parsed.provider_event_id,
                event_type=parsed.event_type,
                payload_json=parsed.sanitized_payload,
            )
        )
        if parsed.status == "refund_processed":
            if ref.status in {"failed", "rejected", "cancelled"}:
                from app.services.billing_pricing import get_hospital_business_date
                recon = FinancialReconciliation(
                    hospital_id=ref.hospital_id,
                    reconciliation_date=get_hospital_business_date(db, ref.hospital_id),
                    status="discrepancy",
                    total_invoiced=Decimal("0.00"),
                    total_collected=Decimal("0.00"),
                    total_refunded=Decimal("0.00"),
                    total_outstanding=Decimal("0.00"),
                    discrepancies_json=[{"type": "late_refund_webhook_after_failure", "refund_id": str(ref.refund_id)}],
                    run_by_user_id=None,
                )
                db.add(recon)
                db.flush()
                db.add(
                    ReconciliationException(
                        hospital_id=ref.hospital_id,
                        reconciliation_id=recon.reconciliation_id,
                        exception_type="late_refund_webhook_after_failure",
                        severity="high",
                        reference_type="refund",
                        reference_id=ref.refund_id,
                        expected_value=ref.status,
                        actual_value="refund_processed",
                        description=f"Provider confirmed refund {ref.refund_reference} after local status '{ref.status}'.",
                    )
                )
                db.commit()
                return {"status": "exception_recorded", "refund_id": str(ref.refund_id)}
            confirm_refund(
                db,
                hospital_id=ref.hospital_id,
                refund_id=ref.refund_id,
                actor_user_id=None,
                provider_confirmed=True,
                provider_refund_id=parsed.provider_refund_id,
                _already_locked=True,
            )
        elif parsed.status == "refund_failed":
            fail_refund(db, hospital_id=ref.hospital_id, refund_id=ref.refund_id, reason="Provider refund failed via webhook", _already_locked=True)
        else:
            db.commit()
        return {"status": "processed", "refund_id": str(ref.refund_id)}

    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Matching payment record not found."})
    if parsed.hospital_id and str(pay.hospital_id) != parsed.hospital_id:
        raise HTTPException(status_code=403, detail={"code": "HOSPITAL_MISMATCH", "message": "Webhook hospital mismatch."})

    existing_evt = db.scalar(
        select(PaymentWebhookEvent).where(
            PaymentWebhookEvent.hospital_id == pay.hospital_id,
            PaymentWebhookEvent.provider_name == provider_name,
            PaymentWebhookEvent.provider_event_id == parsed.provider_event_id,
        )
    )
    if existing_evt is not None:
        return {"status": "duplicate_ignored", "payment_id": str(pay.payment_id), "payment_status": pay.status}

    if parsed.amount_paise is not None:
        expected_paise = int((Decimal(pay.amount) * Decimal("100")).quantize(Decimal("1")))
        if parsed.amount_paise != expected_paise:
            raise HTTPException(status_code=422, detail={"code": "WEBHOOK_AMOUNT_MISMATCH", "message": "Webhook amount mismatch."})

    db.add(
        PaymentWebhookEvent(
            hospital_id=pay.hospital_id,
            provider_name=provider_name,
            provider_event_id=parsed.provider_event_id,
            event_type=parsed.event_type,
            payload_json=parsed.sanitized_payload,
        )
    )
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == pay.hospital_id, Invoice.invoice_id == pay.invoice_id).with_for_update())
    assert inv is not None
    _converge_gateway_payment_status(db, pay=pay, inv=inv, target_status=parsed.status, provider_payment_id=parsed.provider_payment_id)
    db.commit()
    if pay.status == "confirmed":
        emit_billing_ws_event(
            pay.hospital_id,
            "billing.payment_confirmed",
            {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "receipt_number": pay.receipt_number},
            appointment_id=inv.appointment_id,
        )
    return {"status": "processed", "payment_id": str(pay.payment_id), "payment_status": pay.status}


def process_payment_webhook(
    db: Session,
    *,
    hospital_id: UUID,
    provider_name: str,
    provider_event_id: str,
    event_type: str,
    payment_id: UUID,
    provider_status: str,
    amount: object,
    payload: dict[str, object],
    settings: Settings | None = None,
) -> Payment:
    """Dev/Test-only explicit webhook simulator helper (rejected in production)."""
    cfg = settings or get_settings()
    if cfg.app_environment == "production":
        raise HTTPException(status_code=403, detail={"code": "SIMULATION_FORBIDDEN_IN_PROD", "message": "Simulated webhooks are forbidden in production."})

    existing_evt = db.scalar(
        select(PaymentWebhookEvent).where(
            PaymentWebhookEvent.hospital_id == hospital_id,
            PaymentWebhookEvent.provider_name == provider_name,
            PaymentWebhookEvent.provider_event_id == provider_event_id,
        )
    )
    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == payment_id).with_for_update())
    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    if existing_evt is not None:
        return pay

    amt = parse_money(amount, field_name="amount", allow_zero=False)
    if amt != Decimal(pay.amount):
        raise HTTPException(status_code=422, detail={"code": "WEBHOOK_AMOUNT_MISMATCH", "message": "Webhook amount does not match payment record."})

    db.add(
        PaymentWebhookEvent(
            hospital_id=hospital_id,
            provider_name=provider_name,
            provider_event_id=provider_event_id,
            event_type=event_type,
            payload_json={"event": event_type, "status": provider_status},
        )
    )
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == pay.invoice_id).with_for_update())
    assert inv is not None
    mapped = "captured" if provider_status in {"captured", "confirmed", "succeeded"} else provider_status
    _converge_gateway_payment_status(db, pay=pay, inv=inv, target_status=mapped, provider_payment_id=pay.provider_payment_id)
    db.commit()
    if pay.status == "confirmed":
        emit_billing_ws_event(
            hospital_id,
            "billing.payment_confirmed",
            {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id), "receipt_number": pay.receipt_number},
            appointment_id=inv.appointment_id,
        )
    elif pay.status in {"failed", "cancelled"}:
        emit_billing_ws_event(hospital_id, "billing.payment_failed", {"payment_id": str(pay.payment_id), "invoice_id": str(inv.invoice_id)}, appointment_id=inv.appointment_id)
    return pay


def reconcile_pending_payments(db: Session, *, settings: Settings, hospital_id: UUID | None = None) -> dict[str, int]:
    """Durable reconciliation of pending gateway payments and pending_provider refunds."""
    provider = build_payment_provider(settings)
    if not provider.is_configured():
        return {"checked": 0, "confirmed": 0, "expired": 0, "refunds_checked": 0, "refunds_confirmed": 0, "refunds_failed": 0, "refund_errors": 0}
    now = datetime.now(timezone.utc)
    stmt = select(Payment).where(Payment.status.in_(["pending", "authorized"]), Payment.provider_name == provider.name)
    if hospital_id is not None:
        stmt = stmt.where(Payment.hospital_id == hospital_id)
    pending_pays = db.scalars(stmt.limit(50)).all()
    confirmed = 0
    expired = 0
    for p in pending_pays:
        pay = db.scalar(select(Payment).where(Payment.payment_id == p.payment_id).with_for_update())
        if pay is None or pay.status not in {"pending", "authorized"}:
            continue
        inv = db.scalar(select(Invoice).where(Invoice.invoice_id == pay.invoice_id).with_for_update())
        if inv is None:
            continue
        if provider.name == "razorpay" and pay.provider_order_id:
            try:
                attempts = provider.fetch_order_payments(provider_order_id=pay.provider_order_id)
            except (httpx.TimeoutException, httpx.RequestError, HTTPException):
                attempts = []
            cap = next((a for a in attempts if a.status == "captured"), None)
            if cap is not None:
                _converge_gateway_payment_status(db, pay=pay, inv=inv, target_status="captured", provider_payment_id=cap.provider_payment_id)
                confirmed += 1
                continue
        if pay.expires_at and pay.expires_at <= now and pay.status == "pending":
            pay.status = "expired"
            expired += 1
    db.commit()

    ref_stmt = select(Refund).where(Refund.status == "pending_provider", Refund.provider_refund_id.is_not(None))
    if hospital_id is not None:
        ref_stmt = ref_stmt.where(Refund.hospital_id == hospital_id)
    pending_refs = db.scalars(ref_stmt.limit(50)).all()
    refunds_confirmed = 0
    refunds_failed = 0
    refund_errors = 0
    stale_cutoff = now - timedelta(minutes=max(int(getattr(settings, "payment_order_ttl_minutes", 30) or 30), 60))
    for r in pending_refs:
        ref = db.scalar(select(Refund).where(Refund.refund_id == r.refund_id).with_for_update())
        if ref is None or ref.status != "pending_provider" or not ref.provider_refund_id:
            continue
        pay = db.scalar(select(Payment).where(Payment.hospital_id == ref.hospital_id, Payment.payment_id == ref.payment_id).with_for_update())
        inv = db.scalar(select(Invoice).where(Invoice.hospital_id == ref.hospital_id, Invoice.invoice_id == ref.invoice_id).with_for_update())
        if pay is None or inv is None:
            continue
        try:
            gres = provider.fetch_refund(provider_refund_id=ref.provider_refund_id)
        except (httpx.TimeoutException, httpx.RequestError, HTTPException) as exc:
            refund_errors += 1
            if ref.processed_at and ref.processed_at <= stale_cutoff:
                existing_exc = db.scalar(
                    select(ReconciliationException).where(
                        ReconciliationException.hospital_id == ref.hospital_id,
                        ReconciliationException.reference_type == "refund",
                        ReconciliationException.reference_id == ref.refund_id,
                        ReconciliationException.status == "open",
                    )
                )
                if existing_exc is None:
                    from app.services.billing_pricing import get_hospital_business_date
                    recon = FinancialReconciliation(
                        hospital_id=ref.hospital_id,
                        reconciliation_date=get_hospital_business_date(db, ref.hospital_id, now),
                        status="discrepancy",
                        total_invoiced=Decimal("0.00"),
                        total_collected=Decimal("0.00"),
                        total_refunded=Decimal("0.00"),
                        total_outstanding=Decimal("0.00"),
                        discrepancies_json=[{"type": "refund_recovery_stale", "refund_id": str(ref.refund_id)}],
                        run_by_user_id=None,
                    )
                    db.add(recon)
                    db.flush()
                    db.add(
                        ReconciliationException(
                            hospital_id=ref.hospital_id,
                            reconciliation_id=recon.reconciliation_id,
                            exception_type="refund_recovery_stale",
                            severity="high",
                            reference_type="refund",
                            reference_id=ref.refund_id,
                            expected_value="confirmed_or_failed",
                            actual_value="pending_provider",
                            description=f"Refund {ref.refund_reference} recovery failed: {str(exc)[:180]}",
                        )
                    )
                    db.commit()
            continue
        expected_paise = int((Decimal(ref.amount) * Decimal("100")).quantize(Decimal("1")))
        if gres.status == "confirmed":
            if gres.amount_paise and gres.amount_paise != expected_paise:
                refund_errors += 1
                continue
            if gres.provider_payment_id and pay.provider_payment_id and gres.provider_payment_id != pay.provider_payment_id:
                refund_errors += 1
                continue
            confirm_refund(
                db,
                hospital_id=ref.hospital_id,
                refund_id=ref.refund_id,
                actor_user_id=None,
                provider_confirmed=True,
                provider_refund_id=gres.provider_refund_id,
                _already_locked=True,
            )
            refunds_confirmed += 1
        elif gres.status == "failed":
            fail_refund(db, hospital_id=ref.hospital_id, refund_id=ref.refund_id, reason="Provider refund failed during background recovery", _already_locked=True)
            refunds_failed += 1
    return {
        "checked": len(pending_pays),
        "confirmed": confirmed,
        "expired": expired,
        "refunds_checked": len(pending_refs),
        "refunds_confirmed": refunds_confirmed,
        "refunds_failed": refunds_failed,
        "refund_errors": refund_errors,
    }


def collect_patient_advance(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    amount: object,
    payment_method: str,
    actor_user_id: UUID,
    idempotency_key: str,
    shift_id: UUID | None = None,
) -> PatientAdvance:
    amt = parse_money(amount, field_name="amount", allow_zero=False)
    r_hash = _req_hash({"op": "collect_advance", "patient_id": str(patient_id), "method": payment_method, "amount": str(amt)})
    existing = db.scalar(
        select(PatientAdvance).where(PatientAdvance.hospital_id == hospital_id, PatientAdvance.idempotency_key == idempotency_key.strip())
    )
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different advance parameters."})
        return existing

    shift: CashierShift | None = None
    if payment_method == "cash":
        shift = _resolve_open_cash_shift(db, hospital_id=hospital_id, actor_user_id=actor_user_id, shift_id=shift_id)
    elif shift_id is not None:
        shift = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id).with_for_update())

    cfg = get_or_create_billing_config(db, hospital_id)
    adv = PatientAdvance(
        hospital_id=hospital_id,
        patient_id=patient_id,
        advance_reference=next_billing_ref(db, hospital_id, "ADV", "SV-ADV"),
        receipt_number=next_billing_ref(db, hospital_id, "RCT", "SV-RCT"),
        payment_method=payment_method,
        amount=amt,
        remaining_amount=amt,
        status="active",
        idempotency_key=idempotency_key.strip(),
        request_hash=r_hash,
        shift_id=shift.shift_id if shift else None,
        collected_by_user_id=actor_user_id,
    )
    db.add(adv)
    db.flush()
    if shift is not None and payment_method == "cash":
        shift.cash_collected = round_money(Decimal(shift.cash_collected) + amt)
        shift.expected_closing_cash = round_money(Decimal(shift.expected_closing_cash) + amt)
        db.add(
            CashDrawerMovement(
                hospital_id=hospital_id,
                shift_id=shift.shift_id,
                movement_type="advance",
                signed_amount=amt,
                reference_type="advance",
                reference_id=adv.advance_id,
                actor_user_id=actor_user_id,
                notes=f"Cash advance {adv.advance_reference}",
            )
        )

    debit_acct = "CASH" if payment_method == "cash" else "DIGITAL_CLEARING"
    _post_ledger_pair(
        db,
        hospital_id=hospital_id,
        currency=cfg.currency,
        reference_type="advance",
        reference_id=adv.advance_id,
        actor_user_id=actor_user_id,
        description=f"Patient advance {adv.advance_reference}",
        lines=[(debit_acct, amt, Decimal("0.00")), ("ADVANCE_LIABILITY", Decimal("0.00"), amt)],
    )
    _recompute_account_balances(db, hospital_id=hospital_id, patient_id=patient_id)
    db.commit()
    return adv


def apply_advance_to_invoice(
    db: Session,
    *,
    hospital_id: UUID,
    advance_id: UUID,
    invoice_id: UUID,
    amount: object,
    actor_user_id: UUID,
    idempotency_key: str,
) -> Payment:
    amt = parse_money(amount, field_name="amount", allow_zero=False)
    r_hash = _req_hash({"op": "apply_advance", "advance_id": str(advance_id), "invoice_id": str(invoice_id), "amount": str(amt)})
    existing = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.idempotency_key == idempotency_key.strip()))
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different advance application."})
        return existing

    adv = db.scalar(select(PatientAdvance).where(PatientAdvance.hospital_id == hospital_id, PatientAdvance.advance_id == advance_id).with_for_update())
    if adv is None:
        raise HTTPException(status_code=404, detail={"code": "ADVANCE_NOT_FOUND", "message": "Patient advance not found."})
    if Decimal(adv.remaining_amount) < amt:
        raise HTTPException(status_code=409, detail={"code": "INSUFFICIENT_ADVANCE", "message": f"Available advance ({adv.remaining_amount}) < {amt}."})
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == invoice_id).with_for_update())
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    if inv.patient_id != adv.patient_id:
        raise HTTPException(status_code=422, detail={"code": "PATIENT_MISMATCH", "message": "Advance belongs to a different patient."})

    adv.remaining_amount = round_money(Decimal(adv.remaining_amount) - amt)
    if adv.remaining_amount == Decimal("0.00"):
        adv.status = "exhausted"

    pay = Payment(
        hospital_id=hospital_id,
        patient_id=inv.patient_id,
        invoice_id=inv.invoice_id,
        payment_reference=next_billing_ref(db, hospital_id, "PAY", "SV-PAY"),
        payment_method="advance",
        provider_name="advance",
        status="created",
        amount=amt,
        refunded_amount=Decimal("0.00"),
        currency=inv.currency,
        idempotency_key=idempotency_key.strip(),
        request_hash=r_hash,
        collected_by_user_id=actor_user_id,
    )
    db.add(pay)
    db.flush()
    _apply_confirmed_payment_to_invoice(db, pay=pay, inv=inv, actor_user_id=actor_user_id, shift=None)
    db.commit()
    return pay


def request_refund(
    db: Session,
    *,
    hospital_id: UUID,
    payment_id: UUID,
    amount: object,
    reason: str,
    actor_user_id: UUID,
    idempotency_key: str,
    shift_id: UUID | None = None,
) -> Refund:
    amt = parse_money(amount, field_name="amount", allow_zero=False)
    r_hash = _req_hash({"op": "request_refund", "payment_id": str(payment_id), "amount": str(amt), "reason": reason.strip()})
    existing = db.scalar(select(Refund).where(Refund.hospital_id == hospital_id, Refund.idempotency_key == idempotency_key.strip()))
    if existing is not None:
        if existing.request_hash and existing.request_hash != r_hash:
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency-Key reused with different refund parameters."})
        return existing

    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == payment_id).with_for_update())
    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    if pay.status not in {"confirmed", "partially_refunded"}:
        raise HTTPException(status_code=409, detail={"code": "PAYMENT_NOT_REFUNDABLE", "message": f"Payment status is '{pay.status}'."})

    reserved_amt = db.scalar(
        select(func.coalesce(func.sum(Refund.amount), 0)).where(
            Refund.hospital_id == hospital_id,
            Refund.payment_id == pay.payment_id,
            Refund.status.in_(["requested", "approved", "pending_provider"]),
        )
    )
    rem_refundable = round_money(Decimal(pay.amount) - Decimal(pay.refunded_amount) - Decimal(str(reserved_amt or 0)))
    if amt > rem_refundable:
        raise HTTPException(status_code=409, detail={"code": "REFUND_EXCEEDS_PAYMENT", "message": f"Refund ({amt}) exceeds remaining refundable balance ({rem_refundable})."})

    ref = Refund(
        hospital_id=hospital_id,
        patient_id=pay.patient_id,
        invoice_id=pay.invoice_id,
        payment_id=pay.payment_id,
        shift_id=shift_id,
        refund_reference=next_billing_ref(db, hospital_id, "REF", "SV-REF"),
        amount=amt,
        reason=reason.strip()[:400],
        refund_method=pay.payment_method,
        status="requested",
        requested_by_user_id=actor_user_id,
        idempotency_key=idempotency_key.strip(),
        request_hash=r_hash,
    )
    db.add(ref)
    db.commit()
    emit_billing_ws_event(hospital_id, "billing.refund_requested", {"refund_id": str(ref.refund_id), "amount": str(amt)})
    return ref


def review_refund(
    db: Session,
    *,
    hospital_id: UUID,
    refund_id: UUID,
    actor_user_id: UUID,
    approve: bool,
    settings: Settings | None = None,
) -> Refund:
    ref = db.scalar(select(Refund).where(Refund.hospital_id == hospital_id, Refund.refund_id == refund_id).with_for_update())
    if ref is None:
        raise HTTPException(status_code=404, detail={"code": "REFUND_NOT_FOUND", "message": "Refund not found."})
    if ref.status != "requested":
        raise HTTPException(status_code=409, detail={"code": "REFUND_ALREADY_REVIEWED", "message": f"Refund is '{ref.status}'."})
    if ref.requested_by_user_id == actor_user_id:
        raise HTTPException(status_code=403, detail={"code": "SEPARATION_OF_DUTIES", "message": "Requester cannot approve or reject their own refund."})

    now = datetime.now(timezone.utc)
    ref.approved_by_user_id = actor_user_id
    ref.approved_at = now
    if not approve:
        ref.status = "rejected"
        db.commit()
        return ref

    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == ref.payment_id).with_for_update())
    assert pay is not None
    amt = Decimal(ref.amount)
    rem_refundable = round_money(Decimal(pay.amount) - Decimal(pay.refunded_amount))
    if amt > rem_refundable:
        raise HTTPException(status_code=409, detail={"code": "REFUND_EXCEEDS_PAYMENT", "message": "Remaining refundable balance is insufficient."})

    if ref.refund_method in {"upi", "card", "payment_link"} and pay.provider_payment_id:
        provider = build_payment_provider(settings or get_settings())
        if not provider.is_configured():
            raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_UNAVAILABLE", "message": "Payment gateway unavailable for online refund."})
        gres = provider.request_refund(
            provider_payment_id=pay.provider_payment_id,
            amount=amt,
            notes={"hospital_id": str(hospital_id), "refund_id": str(ref.refund_id)},
        )
        ref.provider_refund_id = gres.provider_refund_id
        ref.processed_at = now
        if gres.status == "confirmed":
            ref.status = "pending_provider"
            return confirm_refund(
                db,
                hospital_id=hospital_id,
                refund_id=ref.refund_id,
                actor_user_id=actor_user_id,
                provider_confirmed=True,
                provider_refund_id=gres.provider_refund_id,
                _already_locked=True,
            )
        if gres.status == "failed":
            return fail_refund(db, hospital_id=hospital_id, refund_id=ref.refund_id, reason="Provider refund rejected", _already_locked=True)
        ref.status = "pending_provider"
        db.commit()
        emit_billing_ws_event(hospital_id, "billing.refund_pending", {"refund_id": str(ref.refund_id), "amount": str(amt)})
        return ref

    ref.status = "approved"
    ref.processed_at = now
    db.commit()
    emit_billing_ws_event(hospital_id, "billing.refund_approved", {"refund_id": str(ref.refund_id), "amount": str(amt)})
    return ref


def confirm_refund(
    db: Session,
    *,
    hospital_id: UUID,
    refund_id: UUID,
    actor_user_id: UUID | None,
    shift_id: UUID | None = None,
    provider_confirmed: bool = False,
    provider_refund_id: str | None = None,
    _already_locked: bool = False,
) -> Refund:
    ref = db.scalar(select(Refund).where(Refund.hospital_id == hospital_id, Refund.refund_id == refund_id).with_for_update())
    if ref is None:
        raise HTTPException(status_code=404, detail={"code": "REFUND_NOT_FOUND", "message": "Refund not found."})
    if ref.status == "confirmed":
        return ref
    if ref.status not in {"approved", "pending_provider"}:
        raise HTTPException(status_code=409, detail={"code": "REFUND_NOT_CONFIRMABLE", "message": f"Refund in '{ref.status}' cannot be confirmed."})

    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == ref.payment_id).with_for_update())
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == ref.invoice_id).with_for_update())
    assert pay is not None and inv is not None

    is_digital_gateway = ref.refund_method in {"upi", "card", "payment_link"} and bool(pay.provider_payment_id)
    if is_digital_gateway:
        if not provider_confirmed:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "DIGITAL_REFUND_REQUIRES_PROVIDER_CONFIRMATION",
                    "message": "Digital gateway refunds require authoritative provider confirmation (webhook or recovery).",
                },
            )
        if ref.status != "pending_provider":
            raise HTTPException(status_code=409, detail={"code": "REFUND_NOT_CONFIRMABLE", "message": f"Digital refund in '{ref.status}' is not awaiting provider confirmation."})
        if provider_refund_id and ref.provider_refund_id and provider_refund_id != ref.provider_refund_id:
            raise HTTPException(status_code=409, detail={"code": "PROVIDER_REFUND_MISMATCH", "message": "Provider refund ID does not match refund record."})
    else:
        if ref.status != "approved":
            raise HTTPException(status_code=409, detail={"code": "REFUND_NOT_CONFIRMABLE", "message": f"Manual refund in '{ref.status}' must be in 'approved' state."})
    amt = Decimal(ref.amount)
    rem_refundable = round_money(Decimal(pay.amount) - Decimal(pay.refunded_amount))
    if amt > rem_refundable:
        raise HTTPException(status_code=409, detail={"code": "REFUND_EXCEEDS_PAYMENT", "message": "Remaining refundable balance is insufficient."})

    shift: CashierShift | None = None
    if ref.refund_method == "cash":
        shift = _resolve_open_cash_shift(db, hospital_id=hospital_id, actor_user_id=actor_user_id, shift_id=shift_id or ref.shift_id)
        ref.shift_id = shift.shift_id

    cn = CreditNote(
        hospital_id=hospital_id,
        invoice_id=inv.invoice_id,
        patient_id=inv.patient_id,
        credit_note_number=next_billing_ref(db, hospital_id, "CN", "SV-CN"),
        amount=amt,
        reason=ref.reason,
        status="applied",
        issued_by_user_id=actor_user_id or ref.approved_by_user_id or ref.requested_by_user_id,
    )
    db.add(cn)
    db.flush()

    now = datetime.now(timezone.utc)
    ref.credit_note_id = cn.credit_note_id
    ref.status = "confirmed"
    ref.confirmed_at = now

    pay.refunded_amount = round_money(Decimal(pay.refunded_amount) + amt)
    pay.status = "refunded" if pay.refunded_amount == Decimal(pay.amount) else "partially_refunded"

    inv.credited_amount = round_money(Decimal(inv.credited_amount) + amt)
    inv.credit_status = "fully_credited" if inv.credited_amount >= Decimal(inv.net_amount) else "partially_credited"
    inv.record_version += 1

    if shift is not None and ref.refund_method == "cash":
        shift.cash_refunded = round_money(Decimal(shift.cash_refunded) + amt)
        shift.expected_closing_cash = round_money(Decimal(shift.expected_closing_cash) - amt)
        db.add(
            CashDrawerMovement(
                hospital_id=hospital_id,
                shift_id=shift.shift_id,
                movement_type="refund",
                signed_amount=-amt,
                reference_type="refund",
                reference_id=ref.refund_id,
                actor_user_id=actor_user_id,
                notes=f"Cash refund {ref.refund_reference}",
            )
        )

    credit_acct = "CASH" if ref.refund_method == "cash" else "DIGITAL_CLEARING"
    _post_ledger_pair(
        db,
        hospital_id=hospital_id,
        currency=inv.currency,
        reference_type="refund",
        reference_id=ref.refund_id,
        actor_user_id=actor_user_id,
        description=f"Refund {ref.refund_reference} ({cn.credit_note_number})",
        lines=[("REFUND_PAYABLE", amt, Decimal("0.00")), (credit_acct, Decimal("0.00"), amt)],
    )
    _recompute_account_balances(db, hospital_id=hospital_id, patient_id=inv.patient_id)
    record_audit_event(
        db,
        "billing.refund.confirmed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_refund",
        target_id=ref.refund_id,
        details={"refund_reference": ref.refund_reference, "credit_note": cn.credit_note_number, "amount": str(amt)},
        commit=False,
    )
    db.commit()
    emit_billing_ws_event(
        hospital_id,
        "billing.refund_confirmed",
        {"refund_id": str(ref.refund_id), "invoice_id": str(inv.invoice_id), "amount": str(amt)},
        appointment_id=inv.appointment_id,
    )
    return ref


def fail_refund(
    db: Session,
    *,
    hospital_id: UUID,
    refund_id: UUID,
    reason: str,
    _already_locked: bool = False,
) -> Refund:
    ref = db.scalar(select(Refund).where(Refund.hospital_id == hospital_id, Refund.refund_id == refund_id).with_for_update())
    if ref is None:
        raise HTTPException(status_code=404, detail={"code": "REFUND_NOT_FOUND", "message": "Refund not found."})
    if ref.status == "confirmed":
        raise HTTPException(status_code=409, detail={"code": "REFUND_ALREADY_CONFIRMED", "message": "Cannot fail an already confirmed refund."})
    ref.status = "failed"
    ref.failure_reason = reason.strip()[:300]
    db.commit()
    emit_billing_ws_event(hospital_id, "billing.refund_failed", {"refund_id": str(ref.refund_id)})
    return ref


def run_financial_reconciliation(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID | None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> FinancialReconciliation:
    hosp = db.get(Hospital, hospital_id)
    tz = ZoneInfo(hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata")
    local_today = datetime.now(tz).date()
    s_date = start_date
    e_date = end_date

    start_utc = datetime.combine(s_date, time.min, tzinfo=tz).astimezone(timezone.utc) if s_date else None
    end_utc = datetime.combine(e_date, time.max, tzinfo=tz).astimezone(timezone.utc) if e_date else None

    discrepancies: list[dict[str, object]] = []

    # 1. Per-journal balance check (prevents offsetting errors across journals)
    j_rows = db.execute(
        select(
            FinancialLedgerEntry.journal_id,
            func.coalesce(func.sum(FinancialLedgerEntry.debit_amount), 0),
            func.coalesce(func.sum(FinancialLedgerEntry.credit_amount), 0),
        )
        .where(FinancialLedgerEntry.hospital_id == hospital_id)
        .group_by(FinancialLedgerEntry.journal_id)
    ).all()
    for jid, d_sum, c_sum in j_rows:
        if round_money(Decimal(str(d_sum))) != round_money(Decimal(str(c_sum))):
            discrepancies.append(
                {
                    "type": "journal_imbalance",
                    "severity": "critical",
                    "reference_type": "journal",
                    "reference_id": str(jid),
                    "expected": str(round_money(Decimal(str(d_sum)))),
                    "actual": str(round_money(Decimal(str(c_sum)))),
                    "description": f"Journal {jid} debit != credit.",
                }
            )

    # 2. Invoice equation check: net - paid - credited (excluding post-issuance refund credit notes)
    inv_stmt = select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.status != "voided")
    if start_utc and end_utc:
        inv_stmt = inv_stmt.where(Invoice.created_at >= start_utc, Invoice.created_at <= end_utc)
    invs = db.scalars(inv_stmt).all()
    for inv in invs:
        adj_credits = db.scalar(
            select(func.coalesce(func.sum(InvoiceAdjustment.amount), 0)).where(
                InvoiceAdjustment.hospital_id == hospital_id,
                InvoiceAdjustment.invoice_id == inv.invoice_id,
                InvoiceAdjustment.status == "approved",
            )
        )
        expected_out = round_money(Decimal(inv.net_amount) - Decimal(inv.paid_amount) - Decimal(str(adj_credits or 0)))
        if expected_out < Decimal("0.00"):
            expected_out = Decimal("0.00")
        if expected_out != Decimal(inv.outstanding_amount):
            discrepancies.append(
                {
                    "type": "invoice_balance_mismatch",
                    "severity": "high",
                    "reference_type": "invoice",
                    "reference_id": str(inv.invoice_id),
                    "expected": str(expected_out),
                    "actual": str(inv.outstanding_amount),
                    "description": f"Invoice {inv.invoice_number} outstanding mismatch.",
                }
            )

    # 3. Confirmed payment allocation completeness
    pay_stmt = select(Payment).where(Payment.hospital_id == hospital_id, Payment.status.in_(["confirmed", "partially_refunded", "refunded"]))
    if start_utc and end_utc:
        pay_stmt = pay_stmt.where(Payment.created_at >= start_utc, Payment.created_at <= end_utc)
    pays = db.scalars(pay_stmt).all()
    for p in pays:
        alloc_sum = db.scalar(
            select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0)).where(PaymentAllocation.payment_id == p.payment_id)
        )
        if round_money(Decimal(str(alloc_sum or 0))) != Decimal(p.amount):
            discrepancies.append(
                {
                    "type": "payment_allocation_mismatch",
                    "severity": "high",
                    "reference_type": "payment",
                    "reference_id": str(p.payment_id),
                    "expected": str(p.amount),
                    "actual": str(round_money(Decimal(str(alloc_sum or 0)))),
                    "description": f"Confirmed payment {p.payment_reference} allocation mismatch.",
                }
            )

    # 4. Unresolved pricing exceptions
    price_excs = db.scalars(select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.status == "price_exception")).all()
    for pe in price_excs:
        discrepancies.append(
            {
                "type": "missing_selling_price",
                "severity": "medium",
                "reference_type": "charge",
                "reference_id": str(pe.charge_id),
                "expected": "configured_price",
                "actual": "price_exception",
                "description": f"Unresolved pricing exception on '{pe.description}'.",
            }
        )

    # 5. Cashier shift expected closing cash vs movements
    shifts = db.scalars(select(CashierShift).where(CashierShift.hospital_id == hospital_id)).all()
    for sh in shifts:
        mv_sum = db.scalar(select(func.coalesce(func.sum(CashDrawerMovement.signed_amount), 0)).where(CashDrawerMovement.shift_id == sh.shift_id))
        if round_money(Decimal(str(mv_sum or 0))) != Decimal(sh.expected_closing_cash):
            discrepancies.append(
                {
                    "type": "cash_drawer_mismatch",
                    "severity": "high",
                    "reference_type": "cashier_shift",
                    "reference_id": str(sh.shift_id),
                    "expected": str(round_money(Decimal(str(mv_sum or 0)))),
                    "actual": str(sh.expected_closing_cash),
                    "description": f"Shift {sh.shift_reference} cash drawer mismatch.",
                }
            )

    # 6. Dispensed pharmacy items missing charges
    disp_items = db.scalars(select(PharmacyDispenseItem).where(PharmacyDispenseItem.hospital_id == hospital_id)).all()
    for di in disp_items:
        cnt = db.scalar(
            select(func.count(BillableCharge.charge_id)).where(
                BillableCharge.hospital_id == hospital_id,
                BillableCharge.source_key.like(f"disp:{di.dispense_item_id}%"),
            )
        )
        if not cnt:
            discrepancies.append(
                {
                    "type": "missing_dispense_charge",
                    "severity": "high",
                    "reference_type": "pharmacy_dispense_item",
                    "reference_id": str(di.dispense_item_id),
                    "expected": ">=1 charge",
                    "actual": "0",
                    "description": f"Pharmacy dispense item {di.dispense_item_id} has no billable charge.",
                }
            )

    total_inv = round_money(sum((Decimal(i.net_amount) for i in invs), Decimal("0.00")))
    total_out = round_money(sum((Decimal(i.outstanding_amount) for i in invs), Decimal("0.00")))
    total_col = round_money(sum((Decimal(p.amount) for p in pays), Decimal("0.00")))
    refs = db.scalars(select(Refund).where(Refund.hospital_id == hospital_id, Refund.status == "confirmed")).all()
    total_ref = round_money(sum((Decimal(r.amount) for r in refs), Decimal("0.00")))

    rec = FinancialReconciliation(
        hospital_id=hospital_id,
        reconciliation_date=e_date or local_today,
        status="balanced" if not discrepancies else "discrepancy",
        total_invoiced=total_inv,
        total_collected=total_col,
        total_refunded=total_ref,
        total_outstanding=total_out,
        discrepancies_json=discrepancies,
        run_by_user_id=actor_user_id,
    )
    db.add(rec)
    db.flush()

    for disc in discrepancies:
        db.add(
            ReconciliationException(
                hospital_id=hospital_id,
                reconciliation_id=rec.reconciliation_id,
                exception_type=str(disc["type"]),
                severity=str(disc.get("severity", "high")),
                reference_type=str(disc["reference_type"]),
                reference_id=UUID(str(disc["reference_id"])),
                expected_value=str(disc.get("expected", "")),
                actual_value=str(disc.get("actual", "")),
                description=str(disc["description"])[:400],
                status="open",
            )
        )
    db.commit()
    return rec


def resolve_reconciliation_exception(
    db: Session,
    *,
    hospital_id: UUID,
    exception_id: UUID,
    status: str,
    resolution_note: str,
    actor_user_id: UUID,
) -> ReconciliationException:
    if status not in {"under_investigation", "resolved", "approved_adjustment", "escalated"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_EXCEPTION_STATUS", "message": "Invalid exception status."})
    exc = db.scalar(
        select(ReconciliationException).where(
            ReconciliationException.hospital_id == hospital_id,
            ReconciliationException.exception_id == exception_id,
        ).with_for_update()
    )
    if exc is None:
        raise HTTPException(status_code=404, detail={"code": "EXCEPTION_NOT_FOUND", "message": "Reconciliation exception not found."})
    exc.status = status
    exc.resolution_note = resolution_note.strip()[:400]
    exc.resolved_by_user_id = actor_user_id
    exc.resolved_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "billing.reconciliation.exception_updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="reconciliation_exception",
        target_id=exc.exception_id,
        details={"status": status, "note": exc.resolution_note},
        commit=False,
    )
    db.commit()
    return exc
