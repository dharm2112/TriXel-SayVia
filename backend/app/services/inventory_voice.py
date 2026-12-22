"""Read-only staff-authorized multilingual inventory voice query handler (Phase 6.6)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import InventoryBatch, InventoryProduct, PurchaseOrder
from app.services.inventory import _hospital_today, get_product_stock_summary, list_inventory_products


def handle_authorized_inventory_voice_query(
    db: Session,
    *,
    hospital_id: UUID,
    transcript: str,
    language: str = "en-IN",
) -> dict[str, object]:
    """Deterministic read-only inventory query for authorized staff; never mutates stock or exposes to patients."""
    low = transcript.strip().lower()

    def _msg(en: str, hi: str, gu: str) -> str:
        if language == "hi-IN":
            return hi
        if language == "gu-IN":
            return gu
        return en

    # Block any mutation/approval attempt via voice
    if any(
        w in low
        for w in (
            "adjust",
            "approve",
            "dispense",
            "dispose",
            "override recall",
            "release quarantine",
            "delete",
            "कम कर",
            "बढ़ा",
            "मंज़ूर",
            "મંજૂર",
        )
    ):
        return {
            "read_only": True,
            "action_blocked": True,
            "language": language,
            "response_text": _msg(
                "Inventory voice queries are strictly read-only. Use the authorized inventory workspace for stock adjustments, approvals, or dispensing.",
                "इन्वेंटरी वॉइस क्वेरी केवल पढ़ने के लिए हैं। स्टॉक समायोजन या स्वीकृति के लिए इन्वेंटरी पोर्टल का उपयोग करें।",
                "ઇન્વેન્ટરી વૉઇસ ક્વેરી માત્ર વાંચવા માટે છે. સ્ટોક ફેરફાર અથવા મંજૂરી માટે ઇન્વેન્ટરી પોર્ટલનો ઉપયોગ કરો.",
            ),
        }

    if any(k in low for k in ("expir", "एक्सपायर", "એક્સપાયર", "સમાપ્ત", "મુદત")):
        today = _hospital_today(db, hospital_id)
        cutoff = today + timedelta(days=30)
        batches = db.scalars(
            select(InventoryBatch).where(
                InventoryBatch.hospital_id == hospital_id,
                InventoryBatch.status == "available",
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date <= cutoff,
            )
        ).all()
        if not batches:
            text_out = _msg(
                "No active batches are expiring within the next 30 days.",
                "अगले 30 दिनों में कोई सक्रिय बैच एक्सपायर नहीं हो रहा है।",
                "આગામી 30 દિવસમાં કોઈ સક્રિય બેચ સમાપ્ત થઈ રહી નથી.",
            )
        else:
            labels = ", ".join(f"{b.batch_number} ({b.expiry_date.isoformat()})" for b in batches[:5] if b.expiry_date)
            text_out = _msg(
                f"{len(batches)} active batch(es) expire within 30 days: {labels}.",
                f"{len(batches)} सक्रिय बैच 30 दिनों के भीतर एक्सपायर हो रहे हैं: {labels}।",
                f"{len(batches)} સક્રિય બેચ 30 દિવસમાં સમાપ્ત થાય છે: {labels}.",
            )
        return {"read_only": True, "action_blocked": False, "language": language, "response_text": text_out, "count": len(batches)}

    if any(k in low for k in ("quarantin", "recall", "क्वारंटीन", "रिकॉल", "ક્વોરેન્ટાઇન")):
        batches = db.scalars(
            select(InventoryBatch).where(
                InventoryBatch.hospital_id == hospital_id,
                InventoryBatch.status.in_(["quarantined", "recalled"]),
            )
        ).all()
        text_out = _msg(
            f"There are {len(batches)} quarantined or recalled batch(es).",
            f"वर्तमान में {len(batches)} क्वारंटीन या रिकॉल बैच हैं।",
            f"હાલમાં {len(batches)} ક્વોરેન્ટાઇન અથવા રિકોલ બેચ છે.",
        )
        return {"read_only": True, "action_blocked": False, "language": language, "response_text": text_out, "count": len(batches)}

    if any(k in low for k in ("purchase order", "pending po", "replenish", "खरीद", "ખરીદી")):
        pos = db.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.hospital_id == hospital_id,
                PurchaseOrder.status.in_(["draft", "submitted", "awaiting_approval", "approved", "partially_received"]),
            )
        ).all()
        refs = ", ".join(p.po_reference for p in pos[:5])
        text_out = _msg(
            f"There are {len(pos)} open purchase order(s){': ' + refs if refs else ''}.",
            f"वर्तमान में {len(pos)} खुले परचेज़ ऑर्डर हैं{': ' + refs if refs else ''}।",
            f"હાલમાં {len(pos)} ખુલ્લા પરચેઝ ઓર્ડર છે{': ' + refs if refs else ''}.",
        )
        return {"read_only": True, "action_blocked": False, "language": language, "response_text": text_out, "count": len(pos)}

    if any(k in low for k in ("low", "out of stock", "कम स्टॉक", "ઓછો સ્ટોક")):
        prods = list_inventory_products(db, hospital_id=hospital_id, active_only=True)
        low_prods = [p for p in prods if p["stock_status"] in {"low_stock", "critical_stock", "out_of_stock"}]
        names = ", ".join(f"{p['product_name']} ({p['available_quantity']} {p['base_unit']})" for p in low_prods[:5])
        text_out = _msg(
            f"{len(low_prods)} product(s) are low or out of stock{': ' + names if names else ''}.",
            f"{len(low_prods)} उत्पादों का स्टॉक कम या समाप्त है{': ' + names if names else ''}।",
            f"{len(low_prods)} ઉત્પાદનોનો સ્ટોક ઓછો અથવા ખતમ છે{': ' + names if names else ''}.",
        )
        return {"read_only": True, "action_blocked": False, "language": language, "response_text": text_out, "count": len(low_prods)}

    # Product-specific stock / storage lookup
    all_prods = db.scalars(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.is_active.is_(True))).all()
    matched = next(
        (p for p in all_prods if p.product_name.lower() in low or p.sku.lower() in low or (p.generic_name and p.generic_name.lower() in low)),
        None,
    )
    if matched is not None:
        summary = get_product_stock_summary(db, hospital_id=hospital_id, product_id=matched.product_id)
        locs = ", ".join({str(b["location_name"]) for b in summary["batches"]}) or "unassigned"
        text_out = _msg(
            f"{matched.product_name}: {summary['available_quantity']} {matched.base_unit} available ({summary['reserved_quantity']} reserved) at {locs}.",
            f"{matched.product_name}: {summary['available_quantity']} {matched.base_unit} उपलब्ध ({summary['reserved_quantity']} आरक्षित), स्थान: {locs}।",
            f"{matched.product_name}: {summary['available_quantity']} {matched.base_unit} ઉપલબ્ધ ({summary['reserved_quantity']} અનામત), સ્થાન: {locs}.",
        )
        return {"read_only": True, "action_blocked": False, "language": language, "response_text": text_out, "product_id": str(matched.product_id)}

    return {
        "read_only": True,
        "action_blocked": False,
        "language": language,
        "response_text": _msg(
            "Ask about low stock, expiring batches, quarantined/recalled batches, pending purchase orders, or a specific product name.",
            "कम स्टॉक, एक्सपायर होने वाले बैच, क्वारंटीन बैच, या किसी उत्पाद के स्टॉक के बारे में पूछें।",
            "ઓછો સ્ટોક, સમાપ્ત થતી બેચ, ક્વોરેન્ટાઇન બેચ અથવા કોઈ ચોક્કસ દવાના સ્ટોક વિશે પૂછો.",
        ),
    }
