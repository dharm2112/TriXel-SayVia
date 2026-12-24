"""Phase 9 centralized, permission-aware, timezone-accurate hospital analytics service."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import statistics
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AdministrativeAlert,
    Appointment,
    AppointmentSlot,
    BillableCharge,
    CashierShift,
    CreditNote,
    Department,
    DiagnosticAppointment,
    DiagnosticResource,
    Doctor,
    Encounter,
    FinancialReconciliation,
    Hospital,
    HospitalHoliday,
    InventoryBalance,
    InventoryBatch,
    InventoryProduct,
    InventoryRecall,
    InventoryReservation,
    Invoice,
    LaboratoryAlert,
    LaboratoryOrder,
    LaboratoryOrderItem,
    LaboratoryReport,
    LaboratoryReportVersion,
    LaboratoryResult,
    Patient,
    PatientAdvance,
    Payment,
    PaymentAllocation,
    PharmacyClarification,
    PharmacyOrder,
    PurchaseOrder,
    QueueEntry,
    Refund,
    SpecimenRecord,
    StaffLeaveRequest,
    StaffShift,
)

METRIC_DEFINITIONS: dict[str, dict[str, str]] = {
    "unique_patients": {
        "name": "Unique Patients",
        "definition": "Distinct patients with at least one scheduled or active visit in the reporting period.",
        "source_tables": "appointments",
        "permission": "analytics:operations:read",
        "timestamp": "appointments.starts_at",
    },
    "new_patients": {
        "name": "New Patients",
        "definition": "Patients created within the reporting period.",
        "source_tables": "patients",
        "permission": "analytics:operations:read",
        "timestamp": "patients.created_at",
    },
    "returning_patients": {
        "name": "Returning Patients",
        "definition": "Distinct patients with visits in the period whose patient record was created before the period start.",
        "source_tables": "appointments, patients",
        "permission": "analytics:operations:read",
        "timestamp": "appointments.starts_at",
    },
    "appointment_utilization": {
        "name": "Appointment Utilization (%)",
        "definition": "Booked slots divided by total non-cancelled slots in the period.",
        "source_tables": "appointment_slots",
        "permission": "analytics:operations:read",
        "timestamp": "appointment_slots.starts_at",
    },
    "cancellation_rate": {
        "name": "Cancellation Rate (%)",
        "definition": "Cancelled appointments divided by total scheduled appointments in the period.",
        "source_tables": "appointments",
        "permission": "analytics:operations:read",
        "timestamp": "appointments.starts_at",
    },
    "no_show_rate": {
        "name": "No-Show Rate (%)",
        "definition": "No-show appointments divided by total scheduled appointments in the period.",
        "source_tables": "appointments",
        "permission": "analytics:operations:read",
        "timestamp": "appointments.starts_at",
    },
    "waiting_time_avg_median": {
        "name": "Check-in to Consultation Wait Time",
        "definition": "Minutes elapsed from check-in to consultation call/start for queue entries in the period.",
        "source_tables": "queue_entries",
        "permission": "analytics:operations:read",
        "timestamp": "queue_entries.checked_in_at",
    },
    "gross_invoiced_amount": {
        "name": "Gross Invoiced Amount",
        "definition": "Sum of subtotal_amount across non-voided invoices issued in the period.",
        "source_tables": "billing_invoices",
        "permission": "analytics:financial:read",
        "timestamp": "billing_invoices.issued_at",
    },
    "net_invoiced_amount": {
        "name": "Net Invoiced Amount",
        "definition": "Gross invoiced minus approved discounts and credit notes for non-voided invoices in the period.",
        "source_tables": "billing_invoices",
        "permission": "analytics:financial:read",
        "timestamp": "billing_invoices.issued_at",
    },
    "external_collections": {
        "name": "External Collections",
        "definition": "Confirmed captured external payments (cash + digital), excluding advance applications and credits.",
        "source_tables": "billing_payments",
        "permission": "analytics:financial:read",
        "timestamp": "billing_payments.captured_at",
    },
    "outstanding_receivables": {
        "name": "Outstanding Receivables",
        "definition": "Current unpaid balance across non-voided issued invoices.",
        "source_tables": "billing_invoices",
        "permission": "analytics:financial:read",
        "timestamp": "billing_invoices.issued_at",
    },
    "diagnostic_turnaround_time": {
        "name": "Diagnostic Turnaround Time (min)",
        "definition": "Average minutes from laboratory order creation to first report release.",
        "source_tables": "lab_orders, lab_reports",
        "permission": "analytics:laboratory:read",
        "timestamp": "lab_reports.released_at",
    },
}


def resolve_date_range(
    db: Session,
    *,
    hospital_id: UUID,
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
    now_utc: datetime | None = None,
) -> dict[str, object]:
    hosp = db.get(Hospital, hospital_id)
    if hosp is None:
        raise HTTPException(status_code=404, detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital not found."})
    tz_name = hosp.timezone or "Asia/Kolkata"
    tz = ZoneInfo(tz_name)
    now = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    today = now.date()

    if date_range == "custom":
        if start_date is None or end_date is None or end_date < start_date:
            raise HTTPException(status_code=422, detail={"code": "INVALID_DATE_RANGE", "message": "Valid start_date and end_date are required for custom range."})
        s_local_date, e_local_date = start_date, end_date
    elif date_range == "yesterday":
        s_local_date = e_local_date = today - timedelta(days=1)
    elif date_range == "last_7_days":
        s_local_date, e_local_date = today - timedelta(days=6), today
    elif date_range == "last_30_days":
        s_local_date, e_local_date = today - timedelta(days=29), today
    elif date_range == "current_month":
        s_local_date, e_local_date = today.replace(day=1), today
    elif date_range == "previous_month":
        first_cur = today.replace(day=1)
        last_prev = first_cur - timedelta(days=1)
        s_local_date, e_local_date = last_prev.replace(day=1), last_prev
    elif date_range == "current_quarter":
        q_start_month = ((today.month - 1) // 3) * 3 + 1
        s_local_date, e_local_date = today.replace(month=q_start_month, day=1), today
    else:
        date_range = "today"
        s_local_date = e_local_date = today

    start_local = datetime.combine(s_local_date, time.min, tzinfo=tz)
    end_local = datetime.combine(e_local_date + timedelta(days=1), time.min, tzinfo=tz)
    span_days = (e_local_date - s_local_date).days + 1
    prev_end_local = start_local
    prev_start_local = prev_end_local - timedelta(days=span_days)

    return {
        "range_key": date_range,
        "timezone": tz_name,
        "local_start_date": s_local_date.isoformat(),
        "local_end_date": e_local_date.isoformat(),
        "start_utc": start_local.astimezone(timezone.utc),
        "end_utc": end_local.astimezone(timezone.utc),
        "prev_start_utc": prev_start_local.astimezone(timezone.utc),
        "prev_end_utc": prev_end_local.astimezone(timezone.utc),
        "today_local": today,
    }


def _pct(num: int | float, denom: int | float) -> float | None:
    if not denom:
        return None
    return round((float(num) / float(denom)) * 100.0, 2)


def _growth(cur: float, prev: float) -> float | None:
    if prev == 0:
        return None
    return round(((cur - prev) / prev) * 100.0, 2)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def get_operations_analytics(
    db: Session,
    *,
    hospital_id: UUID,
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
    department_id: UUID | None = None,
    now_utc: datetime | None = None,
) -> dict[str, object]:
    bounds = resolve_date_range(db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date, now_utc=now_utc)
    s_utc: datetime = bounds["start_utc"]  # type: ignore[assignment]
    e_utc: datetime = bounds["end_utc"]  # type: ignore[assignment]
    ps_utc: datetime = bounds["prev_start_utc"]  # type: ignore[assignment]
    pe_utc: datetime = bounds["prev_end_utc"]  # type: ignore[assignment]
    tz = ZoneInfo(str(bounds["timezone"]))

    doc_filter_ids: list[UUID] | None = None
    if department_id is not None:
        doc_filter_ids = list(
            db.scalars(select(Doctor.doctor_id).where(Doctor.hospital_id == hospital_id, Doctor.department_id == department_id)).all()
        )

    def _appt_query(start: datetime, end: datetime):
        stmt = select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.starts_at >= start,
            Appointment.starts_at < end,
        )
        if doc_filter_ids is not None:
            stmt = stmt.where(Appointment.doctor_id.in_(doc_filter_ids) if doc_filter_ids else Appointment.doctor_id.is_(None))
        return list(db.scalars(stmt).all())

    appts = _appt_query(s_utc, e_utc)
    prev_appts = _appt_query(ps_utc, pe_utc)

    total_scheduled = len(appts)
    completed = sum(1 for a in appts if a.status == "completed")
    cancelled = sum(1 for a in appts if a.status == "cancelled")
    no_show = sum(1 for a in appts if a.status == "no_show")
    waiting = int(
        db.scalar(
            select(func.count(QueueEntry.queue_entry_id)).where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.queue_date >= bounds["start_utc"].astimezone(tz).date(),  # type: ignore[union-attr]
                QueueEntry.queue_date < bounds["end_utc"].astimezone(tz).date() + timedelta(days=1),  # type: ignore[union-attr]
                QueueEntry.status == "waiting",
            )
        )
        or 0
    )
    checked_in = sum(1 for a in appts if a.status == "checked_in")
    serving = int(
        db.scalar(
            select(func.count(QueueEntry.queue_entry_id)).where(
                QueueEntry.hospital_id == hospital_id,
                QueueEntry.queue_date >= bounds["start_utc"].astimezone(tz).date(),  # type: ignore[union-attr]
                QueueEntry.queue_date < bounds["end_utc"].astimezone(tz).date() + timedelta(days=1),  # type: ignore[union-attr]
                QueueEntry.status.in_(["called", "serving"]),
            )
        )
        or 0
    )
    confirmed_only = sum(1 for a in appts if a.status == "confirmed")

    created_in_period = int(
        db.scalar(
            select(func.count(Appointment.appointment_id)).where(
                Appointment.hospital_id == hospital_id,
                Appointment.created_at >= s_utc,
                Appointment.created_at < e_utc,
            )
        )
        or 0
    )

    unique_patient_ids = {a.patient_id for a in appts if a.status != "cancelled"}
    new_patients = int(
        db.scalar(
            select(func.count(Patient.patient_id)).where(
                Patient.hospital_id == hospital_id,
                Patient.created_at >= s_utc,
                Patient.created_at < e_utc,
            )
        )
        or 0
    )
    returning_patients = 0
    if unique_patient_ids:
        returning_patients = int(
            db.scalar(
                select(func.count(Patient.patient_id)).where(
                    Patient.hospital_id == hospital_id,
                    Patient.patient_id.in_(list(unique_patient_ids)),
                    Patient.created_at < s_utc,
                )
            )
            or 0
        )

    total_registered_patients = int(
        db.scalar(select(func.count(Patient.patient_id)).where(Patient.hospital_id == hospital_id)) or 0
    )

    slots = db.scalars(
        select(AppointmentSlot).where(
            AppointmentSlot.hospital_id == hospital_id,
            AppointmentSlot.starts_at >= s_utc,
            AppointmentSlot.starts_at < e_utc,
        )
    ).all()
    total_slots = len(slots)
    booked_slots = sum(1 for sl in slots if sl.status == "booked")

    # Wait times from QueueEntry (checked_in_at -> called_at or serving_at)
    q_entries = db.scalars(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.checked_in_at.is_not(None),
            QueueEntry.checked_in_at >= s_utc,
            QueueEntry.checked_in_at < e_utc,
        )
    ).all()
    wait_minutes: list[float] = []
    for qe in q_entries:
        ci = _as_utc(qe.checked_in_at)
        end_wait = _as_utc(qe.called_at) or _as_utc(qe.serving_started_at)
        if ci and end_wait and end_wait >= ci:
            wait_minutes.append(round((end_wait - ci).total_seconds() / 60.0, 2))
    wait_minutes.sort()
    avg_wait = round(sum(wait_minutes) / len(wait_minutes), 2) if wait_minutes else None
    median_wait = round(statistics.median(wait_minutes), 2) if wait_minutes else None
    p90_wait = round(wait_minutes[min(len(wait_minutes) - 1, int(0.9 * len(wait_minutes)))], 2) if wait_minutes else None

    # Consultation duration from completed encounters
    enc_rows = db.scalars(
        select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.started_at >= s_utc,
            Encounter.started_at < e_utc,
            Encounter.completed_at.is_not(None),
        )
    ).all()
    consult_mins: list[float] = []
    for enc in enc_rows:
        st = _as_utc(enc.started_at)
        ct = _as_utc(enc.completed_at)
        if st and ct and ct >= st:
            consult_mins.append(round((ct - st).total_seconds() / 60.0, 2))
    avg_consult = round(sum(consult_mins) / len(consult_mins), 2) if consult_mins else None

    # Department workload (no 1-to-many inflation)
    dept_map = {
        d.department_id: d.name
        for d in db.scalars(select(Department).where(Department.hospital_id == hospital_id)).all()
    }
    doc_to_dept = {
        doc.doctor_id: doc.department_id
        for doc in db.scalars(select(Doctor).where(Doctor.hospital_id == hospital_id)).all()
    }
    dept_counts: dict[str, dict[str, int]] = {}
    for a in appts:
        did = doc_to_dept.get(a.doctor_id)
        dname = dept_map.get(did, "Unassigned") if did else "Unassigned"
        bucket = dept_counts.setdefault(dname, {"scheduled": 0, "completed": 0, "cancelled": 0})
        bucket["scheduled"] += 1
        if a.status == "completed":
            bucket["completed"] += 1
        elif a.status == "cancelled":
            bucket["cancelled"] += 1

    # Hourly arrival distribution in hospital-local timezone
    hourly: dict[int, int] = {h: 0 for h in range(24)}
    for a in appts:
        st = _as_utc(a.starts_at)
        if st:
            hourly[st.astimezone(tz).hour] += 1

    # Workforce snapshot
    active_doctors = int(
        db.scalar(select(func.count(Doctor.doctor_id)).where(Doctor.hospital_id == hospital_id, Doctor.is_active.is_(True))) or 0
    )
    today_local = bounds["today_local"]
    scheduled_shifts = int(
        db.scalar(select(func.count(StaffShift.shift_id)).where(StaffShift.hospital_id == hospital_id, StaffShift.shift_date == today_local, StaffShift.status == "scheduled")) or 0
    )
    pending_leave = int(
        db.scalar(select(func.count(StaffLeaveRequest.leave_id)).where(StaffLeaveRequest.hospital_id == hospital_id, StaffLeaveRequest.status == "requested")) or 0
    )
    approved_leave = int(
        db.scalar(
            select(func.count(StaffLeaveRequest.leave_id)).where(
                StaffLeaveRequest.hospital_id == hospital_id,
                StaffLeaveRequest.status == "approved",
                StaffLeaveRequest.start_date <= today_local,
                StaffLeaveRequest.end_date >= today_local,
            )
        )
        or 0
    )

    # Department wait times (grouped by department, preserving 0.0 vs None)
    dept_wait_samples: dict[str, list[float]] = {}
    for qe in q_entries:
        did = doc_to_dept.get(qe.doctor_id)
        dname = dept_map.get(did, "Unassigned") if did else "Unassigned"
        ci = _as_utc(qe.checked_in_at)
        end_wait = _as_utc(qe.called_at) or _as_utc(qe.serving_started_at)
        if ci and end_wait and end_wait >= ci:
            dept_wait_samples.setdefault(dname, []).append(round((end_wait - ci).total_seconds() / 60.0, 2))

    today_waiting_q = db.scalars(
        select(QueueEntry).where(
            QueueEntry.hospital_id == hospital_id,
            QueueEntry.queue_date == bounds["today_local"],
            QueueEntry.status == "waiting",
        )
    ).all()
    dept_current_waiting: dict[str, list[float]] = {}
    now_utc_cur = datetime.now(timezone.utc)
    for qe in today_waiting_q:
        did = doc_to_dept.get(qe.doctor_id)
        dname = dept_map.get(did, "Unassigned") if did else "Unassigned"
        ci = _as_utc(qe.checked_in_at)
        w_min = round(max(0.0, (now_utc_cur - ci).total_seconds() / 60.0), 2) if ci else 0.0
        dept_current_waiting.setdefault(dname, []).append(w_min)

    all_dept_names = sorted(set(dept_counts.keys()) | set(dept_wait_samples.keys()) | set(dept_current_waiting.keys()))
    dept_wait_times: list[dict[str, object]] = []
    for dname in all_dept_names:
        samples = sorted(dept_wait_samples.get(dname, []))
        cur_waits = dept_current_waiting.get(dname, [])
        dept_wait_times.append(
            {
                "department_name": dname,
                "visits": dept_counts.get(dname, {}).get("scheduled", 0),
                "sample_size": len(samples),
                "avg_wait_minutes": round(sum(samples) / len(samples), 2) if samples else None,
                "median_wait_minutes": round(statistics.median(samples), 2) if samples else None,
                "current_waiting": len(cur_waits),
                "longest_current_wait_minutes": round(max(cur_waits), 2) if cur_waits else None,
            }
        )
    dept_wait_times.sort(key=lambda x: (x["avg_wait_minutes"] is not None, x["avg_wait_minutes"] or -1.0), reverse=True)

    return {
        "range": {
            "key": bounds["range_key"],
            "timezone": bounds["timezone"],
            "start_date": bounds["local_start_date"],
            "end_date": bounds["local_end_date"],
        },
        "freshness_timestamp": datetime.now(timezone.utc).isoformat(),
        "patients": {
            "total_registered": total_registered_patients,
            "unique_patients": len(unique_patient_ids),
            "new_patients": new_patients,
            "returning_patients": returning_patients,
        },
        "appointments": {
            "total_scheduled": total_scheduled,
            "booked_in_period": created_in_period,
            "completed": completed,
            "cancelled": cancelled,
            "no_show": no_show,
            "waiting": waiting,
            "checked_in": checked_in,
            "in_progress": serving,
            "confirmed_upcoming": confirmed_only,
            "completion_rate_pct": _pct(completed, total_scheduled),
            "cancellation_rate_pct": _pct(cancelled, total_scheduled),
            "no_show_rate_pct": _pct(no_show, total_scheduled),
            "utilization_pct": _pct(booked_slots, total_slots),
            "previous_period_scheduled": len(prev_appts),
            "scheduled_growth_pct": _growth(total_scheduled, len(prev_appts)),
        },
        "queue_and_wait": {
            "avg_wait_minutes": avg_wait,
            "median_wait_minutes": median_wait,
            "p90_wait_minutes": p90_wait,
            "avg_consultation_minutes": avg_consult,
            "sample_size": len(wait_minutes),
        },
        "workforce": {
            "active_doctors": active_doctors,
            "scheduled_shifts_today": scheduled_shifts,
            "pending_leave_requests": pending_leave,
            "approved_leave_today": approved_leave,
        },
        "department_workload": [
            {"department_name": k, **v} for k, v in sorted(dept_counts.items())
        ],
        "department_wait_times": dept_wait_times,
        "hourly_arrivals": [{"hour": h, "count": cnt} for h, cnt in hourly.items() if cnt > 0 or 8 <= h <= 20],
    }


def get_scheduling_doctor_availability(
    db: Session,
    *,
    hospital_id: UUID,
    target_date: date | None = None,
    department_query: str | None = None,
    after_hour: int | None = None,
    now_utc: datetime | None = None,
) -> dict[str, object]:
    hosp = db.get(Hospital, hospital_id)
    if hosp is None:
        raise HTTPException(status_code=404, detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital not found."})
    tz = ZoneInfo(hosp.timezone or "Asia/Kolkata")
    now = now_utc or datetime.now(timezone.utc)
    local_today = now.astimezone(tz).date()
    check_date = target_date or local_today

    holiday = db.scalar(
        select(HospitalHoliday).where(
            HospitalHoliday.hospital_id == hospital_id,
            HospitalHoliday.holiday_date == check_date,
            HospitalHoliday.is_closed.is_(True),
        )
    )
    if holiday is not None:
        return {
            "date": check_date.isoformat(),
            "timezone": hosp.timezone or "Asia/Kolkata",
            "is_holiday": True,
            "holiday_name": holiday.name,
            "available_doctors": [],
        }

    day_start_utc = datetime.combine(check_date, time.min, tzinfo=tz).astimezone(timezone.utc)
    day_end_utc = datetime.combine(check_date + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
    effective_start = max(day_start_utc, now)

    dept_rows = {d.department_id: d.name for d in db.scalars(select(Department).where(Department.hospital_id == hospital_id, Department.is_active.is_(True))).all()}
    docs = db.scalars(select(Doctor).where(Doctor.hospital_id == hospital_id, Doctor.is_active.is_(True)).order_by(Doctor.display_name.asc())).all()
    if department_query:
        q_low = department_query.strip().lower()
        docs = [
            d
            for d in docs
            if q_low in d.specialty.lower() or q_low in (dept_rows.get(d.department_id, "").lower()) or q_low[:5] in d.specialty.lower() or q_low[:5] in (dept_rows.get(d.department_id, "").lower())
        ]

    leave_doc_ids = set(
        db.scalars(
            select(StaffLeaveRequest.doctor_id).where(
                StaffLeaveRequest.hospital_id == hospital_id,
                StaffLeaveRequest.doctor_id.is_not(None),
                StaffLeaveRequest.status == "approved",
                StaffLeaveRequest.start_date <= check_date,
                StaffLeaveRequest.end_date >= check_date,
            )
        ).all()
    )

    available_doctors: list[dict[str, object]] = []
    for doc in docs:
        if doc.doctor_id in leave_doc_ids:
            continue
        slots = db.scalars(
            select(AppointmentSlot)
            .where(
                AppointmentSlot.hospital_id == hospital_id,
                AppointmentSlot.doctor_id == doc.doctor_id,
                AppointmentSlot.status == "available",
                AppointmentSlot.starts_at >= effective_start,
                AppointmentSlot.starts_at < day_end_utc,
            )
            .order_by(AppointmentSlot.starts_at.asc())
        ).all()
        if after_hour is not None:
            slots = [sl for sl in slots if _as_utc(sl.starts_at).astimezone(tz).hour >= after_hour]  # type: ignore[union-attr]
        if not slots:
            continue
        available_doctors.append(
            {
                "doctor_id": str(doc.doctor_id),
                "display_name": doc.display_name,
                "department_name": dept_rows.get(doc.department_id, ""),
                "specialty": doc.specialty,
                "available_slots_count": len(slots),
                "next_slots": [_as_utc(sl.starts_at).astimezone(tz).strftime("%H:%M") for sl in slots[:5]],  # type: ignore[union-attr]
            }
        )

    return {
        "date": check_date.isoformat(),
        "timezone": hosp.timezone or "Asia/Kolkata",
        "is_holiday": False,
        "available_doctors": available_doctors,
    }


def get_financial_analytics(
    db: Session,
    *,
    hospital_id: UUID,
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
    now_utc: datetime | None = None,
) -> dict[str, object]:
    bounds = resolve_date_range(db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date, now_utc=now_utc)
    s_utc: datetime = bounds["start_utc"]  # type: ignore[assignment]
    e_utc: datetime = bounds["end_utc"]  # type: ignore[assignment]
    ps_utc: datetime = bounds["prev_start_utc"]  # type: ignore[assignment]
    pe_utc: datetime = bounds["prev_end_utc"]  # type: ignore[assignment]

    invoices = db.scalars(
        select(Invoice).where(
            Invoice.hospital_id == hospital_id,
            Invoice.status != "voided",
            Invoice.issued_at.is_not(None),
            Invoice.issued_at >= s_utc,
            Invoice.issued_at < e_utc,
        )
    ).all()

    gross_invoiced = sum((Decimal(i.subtotal_amount) for i in invoices), Decimal("0.00"))
    draft_discounts = sum((Decimal(i.discount_amount) for i in invoices), Decimal("0.00"))
    credit_notes_applied = sum((Decimal(i.credited_amount) for i in invoices), Decimal("0.00"))
    total_discounts = draft_discounts + credit_notes_applied
    net_invoiced = gross_invoiced - total_discounts

    # Category breakdown from BillableCharge linked to period invoices or created in period
    charges = db.scalars(
        select(BillableCharge).where(
            BillableCharge.hospital_id == hospital_id,
            BillableCharge.status != "cancelled",
            BillableCharge.created_at >= s_utc,
            BillableCharge.created_at < e_utc,
        )
    ).all()
    by_category: dict[str, Decimal] = {}
    for ch in charges:
        by_category[ch.source_type] = by_category.get(ch.source_type, Decimal("0.00")) + Decimal(ch.net_amount)

    # External collections: ONLY confirmed external payments (cash + digital), NEVER advance applications!
    def _collections_in(start: datetime, end: datetime) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        pays = db.scalars(
            select(Payment).where(
                Payment.hospital_id == hospital_id,
                Payment.status.in_(["confirmed", "partially_refunded", "refunded"]),
                Payment.confirmed_at.is_not(None),
                Payment.confirmed_at >= start,
                Payment.confirmed_at < end,
            )
        ).all()
        cash = Decimal("0.00")
        digital = Decimal("0.00")
        for p in pays:
            amt = Decimal(p.amount)
            if p.payment_method == "cash":
                cash += amt
            elif p.payment_method in {"upi", "card", "netbanking", "digital"}:
                digital += amt
        adv_rec = Decimal(
            db.scalar(
                select(func.coalesce(func.sum(PatientAdvance.amount), 0)).where(
                    PatientAdvance.hospital_id == hospital_id,
                    PatientAdvance.created_at >= start,
                    PatientAdvance.created_at < end,
                )
            )
            or 0
        )
        return cash + digital, cash, digital, adv_rec

    ext_total, cash_collected, digital_collected, advances_received = _collections_in(s_utc, e_utc)
    prev_ext_total, _, _, _ = _collections_in(ps_utc, pe_utc)

    # Advance applications (allocated from existing advance, not new external cash!)
    advance_applied = Decimal(
        db.scalar(
            select(func.coalesce(func.sum(PatientAdvance.amount - PatientAdvance.remaining_amount), 0)).where(
                PatientAdvance.hospital_id == hospital_id,
                PatientAdvance.created_at >= s_utc,
                PatientAdvance.created_at < e_utc,
            )
        )
        or 0
    )

    confirmed_refunds = Decimal(
        db.scalar(
            select(func.coalesce(func.sum(Refund.amount), 0)).where(
                Refund.hospital_id == hospital_id,
                Refund.status == "confirmed",
                Refund.processed_at.is_not(None),
                Refund.processed_at >= s_utc,
                Refund.processed_at < e_utc,
            )
        )
        or 0
    )

    # Outstanding receivables across all non-voided issued invoices
    all_open_invoices = db.scalars(
        select(Invoice).where(
            Invoice.hospital_id == hospital_id,
            Invoice.status != "voided",
            Invoice.outstanding_amount > 0,
        )
    ).all()
    total_outstanding = sum((Decimal(i.outstanding_amount) for i in all_open_invoices), Decimal("0.00"))
    now = datetime.now(timezone.utc)
    aging = {"0_7_days": Decimal("0.00"), "8_30_days": Decimal("0.00"), "over_30_days": Decimal("0.00")}
    for inv in all_open_invoices:
        ref_dt = _as_utc(inv.issued_at) or _as_utc(inv.created_at) or now
        days = (now - ref_dt).days
        if days <= 7:
            aging["0_7_days"] += Decimal(inv.outstanding_amount)
        elif days <= 30:
            aging["8_30_days"] += Decimal(inv.outstanding_amount)
        else:
            aging["over_30_days"] += Decimal(inv.outstanding_amount)

    open_shifts = int(
        db.scalar(select(func.count(CashierShift.shift_id)).where(CashierShift.hospital_id == hospital_id, CashierShift.status == "open")) or 0
    )
    pending_payments = int(
        db.scalar(select(func.count(Payment.payment_id)).where(Payment.hospital_id == hospital_id, Payment.status == "pending")) or 0
    )
    pending_refunds = int(
        db.scalar(select(func.count(Refund.refund_id)).where(Refund.hospital_id == hospital_id, Refund.status.in_(["requested", "approved"]))) or 0
    )
    latest_recon = db.scalar(
        select(FinancialReconciliation).where(FinancialReconciliation.hospital_id == hospital_id).order_by(FinancialReconciliation.created_at.desc()).limit(1)
    )

    return {
        "range": {
            "key": bounds["range_key"],
            "timezone": bounds["timezone"],
            "start_date": bounds["local_start_date"],
            "end_date": bounds["local_end_date"],
        },
        "freshness_timestamp": datetime.now(timezone.utc).isoformat(),
        "gross_invoiced": str(gross_invoiced.quantize(Decimal("0.01"))),
        "approved_discounts_and_credits": str(total_discounts.quantize(Decimal("0.01"))),
        "net_invoiced": str(net_invoiced.quantize(Decimal("0.01"))),
        "external_collections": str(ext_total.quantize(Decimal("0.01"))),
        "cash_collections": str(cash_collected.quantize(Decimal("0.01"))),
        "digital_collections": str(digital_collected.quantize(Decimal("0.01"))),
        "advances_received": str(advances_received.quantize(Decimal("0.01"))),
        "advance_applied": str(advance_applied.quantize(Decimal("0.01"))),
        "confirmed_refunds": str(confirmed_refunds.quantize(Decimal("0.01"))),
        "net_retained_collections": str((ext_total - confirmed_refunds).quantize(Decimal("0.01"))),
        "outstanding_receivables": str(total_outstanding.quantize(Decimal("0.01"))),
        "previous_period_collections": str(prev_ext_total.quantize(Decimal("0.01"))),
        "collections_growth_pct": _growth(float(ext_total), float(prev_ext_total)),
        "charges_by_category": {k: str(v.quantize(Decimal("0.01"))) for k, v in sorted(by_category.items())},
        "receivable_aging": {k: str(v.quantize(Decimal("0.01"))) for k, v in aging.items()},
        "operational": {
            "open_cashier_shifts": open_shifts,
            "pending_payments": pending_payments,
            "pending_refunds": pending_refunds,
            "latest_reconciliation_status": latest_recon.status if latest_recon else "not_run",
        },
    }


def get_pharmacy_inventory_analytics(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    orders = db.scalars(select(PharmacyOrder).where(PharmacyOrder.hospital_id == hospital_id)).all()
    pending_orders = sum(1 for o in orders if o.fulfillment_status in {"pending", "verified", "preparing"})
    ready_orders = sum(1 for o in orders if o.fulfillment_status == "ready_for_collection")
    partial_dispensed = sum(1 for o in orders if o.fulfillment_status == "partially_dispensed")
    completed_dispensed = sum(1 for o in orders if o.fulfillment_status == "dispensed")
    open_clarifications = int(
        db.scalar(select(func.count(PharmacyClarification.clarification_id)).where(PharmacyClarification.hospital_id == hospital_id, PharmacyClarification.status == "open")) or 0
    )

    products = db.scalars(select(InventoryProduct).where(InventoryProduct.hospital_id == hospital_id, InventoryProduct.is_active.is_(True))).all()
    low_stock = 0
    out_of_stock = 0
    for prod in products:
        qty = Decimal(
            db.scalar(select(func.coalesce(func.sum(InventoryBalance.quantity_on_hand), 0)).where(InventoryBalance.product_id == prod.product_id)) or 0
        )
        if qty <= 0:
            out_of_stock += 1
        elif prod.reorder_threshold and qty <= prod.reorder_threshold:
            low_stock += 1

    cutoff_30d = date.today() + timedelta(days=30)
    expiring_batches = int(
        db.scalar(
            select(func.count(InventoryBatch.batch_id)).where(
                InventoryBatch.hospital_id == hospital_id,
                InventoryBatch.expiry_date <= cutoff_30d,
                InventoryBatch.status == "active",
            )
        )
        or 0
    )
    recalled_batches = int(
        db.scalar(select(func.count(InventoryRecall.recall_id)).where(InventoryRecall.hospital_id == hospital_id, InventoryRecall.status == "active")) or 0
    )
    active_reservations = int(
        db.scalar(select(func.count(InventoryReservation.reservation_id)).where(InventoryReservation.hospital_id == hospital_id, InventoryReservation.status == "active")) or 0
    )
    pending_pos = int(
        db.scalar(select(func.count(PurchaseOrder.po_id)).where(PurchaseOrder.hospital_id == hospital_id, PurchaseOrder.status.in_(["draft", "submitted"]))) or 0
    )

    return {
        "freshness_timestamp": datetime.now(timezone.utc).isoformat(),
        "pharmacy": {
            "pending_orders": pending_orders,
            "ready_for_collection": ready_orders,
            "partially_dispensed": partial_dispensed,
            "completed_dispensed": completed_dispensed,
            "open_clarifications": open_clarifications,
        },
        "inventory": {
            "active_products": len(products),
            "low_stock_products": low_stock,
            "out_of_stock_products": out_of_stock,
            "expiring_batches_30d": expiring_batches,
            "recalled_batches": recalled_batches,
            "active_reservations": active_reservations,
            "pending_purchase_orders": pending_pos,
        },
    }


def get_laboratory_analytics(db: Session, *, hospital_id: UUID) -> dict[str, object]:
    orders = db.scalars(select(LaboratoryOrder).where(LaboratoryOrder.hospital_id == hospital_id)).all()
    items_total = int(db.scalar(select(func.count(LaboratoryOrderItem.order_item_id)).where(LaboratoryOrderItem.hospital_id == hospital_id, LaboratoryOrderItem.status != "cancelled")) or 0)
    awaiting_reg = sum(1 for o in orders if o.status in {"ordered", "awaiting_registration", "scheduled"})
    in_progress = sum(1 for o in orders if o.status in {"registered", "in_progress", "partially_completed"})
    pending_review = int(db.scalar(select(func.count(LaboratoryResult.result_id)).where(LaboratoryResult.hospital_id == hospital_id, LaboratoryResult.status == "submitted")) or 0)
    released_reports = int(db.scalar(select(func.count(LaboratoryReport.report_id)).where(LaboratoryReport.hospital_id == hospital_id, LaboratoryReport.status.in_(["released", "amended"]))) or 0)
    amendments_pending = int(db.scalar(select(func.count(LaboratoryReportVersion.report_version_id)).where(LaboratoryReportVersion.hospital_id == hospital_id, LaboratoryReportVersion.status.in_(["draft", "correction_requested"]))) or 0)
    recollections = int(db.scalar(select(func.count(SpecimenRecord.specimen_id)).where(SpecimenRecord.hospital_id == hospital_id, SpecimenRecord.status == "recollection_requested")) or 0)
    unack_alerts = int(db.scalar(select(func.count(LaboratoryAlert.alert_id)).where(LaboratoryAlert.hospital_id == hospital_id, LaboratoryAlert.status.in_(["created", "escalated"]))) or 0)
    scheduled_diag_appts = int(db.scalar(select(func.count(DiagnosticAppointment.diagnostic_appointment_id)).where(DiagnosticAppointment.hospital_id == hospital_id, DiagnosticAppointment.attendance_status == "scheduled")) or 0)
    active_resources = int(db.scalar(select(func.count(DiagnosticResource.resource_id)).where(DiagnosticResource.hospital_id == hospital_id, DiagnosticResource.is_active.is_(True))) or 0)

    # Turnaround time from order creation -> report release
    tat_pairs = db.execute(
        select(LaboratoryOrder.created_at, LaboratoryReport.released_at)
        .join(LaboratoryReport, LaboratoryReport.order_id == LaboratoryOrder.order_id)
        .where(LaboratoryOrder.hospital_id == hospital_id, LaboratoryReport.released_at.is_not(None))
    ).all()
    tat_mins: list[float] = []
    for c_at, r_at in tat_pairs:
        c_u, r_u = _as_utc(c_at), _as_utc(r_at)
        if c_u and r_u and r_u >= c_u:
            tat_mins.append(round((r_u - c_u).total_seconds() / 60.0, 2))
    avg_tat = round(sum(tat_mins) / len(tat_mins), 2) if tat_mins else None

    return {
        "freshness_timestamp": datetime.now(timezone.utc).isoformat(),
        "orders_total": len(orders),
        "investigations_total": items_total,
        "awaiting_registration": awaiting_reg,
        "in_progress": in_progress,
        "pending_review": pending_review,
        "released_reports": released_reports,
        "amendments_pending": amendments_pending,
        "recollection_requests": recollections,
        "unacknowledged_alerts": unack_alerts,
        "scheduled_diagnostic_appointments": scheduled_diag_appts,
        "active_diagnostic_resources": active_resources,
        "avg_turnaround_minutes": avg_tat,
    }


def get_live_operations_overview(
    db: Session,
    *,
    hospital_id: UUID,
    permissions: frozenset[str],
    date_range: str = "today",
    start_date: date | None = None,
    end_date: date | None = None,
    department_id: UUID | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "freshness_timestamp": datetime.now(timezone.utc).isoformat(),
        "metric_definitions": METRIC_DEFINITIONS,
    }
    if "analytics:operations:read" in permissions:
        payload["operations"] = get_operations_analytics(
            db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date, department_id=department_id
        )
    if "analytics:financial:read" in permissions:
        payload["finance"] = get_financial_analytics(
            db, hospital_id=hospital_id, date_range=date_range, start_date=start_date, end_date=end_date
        )
    if "analytics:pharmacy:read" in permissions:
        payload["pharmacy_inventory"] = get_pharmacy_inventory_analytics(db, hospital_id=hospital_id)
    if "analytics:laboratory:read" in permissions:
        payload["laboratory"] = get_laboratory_analytics(db, hospital_id=hospital_id)
    payload["open_admin_alerts"] = int(
        db.scalar(
            select(func.count(AdministrativeAlert.alert_id)).where(
                AdministrativeAlert.hospital_id == hospital_id,
                AdministrativeAlert.status.in_(["open", "acknowledged", "escalated"]),
            )
        )
        or 0
    )
    return payload
