"""Phase 8.16 multilingual laboratory voice & text assistant (EN/HI/GU) with deterministic DB queries."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.billing import BillableCharge
from app.models.laboratory import (
    DiagnosticAppointment,
    DiagnosticService,
    LaboratoryOrder,
    LaboratoryReport,
    LaboratoryResult,
)
from app.services.laboratory_catalog import list_diagnostic_services


def extract_lab_intent(transcript: str, language: str = "en-IN") -> dict[str, object]:
    q = transcript.strip().lower()
    if any(k in q for k in ("waiting for review", "pending review", "review queue", "समीक्षा", "રિવ્યુ")):
        intent = "get_pending_review_count"
    elif any(k in q for k in ("pending diagnostic", "pending order", "बाकी जांच", "પેન્ડિંગ તપાસ")):
        intent = "get_pending_orders_summary"
    elif any(k in q for k in ("add ", "prepare", "order ", "investigation", "जांच जोड़", "તપાસ ઉમેરો")):
        intent = "prepare_diagnostic_order_draft"
    elif any(k in q for k in ("latest approved", "patient report", "history")):
        intent = "get_patient_latest_reports"
    elif any(k in q for k in ("bill", "charge", "cost", "बिल", "બિલ", "કેટલું")):
        intent = "get_laboratory_bill"
    elif any(k in q for k in ("appointment", "when is my", "कब है", "ક્યારે છે")):
        intent = "get_diagnostic_appointment"
    elif any(k in q for k in ("where", "department", "कहाँ", "ક્યાં")):
        intent = "get_diagnostic_department_info"
    elif any(k in q for k in ("still pending", "बाकी", "બાકી")):
        intent = "get_pending_reports"
    else:
        intent = "get_diagnostic_report_status"

    return {
        "intent": intent,
        "language": language,
        "order_reference": None,
        "requires_authentication": True,
        "requires_confirmation": intent == "prepare_diagnostic_order_draft",
    }


def handle_patient_lab_voice_query(
    db: Session,
    *,
    hospital_id: UUID,
    patient_id: UUID,
    appointment_id: UUID,
    transcript: str,
    language: str = "en-IN",
) -> dict[str, object]:
    parsed = extract_lab_intent(transcript, language)
    intent = str(parsed["intent"])

    orders = db.scalars(
        select(LaboratoryOrder)
        .where(
            LaboratoryOrder.hospital_id == hospital_id,
            LaboratoryOrder.patient_id == patient_id,
            LaboratoryOrder.appointment_id == appointment_id,
        )
        .order_by(LaboratoryOrder.created_at.desc())
    ).all()
    order_ids = [o.order_id for o in orders]
    reports = (
        db.scalars(
            select(LaboratoryReport)
            .where(
                LaboratoryReport.hospital_id == hospital_id,
                LaboratoryReport.order_id.in_(order_ids),
                LaboratoryReport.status.in_(["released", "amended"]),
            )
            .order_by(LaboratoryReport.released_at.desc())
        ).all()
        if order_ids
        else []
    )

    if intent == "get_laboratory_bill":
        charges = db.scalars(
            select(BillableCharge).where(
                BillableCharge.hospital_id == hospital_id,
                BillableCharge.patient_id == patient_id,
                BillableCharge.appointment_id == appointment_id,
                BillableCharge.source_type == "laboratory",
                BillableCharge.status != "cancelled",
            )
        ).all()
        total = sum(float(c.net_amount) for c in charges)
        msg = {
            "hi-IN": f"इस विज़िट के लिए आपकी कुल लैब राशि ₹{total:.2f} है ({len(charges)} जांच)।",
            "gu-IN": f"આ મુલાકાત માટે તમારું કુલ લેબ બિલ ₹{total:.2f} છે ({len(charges)} તપાસ).",
        }.get(language, f"Your total laboratory charges for this visit are INR {total:.2f} across {len(charges)} investigation(s).")
        return {"intent": parsed, "response_text": msg, "lab_total": f"{total:.2f}", "charge_count": len(charges)}

    if intent == "get_diagnostic_appointment":
        dappts = (
            db.scalars(
                select(DiagnosticAppointment)
                .where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.order_id.in_(order_ids))
                .order_by(DiagnosticAppointment.scheduled_start.asc())
            ).all()
            if order_ids
            else []
        )
        if not dappts:
            msg = {
                "hi-IN": "इस विज़िट के लिए कोई डायग्नोस्टिक अपॉइंटमेंट शेड्यूल नहीं है।",
                "gu-IN": "આ મુલાકાત માટે કોઈ ડાયગ્નોસ્ટિક એપોઇન્ટમેન્ટ શેડ્યૂલ નથી.",
            }.get(language, "No diagnostic appointment is currently scheduled for this visit.")
        else:
            nxt = dappts[0]
            msg = f"Your diagnostic appointment is scheduled for {nxt.scheduled_start.strftime('%Y-%m-%d %H:%M UTC')} ({nxt.attendance_status})."
        return {"intent": parsed, "response_text": msg, "report_count": len(reports)}

    pending_orders = [o for o in orders if o.status not in {"released", "amended", "cancelled"}]
    if intent == "get_pending_reports":
        if not pending_orders:
            msg = {
                "hi-IN": "इस विज़िट की कोई भी रिपोर्ट अभी बाकी नहीं है।",
                "gu-IN": "આ મુલાકાતનો કોઈ રિપોર્ટ બાકી નથી.",
            }.get(language, "No diagnostic reports are currently pending for this visit.")
        else:
            refs = ", ".join(o.order_reference for o in pending_orders[:3])
            msg = {
                "hi-IN": f"आपकी {len(pending_orders)} जांच अभी प्रक्रिया में है ({refs})।",
                "gu-IN": f"તમારા {len(pending_orders)} રિપોર્ટ હજુ પ્રક્રિયામાં છે ({refs}).",
            }.get(language, f"You have {len(pending_orders)} pending investigation(s): {refs}.")
        return {"intent": parsed, "response_text": msg, "pending_count": len(pending_orders), "report_count": len(reports)}

    if reports:
        refs = ", ".join(f"{r.report_reference} (v{r.current_version})" for r in reports[:3])
        msg = {
            "hi-IN": f"आपकी {len(reports)} सत्यापित रिपोर्ट तैयार है: {refs}। कृपया अपने ट्रैकर से डाउनलोड करें।",
            "gu-IN": f"તમારો {len(reports)} ચકાસાયેલ રિપોર્ટ તૈયાર છે: {refs}. કૃપા કરીને તમારા ટ્રેકરમાંથી ડાઉનલોડ કરો.",
        }.get(language, f"You have {len(reports)} released diagnostic report(s): {refs}. You can download them from your tracker.")
    elif pending_orders:
        msg = {
            "hi-IN": "आपकी जांच अभी लैब में प्रक्रियाधीन है। रिपोर्ट तैयार होने पर यहां उपलब्ध होगी।",
            "gu-IN": "તમારી તપાસ હાલમાં પ્રક્રિયામાં છે. રિપોર્ટ તૈયાર થતાં અહીં ઉપલબ્ધ થશે.",
        }.get(language, f"Your investigation ({pending_orders[0].order_reference}) is currently {pending_orders[0].status.replace('_', ' ')}.")
    else:
        msg = {
            "hi-IN": "इस अपॉइंटमेंट के लिए कोई डायग्नोस्टिक ऑर्डर नहीं मिला।",
            "gu-IN": "આ એપોઇન્ટમેન્ટ માટે કોઈ ડાયગ્નોસ્ટિક ઓર્ડર મળ્યો નથી.",
        }.get(language, "No diagnostic orders were found for this appointment.")
    return {"intent": parsed, "response_text": msg, "report_count": len(reports), "pending_count": len(pending_orders)}


def handle_staff_lab_voice_query(
    db: Session,
    *,
    hospital_id: UUID,
    transcript: str,
    language: str = "en-IN",
    patient_id: UUID | None = None,
) -> dict[str, object]:
    parsed = extract_lab_intent(transcript, language)
    intent = str(parsed["intent"])

    if intent == "prepare_diagnostic_order_draft":
        catalog = list_diagnostic_services(db, hospital_id=hospital_id, active_only=True)
        q_low = transcript.lower()
        matched: list[dict[str, str]] = []
        for svc in catalog:
            terms = [svc.display_name.lower(), svc.code.lower(), *(a.lower() for a in (svc.aliases_json or []))]
            if any(t and t in q_low for t in terms):
                matched.append({"service_id": str(svc.service_id), "code": svc.code, "display_name": svc.display_name})
        return {
            "intent": parsed,
            "draft_services": matched,
            "requires_doctor_confirmation": True,
            "response_text": (
                f"Prepared draft with {len(matched)} matching catalog service(s). Please confirm before submitting."
                if matched
                else "No exact catalog service matched your request. Please clarify the investigation name."
            ),
        }

    if intent == "get_pending_review_count":
        cnt = int(
            db.scalar(
                select(func.count(LaboratoryResult.result_id)).where(
                    LaboratoryResult.hospital_id == hospital_id,
                    LaboratoryResult.status == "submitted",
                )
            )
            or 0
        )
        return {"intent": parsed, "pending_review_count": cnt, "response_text": f"There are {cnt} diagnostic result(s) waiting for review."}

    if intent == "get_patient_latest_reports" and patient_id is not None:
        rpts = db.scalars(
            select(LaboratoryReport)
            .where(
                LaboratoryReport.hospital_id == hospital_id,
                LaboratoryReport.patient_id == patient_id,
                LaboratoryReport.status.in_(["released", "amended"]),
            )
            .order_by(LaboratoryReport.released_at.desc())
            .limit(5)
        ).all()
        return {
            "intent": parsed,
            "reports": [{"report_id": str(r.report_id), "report_reference": r.report_reference, "version": r.current_version} for r in rpts],
            "response_text": f"Found {len(rpts)} released report(s) for the patient.",
        }

    pending_cnt = int(
        db.scalar(
            select(func.count(LaboratoryOrder.order_id)).where(
                LaboratoryOrder.hospital_id == hospital_id,
                LaboratoryOrder.status.notin_(["released", "amended", "cancelled"]),
            )
        )
        or 0
    )
    return {"intent": parsed, "pending_orders_count": pending_cnt, "response_text": f"There are {pending_cnt} pending diagnostic order(s)."}
