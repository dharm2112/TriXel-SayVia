"""Phase 7 & 7.5 PDF generation with Unicode support (₹, Hindi, Gujarati), line wrapping, and tax-config labeling."""

from __future__ import annotations

import io
import os
from uuid import UUID

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CashierShift,
    CreditNote,
    Hospital,
    HospitalBillingConfig,
    Invoice,
    InvoiceItem,
    Patient,
    PatientAdvance,
    Payment,
)

_FONT_REG = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_CURRENCY_PREFIX = "INR "

_UNICODE_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\Nirmala.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
]
for _fp in _UNICODE_FONT_CANDIDATES:
    if os.path.exists(_fp):
        try:
            pdfmetrics.registerFont(TTFont("SayViaUnicode", _fp))
            _FONT_REG = "SayViaUnicode"
            _FONT_BOLD = "SayViaUnicode"
            _CURRENCY_PREFIX = "₹"
            break
        except Exception:
            pass


def _wrap_text(text: str, max_chars: int = 48) -> list[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines: list[str] = []
    curr = words[0]
    for w in words[1:]:
        if len(curr) + 1 + len(w) <= max_chars:
            curr += " " + w
        else:
            lines.append(curr)
            curr = w
    lines.append(curr)
    return lines


def _fmt_amt(val: object, currency: str = "INR") -> str:
    prefix = _CURRENCY_PREFIX if currency == "INR" else f"{currency} "
    return f"{prefix}{val}"


def _draw_header(c: canvas.Canvas, hosp: Hospital | None, title: str, ref_number: str) -> float:
    w, h = A4
    y = h - 18 * mm
    c.setFillColor(colors.HexColor("#0E5888"))
    c.setFont(_FONT_BOLD, 14)
    c.drawString(18 * mm, y, hosp.name if hosp else "SayVia Hospital")
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont(_FONT_REG, 9)
    y -= 5 * mm
    if hosp and hosp.address:
        for addr_line in _wrap_text(f"{hosp.address} | Tel: {hosp.phone}", 85)[:2]:
            c.drawString(18 * mm, y, addr_line)
            y -= 4 * mm
    y -= 3 * mm
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.line(18 * mm, y, w - 18 * mm, y)
    y -= 7 * mm
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont(_FONT_BOLD, 12)
    c.drawString(18 * mm, y, title)
    c.setFont(_FONT_BOLD, 11)
    c.drawRightString(w - 18 * mm, y, ref_number)
    return y - 8 * mm


def render_invoice_pdf(db: Session, *, hospital_id: UUID, invoice_id: UUID) -> bytes:
    inv = db.scalar(select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.invoice_id == invoice_id))
    if inv is None:
        raise HTTPException(status_code=404, detail={"code": "INVOICE_NOT_FOUND", "message": "Invoice not found."})
    hosp = db.get(Hospital, hospital_id)
    cfg = db.get(HospitalBillingConfig, hospital_id)
    pat = db.get(Patient, inv.patient_id)
    items = db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id == inv.invoice_id)).all()

    doc_title = "TAX INVOICE / HOSPITAL BILL" if (cfg and cfg.tax_enabled) else "HOSPITAL BILL / INVOICE"
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    y = _draw_header(c, hosp, doc_title, inv.invoice_number)

    c.setFont(_FONT_REG, 9)
    c.drawString(18 * mm, y, f"Patient: {pat.full_name if pat else 'Patient'} | MRN: {pat.medical_record_number if pat else 'N/A'}")
    c.drawRightString(w - 18 * mm, y, f"Status: {inv.status.upper()} ({inv.currency})")
    y -= 5 * mm
    c.drawString(18 * mm, y, f"Issued: {inv.issued_at.isoformat() if inv.issued_at else inv.created_at.isoformat()}")
    y -= 8 * mm

    c.setFont(_FONT_BOLD, 9)
    c.drawString(18 * mm, y, "Description")
    c.drawRightString(125 * mm, y, "Qty")
    c.drawRightString(155 * mm, y, "Rate")
    c.drawRightString(w - 18 * mm, y, "Amount")
    y -= 3 * mm
    c.line(18 * mm, y, w - 18 * mm, y)
    y -= 5 * mm

    c.setFont(_FONT_REG, 9)
    for it in items:
        wrapped = _wrap_text(it.description, 48)
        for idx, line in enumerate(wrapped):
            if y < 35 * mm:
                c.showPage()
                y = _draw_header(c, hosp, f"{doc_title} (CONT.)", inv.invoice_number)
                c.setFont(_FONT_REG, 9)
            c.drawString(18 * mm, y, line)
            if idx == 0:
                c.drawRightString(125 * mm, y, f"{it.quantity} {it.unit}")
                c.drawRightString(155 * mm, y, _fmt_amt(it.unit_price, inv.currency))
                c.drawRightString(w - 18 * mm, y, _fmt_amt(it.net_amount, inv.currency))
            y -= 5 * mm

    if y < 50 * mm:
        c.showPage()
        y = _draw_header(c, hosp, f"{doc_title} (SUMMARY)", inv.invoice_number)

    y -= 4 * mm
    c.line(110 * mm, y, w - 18 * mm, y)
    y -= 5 * mm
    for label, val in [
        ("Subtotal:", inv.subtotal_amount),
        ("Discount:", inv.discount_amount),
        ("Tax:", inv.tax_amount),
        ("Net Total:", inv.net_amount),
        ("Paid:", inv.paid_amount),
        ("Credited / Concessions:", inv.credited_amount),
        ("Outstanding:", inv.outstanding_amount),
    ]:
        c.setFont(_FONT_BOLD if "Total" in label or "Outstanding" in label else _FONT_REG, 9)
        c.drawString(112 * mm, y, label)
        c.drawRightString(w - 18 * mm, y, _fmt_amt(val, inv.currency))
        y -= 5 * mm

    c.showPage()
    c.save()
    return buf.getvalue()


def render_payment_receipt_pdf(db: Session, *, hospital_id: UUID, payment_id: UUID) -> bytes:
    pay = db.scalar(select(Payment).where(Payment.hospital_id == hospital_id, Payment.payment_id == payment_id))
    if pay is None:
        raise HTTPException(status_code=404, detail={"code": "PAYMENT_NOT_FOUND", "message": "Payment not found."})
    hosp = db.get(Hospital, hospital_id)
    pat = db.get(Patient, pay.patient_id)
    inv = db.get(Invoice, pay.invoice_id)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = _draw_header(c, hosp, "PAYMENT RECEIPT", pay.receipt_number or pay.payment_reference)
    c.setFont(_FONT_REG, 10)
    for line in [
        f"Patient: {pat.full_name if pat else 'Patient'} | MRN: {pat.medical_record_number if pat else 'N/A'}",
        f"Invoice Number: {inv.invoice_number if inv else str(pay.invoice_id)}",
        f"Payment Reference: {pay.payment_reference}",
        f"Method: {pay.payment_method.upper()} ({pay.provider_name})",
        f"Amount Paid: {_fmt_amt(pay.amount, pay.currency)}",
        f"Status: {pay.status.upper()}",
        f"Confirmed At: {pay.confirmed_at.isoformat() if pay.confirmed_at else pay.created_at.isoformat()}",
    ]:
        c.drawString(18 * mm, y, line)
        y -= 7 * mm
    c.showPage()
    c.save()
    return buf.getvalue()


def render_advance_receipt_pdf(db: Session, *, hospital_id: UUID, advance_id: UUID) -> bytes:
    adv = db.scalar(select(PatientAdvance).where(PatientAdvance.hospital_id == hospital_id, PatientAdvance.advance_id == advance_id))
    if adv is None:
        raise HTTPException(status_code=404, detail={"code": "ADVANCE_NOT_FOUND", "message": "Advance not found."})
    hosp = db.get(Hospital, hospital_id)
    pat = db.get(Patient, adv.patient_id)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = _draw_header(c, hosp, "PATIENT ADVANCE RECEIPT", adv.receipt_number)
    c.setFont(_FONT_REG, 10)
    for line in [
        f"Patient: {pat.full_name if pat else 'Patient'} | MRN: {pat.medical_record_number if pat else 'N/A'}",
        f"Advance Reference: {adv.advance_reference}",
        f"Payment Method: {adv.payment_method.upper()}",
        f"Advance Collected: {_fmt_amt(adv.amount)}",
        f"Remaining Balance: {_fmt_amt(adv.remaining_amount)}",
        f"Status: {adv.status.upper()}",
    ]:
        c.drawString(18 * mm, y, line)
        y -= 7 * mm
    c.showPage()
    c.save()
    return buf.getvalue()


def render_credit_note_pdf(db: Session, *, hospital_id: UUID, credit_note_id: UUID) -> bytes:
    cn = db.scalar(select(CreditNote).where(CreditNote.hospital_id == hospital_id, CreditNote.credit_note_id == credit_note_id))
    if cn is None:
        raise HTTPException(status_code=404, detail={"code": "CREDIT_NOTE_NOT_FOUND", "message": "Credit note not found."})
    hosp = db.get(Hospital, hospital_id)
    pat = db.get(Patient, cn.patient_id)
    inv = db.get(Invoice, cn.invoice_id)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = _draw_header(c, hosp, "CREDIT NOTE", cn.credit_note_number)
    c.setFont(_FONT_REG, 10)
    for line in [
        f"Patient: {pat.full_name if pat else 'Patient'}",
        f"Original Invoice: {inv.invoice_number if inv else str(cn.invoice_id)}",
        f"Credit Amount: {_fmt_amt(cn.amount)}",
        f"Reason: {cn.reason}",
        f"Issued At: {cn.created_at.isoformat()}",
    ]:
        c.drawString(18 * mm, y, line)
        y -= 7 * mm
    c.showPage()
    c.save()
    return buf.getvalue()


def render_shift_report_pdf(db: Session, *, hospital_id: UUID, shift_id: UUID) -> bytes:
    sh = db.scalar(select(CashierShift).where(CashierShift.hospital_id == hospital_id, CashierShift.shift_id == shift_id))
    if sh is None:
        raise HTTPException(status_code=404, detail={"code": "SHIFT_NOT_FOUND", "message": "Cashier shift not found."})
    hosp = db.get(Hospital, hospital_id)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = _draw_header(c, hosp, "CASHIER SHIFT CLOSING REPORT", sh.shift_reference)
    c.setFont(_FONT_REG, 10)
    for line in [
        f"Status: {sh.status.upper()}",
        f"Opening Cash: {_fmt_amt(sh.opening_cash)}",
        f"Cash Collected: {_fmt_amt(sh.cash_collected)}",
        f"Cash Refunded: {_fmt_amt(sh.cash_refunded)}",
        f"Digital Collected: {_fmt_amt(sh.digital_collected)}",
        f"Expected Closing Cash: {_fmt_amt(sh.expected_closing_cash)}",
        f"Actual Counted Cash: {_fmt_amt(sh.actual_counted_cash) if sh.actual_counted_cash is not None else 'N/A'}",
        f"Variance: {_fmt_amt(sh.variance_amount) if sh.variance_amount is not None else 'N/A'}",
        f"Variance Explanation: {sh.variance_explanation or 'None'}",
    ]:
        c.drawString(18 * mm, y, line)
        y -= 7 * mm
    c.showPage()
    c.save()
    return buf.getvalue()
