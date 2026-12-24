"""Phase 7 pricing catalog, deterministic price resolution, concurrency-safe references, and charge recognition."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    BillableCharge,
    BillingAccount,
    BillingSequence,
    DispenseBatchAllocation,
    Doctor,
    Hospital,
    HospitalBillingConfig,
    InventoryBatch,
    InventoryProduct,
    MedicationSellingPrice,
    PharmacyDispense,
    PharmacyDispenseItem,
    PharmacyOrder,
    PharmacyOrderItem,
    ServiceCatalog,
    ServicePrice,
)
from app.services.audit import record_audit_event
from app.services.ws_queue import queue_ws_manager

TWO_PLACES = Decimal("0.01")


def emit_billing_ws_event(
    hospital_id: UUID,
    event_type: str,
    details: dict[str, object],
    *,
    appointment_id: UUID | None = None,
) -> None:
    queue_ws_manager.broadcast_sync(
        hospital_id,
        {"event": event_type, "hospital_id": str(hospital_id), **details},
        appointment_id=appointment_id,
    )


def parse_money(value: object, *, field_name: str = "amount", allow_zero: bool = False) -> Decimal:
    if value is None or isinstance(value, bool):
        raise HTTPException(status_code=422, detail={"code": "INVALID_AMOUNT", "message": f"Invalid monetary value for {field_name}."})
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_AMOUNT", "message": f"Invalid monetary value for {field_name}."}) from exc
    if not dec.is_finite():
        raise HTTPException(status_code=422, detail={"code": "INVALID_AMOUNT", "message": f"Non-finite monetary value for {field_name}."})
    if dec.as_tuple().exponent < -4:
        raise HTTPException(status_code=422, detail={"code": "UNSUPPORTED_PRECISION", "message": f"Unsupported decimal precision for {field_name}."})
    if allow_zero:
        if dec < Decimal("0"):
            raise HTTPException(status_code=422, detail={"code": "NEGATIVE_AMOUNT", "message": f"{field_name} cannot be negative."})
    else:
        if dec <= Decimal("0"):
            raise HTTPException(status_code=422, detail={"code": "NON_POSITIVE_AMOUNT", "message": f"{field_name} must be greater than zero."})
    return dec.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def round_money(dec: Decimal) -> Decimal:
    return dec.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def get_hospital_business_date(
    db: Session,
    hospital_id: UUID,
    now_utc: datetime | None = None,
) -> date:
    """Return the current calendar date in the hospital's configured timezone."""
    hosp = db.get(Hospital, hospital_id)
    tz_name = hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata"
    ref_utc = now_utc or datetime.now(timezone.utc)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=timezone.utc)
    return ref_utc.astimezone(ZoneInfo(tz_name)).date()


def next_billing_ref(db: Session, hospital_id: UUID, seq_key: str, prefix: str) -> str:
    yr = get_hospital_business_date(db, hospital_id).year
    seq = db.scalar(
        select(BillingSequence)
        .where(BillingSequence.hospital_id == hospital_id, BillingSequence.seq_key == seq_key, BillingSequence.seq_year == yr)
        .with_for_update()
    )
    if seq is None:
        seq = BillingSequence(hospital_id=hospital_id, seq_key=seq_key, seq_year=yr, last_value=0)
        db.add(seq)
        db.flush()
        seq = db.scalar(
            select(BillingSequence)
            .where(BillingSequence.sequence_id == seq.sequence_id)
            .with_for_update()
        )
        assert seq is not None
    seq.last_value += 1
    return f"{prefix}-{yr}-{seq.last_value:06d}"


def get_or_create_billing_config(db: Session, hospital_id: UUID) -> HospitalBillingConfig:
    cfg = db.get(HospitalBillingConfig, hospital_id)
    if cfg is None:
        cfg = HospitalBillingConfig(hospital_id=hospital_id)
        db.add(cfg)
        db.flush()
    return cfg


def get_or_create_billing_account(db: Session, hospital_id: UUID, patient_id: UUID, *, lock: bool = False) -> BillingAccount:
    stmt = select(BillingAccount).where(BillingAccount.hospital_id == hospital_id, BillingAccount.patient_id == patient_id)
    if lock:
        stmt = stmt.with_for_update()
    acct = db.scalar(stmt)
    if acct is None:
        acct = BillingAccount(hospital_id=hospital_id, patient_id=patient_id)
        db.add(acct)
        db.flush()
        if lock:
            acct = db.scalar(
                select(BillingAccount).where(BillingAccount.account_id == acct.account_id).with_for_update()
            )
            assert acct is not None
    return acct


def create_service_catalog_item(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    service_code: str,
    display_name: str,
    category: str,
    tax_classification: str | None = None,
) -> ServiceCatalog:
    code = service_code.strip().upper()
    existing = db.scalar(select(ServiceCatalog).where(ServiceCatalog.hospital_id == hospital_id, ServiceCatalog.service_code == code))
    if existing is not None:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_SERVICE_CODE", "message": f"Service code '{code}' already exists."})
    svc = ServiceCatalog(
        hospital_id=hospital_id,
        service_code=code,
        display_name=display_name.strip(),
        category=category,
        tax_classification=tax_classification,
        is_active=True,
    )
    db.add(svc)
    record_audit_event(
        db,
        "billing.service.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_service",
        target_id=svc.service_id,
        details={"service_code": code, "category": category},
        commit=False,
    )
    db.commit()
    return svc


def set_service_price(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    service_id: UUID,
    unit_price: object,
    department_id: UUID | None = None,
    doctor_id: UUID | None = None,
    tax_rate: object = "0.00",
    effective_from: date | None = None,
    effective_to: date | None = None,
    now_utc: datetime | None = None,
) -> ServicePrice:
    svc = db.scalar(select(ServiceCatalog).where(ServiceCatalog.hospital_id == hospital_id, ServiceCatalog.service_id == service_id))
    if svc is None:
        raise HTTPException(status_code=404, detail={"code": "SERVICE_NOT_FOUND", "message": "Service catalog item not found."})
    amt = parse_money(unit_price, field_name="unit_price", allow_zero=True)
    tx = parse_money(tax_rate, field_name="tax_rate", allow_zero=True)
    eff_from = effective_from or get_hospital_business_date(db, hospital_id, now_utc)
    if effective_to is not None and effective_to < eff_from:
        raise HTTPException(status_code=422, detail={"code": "INVALID_DATE_RANGE", "message": "effective_to cannot precede effective_from."})

    # Deactivate overlapping active rule at same specificity
    prev_rows = db.scalars(
        select(ServicePrice).where(
            ServicePrice.hospital_id == hospital_id,
            ServicePrice.service_id == service_id,
            ServicePrice.department_id == department_id,
            ServicePrice.doctor_id == doctor_id,
            ServicePrice.is_active.is_(True),
        )
    ).all()
    next_ver = 1
    for p in prev_rows:
        next_ver = max(next_ver, p.version + 1)
        p.is_active = False

    sp = ServicePrice(
        hospital_id=hospital_id,
        service_id=service_id,
        department_id=department_id,
        doctor_id=doctor_id,
        unit_price=amt,
        tax_rate=tx,
        effective_from=eff_from,
        effective_to=effective_to,
        is_active=True,
        version=next_ver,
        created_by_user_id=actor_user_id,
        approved_by_user_id=actor_user_id,
    )
    db.add(sp)
    record_audit_event(
        db,
        "billing.service_price.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_service",
        target_id=service_id,
        details={"unit_price": str(amt), "version": next_ver, "doctor_id": str(doctor_id) if doctor_id else None},
        commit=False,
    )
    db.commit()
    return sp


def resolve_service_price(
    db: Session,
    *,
    hospital_id: UUID,
    service_id: UUID,
    department_id: UUID | None = None,
    doctor_id: UUID | None = None,
    on_date: date | None = None,
    now_utc: datetime | None = None,
) -> ServicePrice | None:
    d = on_date or get_hospital_business_date(db, hospital_id, now_utc)
    rows = db.scalars(
        select(ServicePrice)
        .where(
            ServicePrice.hospital_id == hospital_id,
            ServicePrice.service_id == service_id,
            ServicePrice.is_active.is_(True),
            ServicePrice.effective_from <= d,
        )
        .order_by(ServicePrice.version.desc(), ServicePrice.created_at.desc())
    ).all()
    eligible = [r for r in rows if r.effective_to is None or r.effective_to >= d]
    # Deterministic precedence: Doctor-specific -> Department-specific -> Hospital-wide
    if doctor_id is not None:
        for r in eligible:
            if r.doctor_id == doctor_id:
                return r
    if department_id is not None:
        for r in eligible:
            if r.doctor_id is None and r.department_id == department_id:
                return r
    for r in eligible:
        if r.doctor_id is None and r.department_id is None:
            return r
    return None


def set_medication_selling_price(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    product_id: UUID,
    selling_price: object,
    batch_id: UUID | None = None,
    mrp_limit: object | None = None,
    dispensing_unit: str = "tablets",
    tax_rate: object = "0.00",
    effective_from: date | None = None,
    effective_to: date | None = None,
    now_utc: datetime | None = None,
) -> MedicationSellingPrice:
    prod = db.scalar(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.product_id == product_id))
    if prod is None:
        raise HTTPException(status_code=404, detail={"code": "PRODUCT_NOT_FOUND", "message": "Inventory product not found."})
    amt = parse_money(selling_price, field_name="selling_price", allow_zero=False)
    mrp = parse_money(mrp_limit, field_name="mrp_limit", allow_zero=False) if mrp_limit is not None else None
    if mrp is not None and amt > mrp:
        raise HTTPException(status_code=422, detail={"code": "EXCEEDS_MRP_LIMIT", "message": f"Selling price ({amt}) exceeds MRP limit ({mrp})."})
    tx = parse_money(tax_rate, field_name="tax_rate", allow_zero=True)
    eff_from = effective_from or get_hospital_business_date(db, hospital_id, now_utc)

    prev_rows = db.scalars(
        select(MedicationSellingPrice).where(
            MedicationSellingPrice.hospital_id == hospital_id,
            MedicationSellingPrice.product_id == product_id,
            MedicationSellingPrice.batch_id == batch_id,
            MedicationSellingPrice.is_active.is_(True),
        )
    ).all()
    next_ver = 1
    for p in prev_rows:
        next_ver = max(next_ver, p.version + 1)
        p.is_active = False

    mp = MedicationSellingPrice(
        hospital_id=hospital_id,
        product_id=product_id,
        batch_id=batch_id,
        selling_price=amt,
        mrp_limit=mrp,
        dispensing_unit=dispensing_unit,
        tax_rate=tx,
        effective_from=eff_from,
        effective_to=effective_to,
        is_active=True,
        version=next_ver,
        created_by_user_id=actor_user_id,
        approved_by_user_id=actor_user_id,
    )
    db.add(mp)
    record_audit_event(
        db,
        "billing.medication_price.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="inventory_product",
        target_id=product_id,
        details={"selling_price": str(amt), "batch_id": str(batch_id) if batch_id else None, "version": next_ver},
        commit=False,
    )
    db.commit()
    return mp


def resolve_medication_selling_price(
    db: Session,
    *,
    hospital_id: UUID,
    product_id: UUID,
    batch_id: UUID | None = None,
    on_date: date | None = None,
    now_utc: datetime | None = None,
) -> MedicationSellingPrice | None:
    d = on_date or get_hospital_business_date(db, hospital_id, now_utc)
    rows = db.scalars(
        select(MedicationSellingPrice)
        .where(
            MedicationSellingPrice.hospital_id == hospital_id,
            MedicationSellingPrice.product_id == product_id,
            MedicationSellingPrice.is_active.is_(True),
            MedicationSellingPrice.effective_from <= d,
        )
        .order_by(MedicationSellingPrice.version.desc(), MedicationSellingPrice.created_at.desc())
    ).all()
    eligible = [r for r in rows if r.effective_to is None or r.effective_to >= d]
    if batch_id is not None:
        for r in eligible:
            if r.batch_id == batch_id:
                return r
    for r in eligible:
        if r.batch_id is None:
            return r
    return None


def record_service_charge(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    source_type: str,
    source_key: str,
    description: str,
    unit_price: Decimal,
    quantity: Decimal = Decimal("1"),
    unit: str = "visit",
    service_id: UUID | None = None,
    appointment_id: UUID | None = None,
    encounter_id: UUID | None = None,
    tax_rate: Decimal = Decimal("0.00"),
    actor_user_id: UUID | None = None,
    waived: bool = False,
    price_snapshot: dict[str, object] | None = None,
    commit: bool = True,
) -> BillableCharge:
    existing = db.scalar(
        select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.source_key == source_key)
    )
    if existing is not None:
        return existing

    cfg = get_or_create_billing_config(db, hospital_id)
    eff_rate = tax_rate if cfg.tax_enabled else Decimal("0.00")
    gross = round_money(unit_price * quantity)
    tax_amt = round_money(gross * eff_rate / Decimal("100"))
    net = round_money(gross + tax_amt)
    charge = BillableCharge(
        hospital_id=hospital_id,
        patient_id=patient_id,
        appointment_id=appointment_id,
        encounter_id=encounter_id,
        source_type=source_type,
        source_key=source_key,
        service_id=service_id,
        description=description[:240],
        quantity=quantity,
        unit=unit,
        unit_price=unit_price,
        gross_amount=gross,
        tax_rate=eff_rate,
        tax_amount=tax_amt,
        net_amount=Decimal("0.00") if waived else net,
        currency=cfg.currency,
        status="waived" if waived else "unbilled",
        price_snapshot=price_snapshot or {"unit_price": str(unit_price), "tax_rate": str(eff_rate)},
        created_by_user_id=actor_user_id,
    )
    db.add(charge)
    db.flush()
    if commit:
        db.commit()
        emit_billing_ws_event(
            hospital_id,
            "billing.charge_created",
            {"charge_id": str(charge.charge_id), "patient_id": str(patient_id), "net_amount": str(charge.net_amount)},
            appointment_id=appointment_id,
        )
    return charge


def record_consultation_charges_for_appointment(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID,
    actor_user_id: UUID | None = None,
    encounter_id: UUID | None = None,
    is_followup: bool = False,
    waive_registration: bool = False,
    free_consultation: bool = False,
    commit: bool = True,
) -> list[BillableCharge]:
    appt = db.scalar(select(Appointment).where(Appointment.hospital_id == hospital_id, Appointment.appointment_id == appointment_id))
    if appt is None:
        raise HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "Appointment not found."})

    doc = db.get(Doctor, appt.doctor_id)
    dept_id = doc.department_id if doc else None

    created: list[BillableCharge] = []
    # Registration fee if configured
    reg_svc = db.scalar(
        select(ServiceCatalog).where(
            ServiceCatalog.hospital_id == hospital_id, ServiceCatalog.category == "registration", ServiceCatalog.is_active.is_(True)
        )
    )
    if reg_svc is not None:
        reg_price = resolve_service_price(db, hospital_id=hospital_id, service_id=reg_svc.service_id, department_id=dept_id)
        if reg_price is not None:
            created.append(
                record_service_charge(
                    db,
                    hospital_id=hospital_id,
                    patient_id=appt.patient_id,
                    source_type="registration",
                    source_key=f"appt:{appt.appointment_id}:registration",
                    description=reg_svc.display_name,
                    unit_price=Decimal("0.00") if waive_registration else Decimal(reg_price.unit_price),
                    service_id=reg_svc.service_id,
                    appointment_id=appt.appointment_id,
                    encounter_id=encounter_id,
                    tax_rate=Decimal(reg_price.tax_rate),
                    actor_user_id=actor_user_id,
                    waived=waive_registration,
                    commit=False,
                )
            )

    cat_key = "consultation_followup" if is_followup else "consultation_new"
    cons_svc = db.scalar(
        select(ServiceCatalog).where(
            ServiceCatalog.hospital_id == hospital_id, ServiceCatalog.category == cat_key, ServiceCatalog.is_active.is_(True)
        )
    )
    if cons_svc is None and is_followup:
        cons_svc = db.scalar(
            select(ServiceCatalog).where(
                ServiceCatalog.hospital_id == hospital_id, ServiceCatalog.category == "consultation_new", ServiceCatalog.is_active.is_(True)
            )
        )
    if cons_svc is not None:
        cons_price = resolve_service_price(
            db,
            hospital_id=hospital_id,
            service_id=cons_svc.service_id,
            department_id=dept_id,
            doctor_id=appt.doctor_id,
        )
        if cons_price is not None:
            created.append(
                record_service_charge(
                    db,
                    hospital_id=hospital_id,
                    patient_id=appt.patient_id,
                    source_type="consultation",
                    source_key=f"appt:{appt.appointment_id}:consultation",
                    description=cons_svc.display_name,
                    unit_price=Decimal("0.00") if free_consultation else Decimal(cons_price.unit_price),
                    service_id=cons_svc.service_id,
                    appointment_id=appt.appointment_id,
                    encounter_id=encounter_id,
                    tax_rate=Decimal(cons_price.tax_rate),
                    actor_user_id=actor_user_id,
                    waived=free_consultation,
                    commit=False,
                )
            )
    if commit:
        db.commit()
    return created


def record_pharmacy_dispense_charges(
    db: Session,
    *,
    hospital_id: UUID,
    dispense: PharmacyDispense,
    dispense_items: list[PharmacyDispenseItem],
    actor_user_id: UUID | None = None,
) -> list[BillableCharge]:
    """Recognize exact-once billable medicine charges from committed dispensing allocations (no commit here; runs inside dispense tx)."""
    cfg = get_or_create_billing_config(db, hospital_id)
    order = db.get(PharmacyOrder, dispense.pharmacy_order_id)
    if order is None:
        return []
    charges: list[BillableCharge] = []

    for di in dispense_items:
        oi = db.get(PharmacyOrderItem, di.pharmacy_order_item_id)
        allocs = db.scalars(
            select(DispenseBatchAllocation).where(DispenseBatchAllocation.dispense_item_id == di.dispense_item_id)
        ).all()

        if allocs:
            for al in allocs:
                s_key = f"disp:{di.dispense_item_id}:batch:{al.batch_id}"
                if db.scalar(select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.source_key == s_key)) is not None:
                    continue
                batch = db.get(InventoryBatch, al.batch_id)
                mp = resolve_medication_selling_price(db, hospital_id=hospital_id, product_id=al.product_id, batch_id=al.batch_id)
                qty = Decimal(al.allocated_quantity)
                b_label = f" ({batch.batch_number})" if batch else ""
                if mp is None:
                    ch = BillableCharge(
                        hospital_id=hospital_id,
                        patient_id=order.patient_id,
                        appointment_id=order.appointment_id,
                        encounter_id=order.encounter_id,
                        source_type="pharmacy_dispense",
                        source_key=s_key,
                        product_id=al.product_id,
                        batch_id=al.batch_id,
                        description=f"{di.medication_identity_reference}{b_label}"[:240],
                        quantity=qty,
                        unit=al.unit,
                        unit_price=Decimal("0.00"),
                        gross_amount=Decimal("0.00"),
                        tax_rate=Decimal("0.00"),
                        tax_amount=Decimal("0.00"),
                        net_amount=Decimal("0.00"),
                        currency=cfg.currency,
                        status="price_exception",
                        exception_reason=f"Missing selling price for {di.medication_identity_reference}{b_label}",
                        created_by_user_id=actor_user_id,
                    )
                else:
                    up = Decimal(mp.selling_price)
                    eff_rate = Decimal(mp.tax_rate) if cfg.tax_enabled else Decimal("0.00")
                    gross = round_money(up * qty)
                    tax_amt = round_money(gross * eff_rate / Decimal("100"))
                    net = round_money(gross + tax_amt)
                    ch = BillableCharge(
                        hospital_id=hospital_id,
                        patient_id=order.patient_id,
                        appointment_id=order.appointment_id,
                        encounter_id=order.encounter_id,
                        source_type="pharmacy_dispense",
                        source_key=s_key,
                        product_id=al.product_id,
                        batch_id=al.batch_id,
                        description=f"{di.medication_identity_reference}{b_label}"[:240],
                        quantity=qty,
                        unit=al.unit,
                        unit_price=up,
                        gross_amount=gross,
                        tax_rate=eff_rate,
                        tax_amount=tax_amt,
                        net_amount=net,
                        currency=cfg.currency,
                        status="unbilled",
                        price_snapshot={"med_price_id": str(mp.med_price_id), "selling_price": str(up), "batch_id": str(al.batch_id)},
                        created_by_user_id=actor_user_id,
                    )
                db.add(ch)
                charges.append(ch)
        else:
            # Inventory disabled or unmapped item: bill from PharmacyDispenseItem
            s_key = f"disp:{di.dispense_item_id}:nobatch"
            if db.scalar(select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.source_key == s_key)) is not None:
                continue
            prod = None
            if oi is not None and oi.medication_catalog_id is not None:
                prod = db.scalar(
                    select(InventoryProduct).where(
                        InventoryProduct.hospital_id == hospital_id,
                        InventoryProduct.medication_catalog_id == oi.medication_catalog_id,
                    )
                )
            mp = resolve_medication_selling_price(db, hospital_id=hospital_id, product_id=prod.product_id) if prod is not None else None
            qty = Decimal(di.supplied_quantity)
            if mp is None:
                ch = BillableCharge(
                    hospital_id=hospital_id,
                    patient_id=order.patient_id,
                    appointment_id=order.appointment_id,
                    encounter_id=order.encounter_id,
                    source_type="pharmacy_dispense",
                    source_key=s_key,
                    product_id=prod.product_id if prod else None,
                    description=di.medication_identity_reference[:240],
                    quantity=qty,
                    unit=di.quantity_unit,
                    unit_price=Decimal("0.00"),
                    gross_amount=Decimal("0.00"),
                    tax_rate=Decimal("0.00"),
                    tax_amount=Decimal("0.00"),
                    net_amount=Decimal("0.00"),
                    currency=cfg.currency,
                    status="price_exception",
                    exception_reason=f"Missing selling price for {di.medication_identity_reference}",
                    created_by_user_id=actor_user_id,
                )
            else:
                up = Decimal(mp.selling_price)
                eff_rate = Decimal(mp.tax_rate) if cfg.tax_enabled else Decimal("0.00")
                gross = round_money(up * qty)
                tax_amt = round_money(gross * eff_rate / Decimal("100"))
                net = round_money(gross + tax_amt)
                ch = BillableCharge(
                    hospital_id=hospital_id,
                    patient_id=order.patient_id,
                    appointment_id=order.appointment_id,
                    encounter_id=order.encounter_id,
                    source_type="pharmacy_dispense",
                    source_key=s_key,
                    product_id=prod.product_id if prod else None,
                    description=di.medication_identity_reference[:240],
                    quantity=qty,
                    unit=di.quantity_unit,
                    unit_price=up,
                    gross_amount=gross,
                    tax_rate=eff_rate,
                    tax_amount=tax_amt,
                    net_amount=net,
                    currency=cfg.currency,
                    status="unbilled",
                    price_snapshot={"med_price_id": str(mp.med_price_id), "selling_price": str(up)},
                    created_by_user_id=actor_user_id,
                )
            db.add(ch)
            charges.append(ch)

    db.flush()
    return charges


def resolve_price_exception(
    db: Session,
    *,
    hospital_id: UUID,
    charge_id: UUID,
    actor_user_id: UUID,
    unit_price: object,
    reason: str,
) -> BillableCharge:
    ch = db.scalar(
        select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.charge_id == charge_id).with_for_update()
    )
    if ch is None:
        raise HTTPException(status_code=404, detail={"code": "CHARGE_NOT_FOUND", "message": "Billable charge not found."})
    if ch.status != "price_exception":
        raise HTTPException(status_code=409, detail={"code": "NOT_A_PRICE_EXCEPTION", "message": f"Charge status is '{ch.status}'."})
    up = parse_money(unit_price, field_name="unit_price", allow_zero=False)
    cfg = get_or_create_billing_config(db, hospital_id)
    eff_rate = Decimal(ch.tax_rate) if cfg.tax_enabled else Decimal("0.00")
    gross = round_money(up * Decimal(ch.quantity))
    tax_amt = round_money(gross * eff_rate / Decimal("100"))
    net = round_money(gross + tax_amt)

    ch.unit_price = up
    ch.gross_amount = gross
    ch.tax_amount = tax_amt
    ch.net_amount = net
    ch.status = "unbilled"
    ch.exception_reason = None
    ch.price_snapshot = {"resolved_unit_price": str(up), "resolved_by": str(actor_user_id), "reason": reason.strip()}
    record_audit_event(
        db,
        "billing.price_exception.resolved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="billing_charge",
        target_id=ch.charge_id,
        details={"unit_price": str(up), "reason": reason.strip()},
        commit=False,
    )
    db.commit()
    return ch
