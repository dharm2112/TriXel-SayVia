"""Backend A4 printable PDF generation for prescriptions using ReportLab and QR verification."""

from __future__ import annotations

import io
from pathlib import Path
from uuid import UUID
from xml.sax.saxutils import escape

import qrcode
from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.prescription import Prescription, PrescriptionVersion
from app.services.audit import record_audit_event
from app.services.medical_file import assert_doctor_patient_access
from app.services.prescriptions import _build_version_snapshot

_UNICODE_FONT_REGISTERED: str | None = None


def _ensure_unicode_font() -> str:
    global _UNICODE_FONT_REGISTERED
    if _UNICODE_FONT_REGISTERED is not None:
        return _UNICODE_FONT_REGISTERED

    candidates = [
        ("NirmalaUI", r"C:\Windows\Fonts\Nirmala.ttc"),
        ("NotoSansDevanagari", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("ArialUnicode", r"C:\Windows\Fonts\arial.ttf"),
    ]
    for font_name, font_path in candidates:
        if Path(font_path).exists():
            try:
                if font_path.lower().endswith(".ttc"):
                    pdfmetrics.registerFont(TTFont(font_name, font_path, subfontIndex=0))
                else:
                    pdfmetrics.registerFont(TTFont(font_name, font_path))
                _UNICODE_FONT_REGISTERED = font_name
                return font_name
            except Exception:
                continue
    _UNICODE_FONT_REGISTERED = "Helvetica"
    return "Helvetica"


def _build_qr_image(payload: str) -> Image:
    qr = qrcode.QRCode(version=1, box_size=4, border=1)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return Image(buf, width=22 * mm, height=22 * mm)


def render_prescription_pdf_bytes(
    *,
    snapshot: dict[str, object],
    status: str,
    version_number: int,
    approved_at_iso: str | None,
    cancellation_reason: str | None = None,
    amendment_reason: str | None = None,
    is_production_issued: bool = False,
) -> bytes:
    font_name = _ensure_unicode_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"SayVia Prescription {snapshot.get('prescription_reference', '')}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("SayViaTitle", parent=styles["Heading1"], fontName=font_name, fontSize=15, textColor=colors.HexColor("#0F172A"))
    meta_style = ParagraphStyle("SayViaMeta", parent=styles["Normal"], fontName=font_name, fontSize=9, leading=13, textColor=colors.HexColor("#334155"))
    cell_style = ParagraphStyle("SayViaCell", parent=styles["Normal"], fontName=font_name, fontSize=8.5, leading=11, textColor=colors.HexColor("#0F172A"))
    banner_style = ParagraphStyle("SayViaBanner", parent=styles["Heading2"], fontName=font_name, fontSize=11, textColor=colors.HexColor("#B91C1C"))

    rx_ref = str(snapshot.get("prescription_reference") or "DRAFT")
    qr_payload = f"SAYVIA-RX:{rx_ref}:V{version_number}:{status.upper()}"
    esc = lambda v: escape(str(v or ""))

    def _draw_chrome(canvas_obj, _doc_obj) -> None:
        canvas_obj.saveState()
        if status in {"draft", "awaiting_review"}:
            canvas_obj.setFont("Helvetica-Bold", 38)
            canvas_obj.setFillColor(colors.Color(0.8, 0.2, 0.2, alpha=0.14))
            canvas_obj.translate(A4[0] / 2, A4[1] / 2)
            canvas_obj.rotate(35)
            canvas_obj.drawCentredString(0, 0, "DRAFT - NOT APPROVED")
        elif status == "cancelled":
            canvas_obj.setFont("Helvetica-Bold", 42)
            canvas_obj.setFillColor(colors.Color(0.75, 0.1, 0.1, alpha=0.16))
            canvas_obj.translate(A4[0] / 2, A4[1] / 2)
            canvas_obj.rotate(35)
            canvas_obj.drawCentredString(0, 0, "CANCELLED")
        elif status == "superseded":
            canvas_obj.setFont("Helvetica-Bold", 38)
            canvas_obj.setFillColor(colors.Color(0.6, 0.4, 0.1, alpha=0.16))
            canvas_obj.translate(A4[0] / 2, A4[1] / 2)
            canvas_obj.rotate(35)
            canvas_obj.drawCentredString(0, 0, "SUPERSEDED VERSION")
        canvas_obj.restoreState()

        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(colors.HexColor("#64748B"))
        canvas_obj.drawString(16 * mm, 10 * mm, f"SayVia Clinical Record | Ref: {rx_ref} | v{version_number}")
        canvas_obj.drawRightString(A4[0] - 16 * mm, 10 * mm, f"Page {canvas_obj.getPageNumber()}")
        canvas_obj.restoreState()

    story: list[object] = []

    qr_img = _build_qr_image(qr_payload)
    header_left = Paragraph(
        f"<b>{esc(snapshot.get('hospital_name', 'SayVia Hospital'))}</b><br/>"
        f"<font size='9'>Attending Physician: {esc(snapshot.get('doctor_name', ''))} "
        f"({esc(snapshot.get('department_name', ''))})</font><br/>"
        f"<font size='9'>Rx Reference: <b>{esc(rx_ref)}</b> | Version: v{version_number} | Status: <b>{esc(status.upper())}</b></font>",
        title_style,
    )
    header_table = Table([[header_left, qr_img]], colWidths=[148 * mm, 28 * mm])
    header_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    story.append(header_table)
    story.append(Spacer(1, 4 * mm))

    if not is_production_issued:
        story.append(
            Paragraph(
                "DEMO / DEVELOPMENT DOCUMENT — INTERNAL APPLICATION RECORD ONLY (NOT FOR CLINICAL DISPENSING)",
                meta_style,
            )
        )
        story.append(Spacer(1, 2 * mm))

    if status == "cancelled":
        story.append(Paragraph(f"CANCELLED PRESCRIPTION — {esc(cancellation_reason or 'Cancelled by clinician')}", banner_style))
        story.append(Spacer(1, 2 * mm))
    elif status == "superseded":
        story.append(Paragraph("SUPERSEDED PRESCRIPTION VERSION — Refer to latest approved version.", banner_style))
        story.append(Spacer(1, 2 * mm))
    elif status in {"draft", "awaiting_review"}:
        story.append(Paragraph("DRAFT - NOT APPROVED FOR DISPENSING", banner_style))
        story.append(Spacer(1, 2 * mm))

    if amendment_reason:
        story.append(Paragraph(f"<b>Amendment Reason:</b> {esc(amendment_reason)}", meta_style))
        story.append(Spacer(1, 2 * mm))

    patient_dob_or_age = snapshot.get("patient_dob") or (
        f"{snapshot['patient_age_years']} yrs (reported)" if snapshot.get("patient_age_years") else "Not recorded"
    )
    patient_meta = (
        f"<b>Patient:</b> {esc(snapshot.get('patient_name', ''))} &nbsp;&nbsp; "
        f"<b>MRN:</b> {esc(snapshot.get('patient_mrn') or 'Pending')} &nbsp;&nbsp; "
        f"<b>DOB / Age:</b> {esc(patient_dob_or_age)}<br/>"
        f"<b>Diagnosis / Assessment:</b> {esc(snapshot.get('diagnosis') or 'See consultation note')}<br/>"
        f"<b>Approved At:</b> {esc(approved_at_iso or 'Pending clinician approval')}"
    )
    story.append(Paragraph(patient_meta, meta_style))
    story.append(Spacer(1, 5 * mm))

    table_data: list[list[object]] = [
        [
            Paragraph("<b>#</b>", cell_style),
            Paragraph("<b>Medication</b>", cell_style),
            Paragraph("<b>Dose &amp; Route</b>", cell_style),
            Paragraph("<b>Frequency &amp; Timing</b>", cell_style),
            Paragraph("<b>Duration &amp; Qty</b>", cell_style),
            Paragraph("<b>Instructions</b>", cell_style),
        ]
    ]

    items = snapshot.get("items") or []
    for idx, item in enumerate(items, start=1):  # type: ignore[arg-type]
        med_label = f"<b>{esc(item.get('medication_name', ''))}</b>"
        if item.get("formulation") or item.get("strength"):
            med_label += f"<br/>{esc(item.get('formulation') or '')} {esc(item.get('strength') or '')}{esc(item.get('strength_unit') or '')}".strip()
        dose_label = f"{esc(item.get('dose') or '')} {esc(item.get('dose_unit') or '')}<br/>{esc(item.get('route') or '')}".strip()
        freq_label = f"{'As needed (PRN)' if item.get('as_needed') else esc(item.get('frequency') or '')}<br/>{esc(item.get('timing') or '')}".strip()
        dur_label = f"{esc(item.get('duration') or '')} {esc(item.get('duration_unit') or '')}<br/>Qty: {esc(item.get('quantity') or '-')} {esc(item.get('quantity_unit') or '')}".strip()
        instr_label = esc(item.get("patient_instructions") or item.get("additional_notes") or "-")
        table_data.append(
            [
                Paragraph(str(idx), cell_style),
                Paragraph(med_label, cell_style),
                Paragraph(dose_label, cell_style),
                Paragraph(freq_label, cell_style),
                Paragraph(dur_label, cell_style),
                Paragraph(instr_label, cell_style),
            ]
        )

    med_table = Table(
        table_data,
        colWidths=[8 * mm, 44 * mm, 28 * mm, 34 * mm, 28 * mm, 36 * mm],
        repeatRows=1,
    )
    med_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(med_table)

    if snapshot.get("patient_instructions"):
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"<b>General Advice:</b> {esc(snapshot['patient_instructions'])}", meta_style))

    story.append(Spacer(1, 10 * mm))
    story.append(
        Paragraph(
            f"<b>Clinician Verification:</b> {esc(snapshot.get('doctor_name', ''))} "
            f"(Internal SayVia record — not a qualified e-signature)",
            meta_style,
        )
    )

    doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
    return buf.getvalue()


def generate_prescription_pdf(
    db: Session,
    *,
    hospital_id: UUID,
    prescription_id: UUID,
    doctor_id: UUID,
    actor_user_id: UUID,
    version_number: int | None = None,
) -> tuple[bytes, str]:
    rx = db.scalar(
        select(Prescription).where(
            Prescription.hospital_id == hospital_id,
            Prescription.prescription_id == prescription_id,
        )
    )
    if rx is None:
        raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_NOT_FOUND", "message": "Prescription was not found."})
    if rx.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail={"code": "PRESCRIPTION_ACCESS_DENIED", "message": "You are not assigned to this prescription."})
    assert_doctor_patient_access(
        db,
        hospital_id=hospital_id,
        doctor_id=doctor_id,
        patient_id=rx.patient_id,
        actor_user_id=actor_user_id,
        action="prescription_pdf_download",
    )

    if version_number is not None:
        ver = db.scalar(
            select(PrescriptionVersion).where(
                PrescriptionVersion.prescription_id == rx.prescription_id,
                PrescriptionVersion.version_number == version_number,
            )
        )
        if ver is None:
            raise HTTPException(status_code=404, detail={"code": "PRESCRIPTION_VERSION_NOT_FOUND", "message": "Requested prescription version was not found."})
        pdf_bytes = render_prescription_pdf_bytes(
            snapshot=ver.snapshot_json,
            status=ver.status_at_version if rx.status != "cancelled" else "cancelled",
            version_number=ver.version_number,
            approved_at_iso=ver.approved_at.isoformat(),
            cancellation_reason=rx.cancellation_reason,
            amendment_reason=ver.amendment_reason,
        )
        filename = f"{rx.prescription_reference}-v{ver.version_number}.pdf"
    elif rx.status in {"approved", "cancelled"}:
        ver = db.scalar(
            select(PrescriptionVersion)
            .where(PrescriptionVersion.prescription_id == rx.prescription_id)
            .order_by(PrescriptionVersion.version_number.desc())
        )
        snapshot = ver.snapshot_json if ver else _build_version_snapshot(db, rx)
        pdf_bytes = render_prescription_pdf_bytes(
            snapshot=snapshot,
            status=rx.status,
            version_number=ver.version_number if ver else rx.current_version,
            approved_at_iso=ver.approved_at.isoformat() if ver else None,
            cancellation_reason=rx.cancellation_reason,
            amendment_reason=ver.amendment_reason if ver else None,
        )
        filename = f"{rx.prescription_reference}-v{rx.current_version}.pdf"
    else:
        snapshot = _build_version_snapshot(db, rx)
        pdf_bytes = render_prescription_pdf_bytes(
            snapshot=snapshot,
            status=rx.status,
            version_number=rx.current_version,
            approved_at_iso=None,
        )
        filename = f"{rx.prescription_reference}-draft.pdf"

    record_audit_event(
        db,
        "prescription.pdf_generated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="prescription",
        target_id=rx.prescription_id,
        details={"filename": filename},
        commit=True,
    )
    return pdf_bytes, filename
