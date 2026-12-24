"""Phase 8.15 A4 diagnostic report PDF rendering with Unicode font embedding, watermarks, and pagination."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.hospital import Hospital
from app.models.laboratory import LaboratoryReport, LaboratoryReportVersion

_FONT_REGISTERED = False
_FONT_NAME = "Helvetica"


def _ensure_unicode_font() -> str:
    global _FONT_REGISTERED, _FONT_NAME
    if _FONT_REGISTERED:
        return _FONT_NAME
    for cand in (
        Path(r"C:\Windows\Fonts\Nirmala.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ):
        if cand.is_file():
            try:
                pdfmetrics.registerFont(TTFont("SayViaLabUnicode", str(cand)))
                _FONT_NAME = "SayViaLabUnicode"
                break
            except Exception:
                continue
    _FONT_REGISTERED = True
    return _FONT_NAME


def render_laboratory_report_pdf(
    db: Session,
    *,
    hospital_id: UUID,
    report_id: UUID,
    version_number: int | None = None,
    allow_draft: bool = False,
) -> bytes:
    rpt = db.scalar(select(LaboratoryReport).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.report_id == report_id))
    if rpt is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_NOT_FOUND", "message": "Laboratory report not found."})
    target_ver = version_number or rpt.current_version
    ver = db.scalar(
        select(LaboratoryReportVersion).where(
            LaboratoryReportVersion.hospital_id == hospital_id,
            LaboratoryReportVersion.report_id == rpt.report_id,
            LaboratoryReportVersion.version_number == target_ver,
        )
    )
    if ver is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_REPORT_VERSION_NOT_FOUND", "message": "Report version not found."})
    if not allow_draft and ver.status not in {"released", "superseded"}:
        raise HTTPException(status_code=403, detail={"code": "DRAFT_REPORT_FORBIDDEN", "message": "Draft or unapproved report versions cannot be downloaded."})

    hosp = db.get(Hospital, hospital_id)
    snap = dict(ver.snapshot_json or {})
    font_name = _ensure_unicode_font()

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("LabTitle", parent=styles["Heading2"], fontName=font_name, fontSize=14, leading=18, textColor=colors.HexColor("#0E5888"))
    body_style = ParagraphStyle("LabBody", parent=styles["Normal"], fontName=font_name, fontSize=9.5, leading=13)
    small_style = ParagraphStyle("LabSmall", parent=styles["Normal"], fontName=font_name, fontSize=8, leading=11, textColor=colors.HexColor("#475569"))

    is_superseded = ver.status == "superseded" or target_ver < rpt.current_version

    def _draw_chrome(canvas, _doc):
        canvas.saveState()
        if is_superseded:
            canvas.setFont(font_name, 42)
            canvas.setFillColorRGB(0.85, 0.25, 0.25, alpha=0.18)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "SUPERSEDED REPORT")
            canvas.restoreState()
            canvas.saveState()
        canvas.setFont(font_name, 8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(16 * mm, 10 * mm, f"Ref: {rpt.report_reference} | v{ver.version_number} | Verify via SayVia Portal")
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    story = [
        Paragraph(f"{hosp.name if hosp else 'SayVia Hospital'} — DIAGNOSTIC LABORATORY REPORT", title_style),
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Report Ref:</b> {rpt.report_reference} (Version {ver.version_number} · {ver.status.upper()})<br/>"
            f"<b>Order Ref:</b> {snap.get('order_reference', '')} &nbsp;|&nbsp; "
            f"<b>Department:</b> {snap.get('lab_department_name', 'Diagnostics')}<br/>"
            f"<b>Patient:</b> {snap.get('patient_name', 'Patient')} &nbsp;|&nbsp; "
            f"<b>MRN:</b> {snap.get('patient_mrn') or 'N/A'} &nbsp;|&nbsp; "
            f"<b>Ordering Doctor:</b> {snap.get('ordering_doctor_name') or 'N/A'}<br/>"
            f"<b>Verified By:</b> {snap.get('reviewer_name') or 'Authorized Reviewer'} &nbsp;|&nbsp; "
            f"<b>Released:</b> {ver.released_at.strftime('%Y-%m-%d %H:%M UTC') if ver.released_at else 'Pending'}",
            body_style,
        ),
        Spacer(1, 4 * mm),
    ]
    if ver.amendment_reason:
        story.append(Paragraph(f"<b>Amendment Reason:</b> {ver.amendment_reason}", small_style))
        story.append(Spacer(1, 3 * mm))

    for item in snap.get("items", []):
        if not isinstance(item, dict):
            continue
        story.append(Paragraph(f"<b>{item.get('service_name', '')} ({item.get('service_code', '')})</b>", body_style))
        if item.get("summary_text"):
            story.append(Paragraph(str(item["summary_text"]), small_style))
        comps = item.get("components") or []
        if comps:
            rows = [["Parameter", "Result", "Unit", "Reference Range", "Flag"]]
            for c in comps:
                val = c.get("numeric_value") if c.get("numeric_value") is not None else (c.get("text_value") or "")
                rows.append(
                    [
                        Paragraph(str(c.get("component_name") or c.get("component_code") or ""), small_style),
                        Paragraph(str(val), small_style),
                        Paragraph(str(c.get("unit") or "-"), small_style),
                        Paragraph(str(c.get("reference_range_text") or "-"), small_style),
                        Paragraph(str(c.get("flag") or "Normal"), small_style),
                    ]
                )
            tbl = Table(rows, colWidths=[52 * mm, 28 * mm, 24 * mm, 48 * mm, 24 * mm], repeatRows=1)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0E5888")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, -1), font_name),
                        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.append(tbl)
        story.append(Spacer(1, 4 * mm))

    doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
    return buf.getvalue()
