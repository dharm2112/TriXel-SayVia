"""Phase 9 structured report generation and CSV/PDF/XLSX export service."""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
from io import BytesIO, StringIO
import os
from pathlib import Path
from uuid import UUID
import xml.sax.saxutils as xml_escape
import zipfile

from fastapi import HTTPException
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Hospital, ReportExportJob
from app.services.admin_analytics import (
    get_financial_analytics,
    get_laboratory_analytics,
    get_operations_analytics,
    get_pharmacy_inventory_analytics,
)
from app.services.admin_operations import list_audit_events_filtered
from app.services.audit import record_audit_event

EXPORT_DIR = Path(os.environ.get("SAYVIA_EXPORT_DIR", "backend/data/exports")).resolve()
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def escape_spreadsheet_cell(val: object) -> str:
    s = "" if val is None else str(val)
    if s and s[0] in _FORMULA_PREFIXES:
        return "'" + s
    return s


def _build_report_rows(
    db: Session,
    *,
    hospital_id: UUID,
    report_type: str,
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
    permissions: frozenset[str] = frozenset(),
) -> tuple[str, list[str], list[list[str]], dict[str, object]]:
    if report_type in {"daily_operations", "appointment_summary", "department_workload", "queue_performance"}:
        if "analytics:operations:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Missing operations analytics permission."})
        ops = get_operations_analytics(db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date)
        ap = ops["appointments"]  # type: ignore[assignment]
        pat = ops["patients"]  # type: ignore[assignment]
        qw = ops["queue_and_wait"]  # type: ignore[assignment]
        headers = ["Metric", "Value", "Range", "Timezone"]
        rkey = str(ops["range"]["key"])  # type: ignore[index]
        tz = str(ops["range"]["timezone"])  # type: ignore[index]
        rows = [
            ["Unique Patients", str(pat["unique_patients"]), rkey, tz],
            ["New Patients", str(pat["new_patients"]), rkey, tz],
            ["Returning Patients", str(pat["returning_patients"]), rkey, tz],
            ["Total Scheduled Appointments", str(ap["total_scheduled"]), rkey, tz],
            ["Completed Appointments", str(ap["completed"]), rkey, tz],
            ["Cancelled Appointments", str(ap["cancelled"]), rkey, tz],
            ["No-Show Appointments", str(ap["no_show"]), rkey, tz],
            ["Waiting Appointments", str(ap["waiting"]), rkey, tz],
            ["Completion Rate (%)", str(ap["completion_rate_pct"] or "N/A"), rkey, tz],
            ["Average Wait (min)", str(qw["avg_wait_minutes"] or "N/A"), rkey, tz],
            ["Median Wait (min)", str(qw["median_wait_minutes"] or "N/A"), rkey, tz],
        ]
        for dw in ops["department_workload"]:  # type: ignore[attr-defined]
            rows.append([f"Dept: {dw['department_name']}", f"Scheduled={dw['scheduled']}, Completed={dw['completed']}", rkey, tz])
        return f"Operations Report ({report_type})", headers, rows, ops

    if report_type in {"daily_collections", "outstanding_invoices", "payment_summary", "refund_report", "cashier_shift"}:
        if "analytics:financial:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Missing financial analytics permission."})
        fin = get_financial_analytics(db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date)
        rkey = str(fin["range"]["key"])  # type: ignore[index]
        tz = str(fin["range"]["timezone"])  # type: ignore[index]
        headers = ["Financial Metric", "Amount (INR)", "Range", "Timezone"]
        rows = [
            ["Gross Invoiced", str(fin["gross_invoiced"]), rkey, tz],
            ["Approved Discounts & Credits", str(fin["approved_discounts_and_credits"]), rkey, tz],
            ["Net Invoiced", str(fin["net_invoiced"]), rkey, tz],
            ["External Collections", str(fin["external_collections"]), rkey, tz],
            ["Cash Collections", str(fin["cash_collections"]), rkey, tz],
            ["Digital Collections", str(fin["digital_collections"]), rkey, tz],
            ["Advance Applied", str(fin["advance_applied"]), rkey, tz],
            ["Confirmed Refunds", str(fin["confirmed_refunds"]), rkey, tz],
            ["Net Retained Collections", str(fin["net_retained_collections"]), rkey, tz],
            ["Outstanding Receivables", str(fin["outstanding_receivables"]), rkey, tz],
        ]
        return f"Financial Report ({report_type})", headers, rows, fin

    if report_type in {"pharmacy_fulfillment", "inventory_summary", "stock_shortage", "upcoming_expiry"}:
        if "analytics:pharmacy:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Missing pharmacy/inventory permission."})
        pi = get_pharmacy_inventory_analytics(db, hospital_id=hospital_id)
        ph = pi["pharmacy"]  # type: ignore[assignment]
        inv = pi["inventory"]  # type: ignore[assignment]
        headers = ["Category", "Metric", "Count"]
        rows = [
            ["Pharmacy", "Pending Orders", str(ph["pending_orders"])],
            ["Pharmacy", "Ready for Collection", str(ph["ready_for_collection"])],
            ["Pharmacy", "Partially Dispensed", str(ph["partially_dispensed"])],
            ["Pharmacy", "Completed Dispensed", str(ph["completed_dispensed"])],
            ["Inventory", "Active Products", str(inv["active_products"])],
            ["Inventory", "Low Stock Products", str(inv["low_stock_products"])],
            ["Inventory", "Out of Stock Products", str(inv["out_of_stock_products"])],
            ["Inventory", "Expiring Batches (30d)", str(inv["expiring_batches_30d"])],
            ["Inventory", "Recalled Batches", str(inv["recalled_batches"])],
        ]
        return f"Pharmacy & Inventory Report ({report_type})", headers, rows, pi

    if report_type in {"diagnostic_workload", "laboratory_turnaround"}:
        if "analytics:laboratory:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Missing laboratory analytics permission."})
        lab = get_laboratory_analytics(db, hospital_id=hospital_id)
        headers = ["Laboratory Metric", "Value"]
        rows = [[k, str(v)] for k, v in lab.items() if k != "freshness_timestamp"]
        return f"Laboratory Report ({report_type})", headers, rows, lab

    if report_type == "administrative_audit":
        if "audit:export" not in permissions and "audit:read" not in permissions:
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Missing audit export permission."})
        evs = list_audit_events_filtered(db, hospital_id=hospital_id, limit=250)
        headers = ["Occurred At", "Action", "Outcome", "Actor", "Target Type"]
        rows = [[str(e["occurred_at"] or ""), str(e["action"]), str(e["outcome"]), str(e["actor_name"] or ""), str(e["target_type"] or "")] for e in evs]
        return "Administrative Audit Report", headers, rows, {"count": len(rows)}

    raise HTTPException(status_code=422, detail={"code": "UNSUPPORTED_REPORT_TYPE", "message": f"Unsupported report_type '{report_type}'."})


def _render_csv(headers: list[str], rows: list[list[str]]) -> bytes:
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow([escape_spreadsheet_cell(h) for h in headers])
    for row in rows:
        writer.writerow([escape_spreadsheet_cell(c) for c in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _render_pdf(title: str, hospital_name: str, timezone_name: str, headers: list[str], rows: list[list[str]]) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 48
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, y, f"{hospital_name} — {title}")
    y -= 18
    c.setFont("Helvetica", 9)
    c.drawString(40, y, f"Generated: {datetime.now(timezone.utc).isoformat()} | Timezone: {timezone_name}")
    y -= 22
    c.setFont("Helvetica-Bold", 10)
    c.drawString(40, y, " | ".join(headers))
    y -= 14
    c.setFont("Helvetica", 9)
    for row in rows:
        if y < 48:
            c.showPage()
            y = height - 48
            c.setFont("Helvetica", 9)
        line = " | ".join(row)
        c.drawString(40, y, line[:110])
        y -= 13
    c.save()
    return buf.getvalue()


def _render_xlsx(headers: list[str], rows: list[list[str]]) -> bytes:
    """Build a valid minimal OOXML .xlsx package with formula-injection escaping."""
    all_rows = [[escape_spreadsheet_cell(h) for h in headers]] + [[escape_spreadsheet_cell(c) for c in r] for r in rows]
    sheet_rows_xml: list[str] = []
    for r_idx, row in enumerate(all_rows, start=1):
        cells_xml: list[str] = []
        for c_idx, val in enumerate(row, start=1):
            col_letter = chr(64 + c_idx) if c_idx <= 26 else f"A{chr(64 + c_idx - 26)}"
            ref = f"{col_letter}{r_idx}"
            esc = xml_escape.escape(val)
            cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc}</t></is></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        "</worksheet>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def create_and_run_export_job(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    permissions: frozenset[str],
    report_type: str,
    export_format: str,
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, object]:
    fmt = export_format.strip().lower()
    if fmt not in {"csv", "pdf", "xlsx"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_EXPORT_FORMAT", "message": "Format must be csv, pdf, or xlsx."})

    hosp = db.get(Hospital, hospital_id)
    if hosp is None:
        raise HTTPException(status_code=404, detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital not found."})

    job = ReportExportJob(
        hospital_id=hospital_id,
        report_type=report_type,
        export_format=fmt,
        filters_json={"date_range": date_range, "start_date": start_date.isoformat() if start_date else None, "end_date": end_date.isoformat() if end_date else None},
        status="processing",
        requested_by_user_id=actor_user_id,
    )
    db.add(job)
    db.flush()

    title, headers, rows, summary = _build_report_rows(
        db,
        hospital_id=hospital_id,
        report_type=report_type,
        date_range=date_range,
        start_date=start_date,
        end_date=end_date,
        permissions=permissions,
    )
    if fmt == "csv":
        payload = _render_csv(headers, rows)
    elif fmt == "pdf":
        payload = _render_pdf(title, hosp.name, hosp.timezone or "Asia/Kolkata", headers, rows)
    else:
        payload = _render_xlsx(headers, rows)

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    rel_name = f"{hospital_id}_{job.job_id}.{fmt}"
    (EXPORT_DIR / rel_name).write_bytes(payload)

    now = datetime.now(timezone.utc)
    job.status = "completed"
    job.row_count = len(rows)
    job.summary_json = {"title": title, "row_count": len(rows)}
    job.storage_key = rel_name
    job.completed_at = now
    job.expires_at = now + timedelta(hours=24)

    record_audit_event(
        db,
        "admin.export.generated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="report_export_job",
        target_id=job.job_id,
        details={"report_type": report_type, "format": fmt, "rows": str(len(rows))},
        commit=False,
    )
    db.commit()
    return {
        "job_id": str(job.job_id),
        "report_type": job.report_type,
        "export_format": job.export_format,
        "status": job.status,
        "row_count": job.row_count,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
    }


def list_export_jobs(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(select(ReportExportJob).where(ReportExportJob.hospital_id == hospital_id).order_by(ReportExportJob.created_at.desc()).limit(50)).all()
    return [
        {
            "job_id": str(j.job_id),
            "report_type": j.report_type,
            "export_format": j.export_format,
            "status": j.status,
            "row_count": j.row_count,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "expires_at": j.expires_at.isoformat() if j.expires_at else None,
        }
        for j in rows
    ]


def download_export_job_bytes(
    db: Session, *, hospital_id: UUID, job_id: UUID, actor_user_id: UUID, permissions: frozenset[str]
) -> tuple[ReportExportJob, bytes, str]:
    job = db.scalar(select(ReportExportJob).where(ReportExportJob.hospital_id == hospital_id, ReportExportJob.job_id == job_id))
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "EXPORT_NOT_FOUND", "message": "Export job not found."})
    if job.report_type in {"daily_collections", "outstanding_invoices", "payment_summary", "refund_report", "cashier_shift"} and "analytics:financial:read" not in permissions:
        raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Financial export permission required."})
    if job.report_type == "administrative_audit" and "audit:export" not in permissions and "audit:read" not in permissions:
        raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Audit export permission required."})
    if job.expires_at and (job.expires_at if job.expires_at.tzinfo else job.expires_at.replace(tzinfo=timezone.utc)) < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail={"code": "EXPORT_EXPIRED", "message": "Export download has expired."})
    if not job.storage_key:
        raise HTTPException(status_code=404, detail={"code": "EXPORT_FILE_MISSING", "message": "Export file is unavailable."})
    target = (EXPORT_DIR / job.storage_key).resolve()
    if EXPORT_DIR not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail={"code": "EXPORT_FILE_MISSING", "message": "Export file is unavailable."})

    media = {
        "csv": "text/csv; charset=utf-8",
        "pdf": "application/pdf",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }[job.export_format]
    record_audit_event(
        db,
        "admin.export.downloaded",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="report_export_job",
        target_id=job.job_id,
        commit=True,
    )
    return job, target.read_bytes(), media
