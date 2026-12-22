"""Phase 7.13 multilingual read-only voice billing assistant (English, Hindi, Gujarati)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BillableCharge, Invoice, Payment, Refund
from app.services.billing_pricing import round_money

_MUTATION_KEYWORDS = (
    "confirm payment",
    "mark paid",
    "approve refund",
    "apply discount",
    "waive",
    "modify ledger",
    "delete invoice",
)


def _loc(lang: str, en: str, hi: str, gu: str) -> str:
    if lang.startswith("hi"):
        return hi
    if lang.startswith("gu"):
        return gu
    return en


def handle_patient_billing_voice_query(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    appointment_id: UUID | None = None,
    transcript: str,
    language: str = "en-IN",
) -> dict[str, object]:
    low = transcript.strip().lower()
    if any(k in low for k in _MUTATION_KEYWORDS):
        return {
            "intent": "blocked_financial_mutation",
            "language": language,
            "read_only": True,
            "action_blocked": True,
            "requires_confirmation": True,
            "response_text": _loc(
                language,
                "Payments, discounts, and refunds cannot be confirmed by voice alone. Please complete confirmation in the billing portal.",
                "भुगतान, छूट या रिफंड केवल आवाज़ से कन्फर्म नहीं किए जा सकते। कृपया बिलिंग पोर्टल में पुष्टि करें।",
                "ચુકવણી, ડિસ્કાઉન્ટ અથવા રિફંડ માત્ર અવાજથી કન્ફર્મ કરી શકાતા નથી. કૃપા કરીને બિલિંગ પોર્ટલમાં પુષ્ટિ કરો.",
            ),
        }

    inv_stmt = select(Invoice).where(Invoice.hospital_id == hospital_id, Invoice.patient_id == patient_id, Invoice.status != "voided")
    chg_stmt = select(BillableCharge).where(BillableCharge.hospital_id == hospital_id, BillableCharge.patient_id == patient_id, BillableCharge.status == "unbilled")
    if appointment_id is not None:
        inv_stmt = inv_stmt.where(Invoice.appointment_id == appointment_id)
        chg_stmt = chg_stmt.where(BillableCharge.appointment_id == appointment_id)
    invs = db.scalars(inv_stmt).all()
    unbilled = db.scalars(chg_stmt).all()
    inv_ids = [i.invoice_id for i in invs]

    total_billed = round_money(sum((Decimal(i.net_amount) for i in invs), Decimal("0.00")))
    total_paid = round_money(sum((Decimal(i.paid_amount) for i in invs), Decimal("0.00")))
    outstanding = round_money(sum((Decimal(i.outstanding_amount) for i in invs), Decimal("0.00")))
    unbilled_amt = round_money(sum((Decimal(c.net_amount) for c in unbilled), Decimal("0.00")))

    if any(k in low for k in ("medicine", "pharmacy", "दवा", "દવા", "મેવાનું")):
        med_stmt = select(BillableCharge).where(
            BillableCharge.hospital_id == hospital_id,
            BillableCharge.patient_id == patient_id,
            BillableCharge.source_type == "pharmacy_dispense",
            BillableCharge.status.in_(["unbilled", "invoiced"]),
        )
        if appointment_id is not None:
            med_stmt = med_stmt.where(BillableCharge.appointment_id == appointment_id)
        med_charges = db.scalars(med_stmt).all()
        med_total = round_money(sum((Decimal(c.net_amount) for c in med_charges), Decimal("0.00")))
        return {
            "intent": "get_medicine_bill",
            "language": language,
            "read_only": True,
            "action_blocked": False,
            "medicine_total": str(med_total),
            "response_text": _loc(
                language,
                f"Your total pharmacy medicine charges are INR {med_total}.",
                f"आपकी फार्मेसी दवाइयों का कुल शुल्क INR {med_total} है।",
                f"તમારો ફાર્मेસી દવાઓનો કુલ ચાર્જ INR {med_total} છે.",
            ),
        }

    if any(k in low for k in ("receipt", "download", "रसीद", "રસીદ")):
        pay_stmt = select(Payment).where(Payment.hospital_id == hospital_id, Payment.patient_id == patient_id, Payment.status == "confirmed")
        if appointment_id is not None:
            pay_stmt = pay_stmt.where(Payment.invoice_id.in_(inv_ids)) if inv_ids else pay_stmt.where(False)  # type: ignore[arg-type]
        latest_pay = db.scalar(pay_stmt.order_by(Payment.confirmed_at.desc()).limit(1))
        ref = latest_pay.receipt_number if latest_pay else None
        return {
            "intent": "get_receipt_status",
            "language": language,
            "read_only": True,
            "action_blocked": False,
            "receipt_number": ref,
            "response_text": _loc(
                language,
                f"Your latest payment receipt {ref} is ready to download in your private tracker."
                if ref
                else "No confirmed payment receipt is available yet.",
                f"आपकी नवीनतम भुगतान रसीद {ref} आपके प्राइवेट ट्रैकर में डाउनलोड के लिए उपलब्ध है।"
                if ref
                else "अभी तक कोई कन्फर्म भुगतान रसीद उपलब्ध नहीं है।",
                f"તમારી તાજેતરની ચુકવણી રસીદ {ref} તમારા પ્રાઇવેટ ટ્રેકરમાં ડાઉનલોડ માટે તૈયાર છે."
                if ref
                else "હજી સુધી કોઈ કન્ફર્મ ચુકવણી રસીદ ઉપલબ્ધ નથી.",
            ),
        }

    return {
        "intent": "get_invoice_balance",
        "language": language,
        "read_only": True,
        "action_blocked": False,
        "total_billed": str(total_billed),
        "total_paid": str(total_paid),
        "outstanding": str(outstanding),
        "unbilled_amount": str(unbilled_amt),
        "response_text": _loc(
            language,
            f"Your total billed amount is INR {total_billed}, paid INR {total_paid}, and remaining balance is INR {outstanding} (unbilled charges: INR {unbilled_amt}).",
            f"आपका कुल बिल INR {total_billed} है, भुगतान INR {total_paid} हो चुका है, और शेष राशि INR {outstanding} है।",
            f"તમારું કુલ બિલ INR {total_billed} છે, ચુકવેલ INR {total_paid} છે, અને બાકી રકમ INR {outstanding} છે.",
        ),
    }


def handle_staff_billing_voice_query(
    db: Session,
    *,
    hospital_id: UUID,
    transcript: str,
    language: str = "en-IN",
) -> dict[str, object]:
    low = transcript.strip().lower()
    if any(k in low for k in _MUTATION_KEYWORDS):
        return {
            "intent": "blocked_financial_mutation",
            "language": language,
            "read_only": True,
            "action_blocked": True,
            "requires_confirmation": True,
            "response_text": _loc(
                language,
                "Financial mutations require explicit authorized UI confirmation.",
                "वित्तीय बदलाव के लिए UI में अधिकृत पुष्टि आवश्यक है।",
                "નાણાકીય ફેરફારો માટે UI માં અધિકૃત પુષ્ટિ જરૂરી છે.",
            ),
        }

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    pays = db.scalars(
        select(Payment).where(
            Payment.hospital_id == hospital_id,
            Payment.status.in_(["confirmed", "partially_refunded", "refunded"]),
            Payment.confirmed_at >= today_start,
        )
    ).all()
    total_col = round_money(sum((Decimal(p.amount) for p in pays), Decimal("0.00")))
    cash_col = round_money(sum((Decimal(p.amount) for p in pays if p.payment_method == "cash"), Decimal("0.00")))

    if "cash" in low or "नकद" in low or "રોકડ" in low:
        return {
            "intent": "get_today_cash_collections",
            "language": language,
            "read_only": True,
            "action_blocked": False,
            "cash_collected": str(cash_col),
            "response_text": _loc(
                language,
                f"Today's confirmed cash collections total INR {cash_col}.",
                f"आज का कुल नकद संग्रह INR {cash_col} है।",
                f"આજનું કુલ રોકડ કલેક્શન INR {cash_col} છે.",
            ),
        }

    if "unpaid" in low or "outstanding" in low or "बाकी" in low or "બાકી" in low:
        unpaid_invs = db.scalars(
            select(Invoice).where(
                Invoice.hospital_id == hospital_id,
                Invoice.status.in_(["issued", "unpaid", "partially_paid", "overdue"]),
            )
        ).all()
        return {
            "intent": "get_unpaid_invoices",
            "language": language,
            "read_only": True,
            "action_blocked": False,
            "unpaid_count": len(unpaid_invs),
            "response_text": _loc(
                language,
                f"There are {len(unpaid_invs)} unpaid or partially paid invoices.",
                f"कुल {len(unpaid_invs)} अवैतनिक या आंशिक रूप से भुगतान किए गए चालान हैं।",
                f"કુલ {len(unpaid_invs)} બાકી અથવા અંશતઃ ચુકવેલ ઇન્વોઇસ છે.",
            ),
        }

    if "refund" in low or "रिफंड" in low or "રિફંડ" in low:
        pending_refs = db.scalars(select(Refund).where(Refund.hospital_id == hospital_id, Refund.status == "requested")).all()
        return {
            "intent": "get_pending_refunds",
            "language": language,
            "read_only": True,
            "action_blocked": False,
            "pending_refunds": len(pending_refs),
            "response_text": _loc(
                language,
                f"There are {len(pending_refs)} pending refund requests awaiting approval.",
                f"{len(pending_refs)} रिफंड अनुरोध स्वीकृति की प्रतीक्षा कर रहे हैं।",
                f"{len(pending_refs)} રિફંડ વિનંતીઓ મંજૂરીની રાહ જોઈ રહી છે.",
            ),
        }

    return {
        "intent": "get_today_collections",
        "language": language,
        "read_only": True,
        "action_blocked": False,
        "total_collected": str(total_col),
        "response_text": _loc(
            language,
            f"Today's total confirmed collections are INR {total_col}.",
            f"आज का कुल कन्फर्म संग्रह INR {total_col} है।",
            f"આજનું કુલ કન્ફર્મ કલેક્શન INR {total_col} છે.",
        ),
    }
