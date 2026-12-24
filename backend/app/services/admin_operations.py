"""Phase 9 hospital administration, settings, department/doctor, staff, schedule, leave, alert, and audit services."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password, validate_password_strength
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.config import Settings
from app.models import (
    AdministrativeAlert,
    Appointment,
    AppointmentSlot,
    AuditEvent,
    Department,
    DepartmentSchedule,
    Doctor,
    DoctorAdminProfile,
    DoctorStaffAssignment,
    FinancialReconciliation,
    Hospital,
    HospitalHoliday,
    HospitalMembership,
    HospitalSettings,
    HospitalSettingsHistory,
    InventoryBalance,
    InventoryProduct,
    LaboratoryReportVersion,
    NotificationOutbox,
    PurchaseOrder,
    QueueEntry,
    StaffLeaveRequest,
    StaffProfile,
    StaffSession,
    StaffShift,
    StaffUser,
)
from app.services.audit import record_audit_event

_ADMIN_ROLES = {StaffRole.HOSPITAL_ADMIN.value, StaffRole.HOSPITAL_OWNER.value}
_SENSITIVE_DETAIL_KEYS = ("password", "secret", "token", "credential", "otp", "api_key", "hash")


def _lock_hospital(db: Session, hospital_id: UUID) -> Hospital:
    hosp = db.scalar(select(Hospital).where(Hospital.hospital_id == hospital_id).with_for_update())
    if hosp is None:
        raise HTTPException(status_code=404, detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital not found."})
    return hosp


def _settings_snapshot(s: HospitalSettings) -> dict[str, object]:
    return {
        "display_name": s.display_name,
        "logo_url": s.logo_url,
        "contact_email": s.contact_email,
        "contact_phone": s.contact_phone,
        "address": s.address,
        "location_text": s.location_text,
        "timezone": s.timezone,
        "preferred_language": s.preferred_language,
        "supported_languages": list(s.supported_languages or []),
        "operating_hours_json": dict(s.operating_hours_json or {}),
        "default_appointment_duration_minutes": s.default_appointment_duration_minutes,
        "max_appointments_per_day": s.max_appointments_per_day,
        "checkin_window_minutes": s.checkin_window_minutes,
        "queue_config_json": dict(s.queue_config_json or {}),
        "notification_preferences_json": dict(s.notification_preferences_json or {}),
        "payment_methods_json": list(s.payment_methods_json or []),
        "laboratory_config_json": dict(s.laboratory_config_json or {}),
        "document_header": s.document_header,
        "document_footer": s.document_footer,
        "voice_config_json": dict(s.voice_config_json or {}),
    }


def get_or_init_hospital_settings(db: Session, *, hospital_id: UUID, settings: Settings | None = None) -> dict[str, object]:
    hosp = db.get(Hospital, hospital_id)
    if hosp is None:
        raise HTTPException(status_code=404, detail={"code": "HOSPITAL_NOT_FOUND", "message": "Hospital not found."})
    hs = db.scalar(select(HospitalSettings).where(HospitalSettings.hospital_id == hospital_id))
    if hs is None:
        hs = HospitalSettings(
            hospital_id=hospital_id,
            display_name=hosp.name,
            contact_phone=hosp.phone,
            address=hosp.address,
            timezone=hosp.timezone or "Asia/Kolkata",
            operating_hours_json={"summary": hosp.opening_hours},
            checkin_window_minutes=settings.queue_checkin_window_minutes if settings else 120,
        )
        db.add(hs)
        db.flush()
        db.add(
            HospitalSettingsHistory(
                hospital_id=hospital_id,
                settings_id=hs.settings_id,
                version_number=1,
                snapshot_json=_settings_snapshot(hs),
                change_summary="Initial settings snapshot",
            )
        )
        db.commit()
        db.refresh(hs)

    history = db.scalars(
        select(HospitalSettingsHistory)
        .where(HospitalSettingsHistory.hospital_id == hospital_id)
        .order_by(HospitalSettingsHistory.version_number.desc())
        .limit(10)
    ).all()
    connectivity = {
        "payment_provider": getattr(settings, "payment_provider", "disabled") if settings else "disabled",
        "payment_mode": getattr(settings, "payment_mode", "test") if settings else "test",
        "gemini_configured": bool(settings and (getattr(settings, "gemini_api_key", None) or getattr(settings, "google_api_key", None))),
        "groq_configured": bool(settings and getattr(settings, "groq_api_key", None)),
        "email_configured": bool(settings and getattr(settings, "resend_api_key", None)),
    }
    return {
        "settings_id": str(hs.settings_id),
        "hospital_id": str(hs.hospital_id),
        "record_version": hs.record_version,
        **_settings_snapshot(hs),
        "connectivity": connectivity,
        "history": [
            {
                "version_number": h.version_number,
                "change_summary": h.change_summary,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in history
        ],
    }


def preview_hospital_settings_update(db: Session, *, hospital_id: UUID, updates: dict[str, object]) -> dict[str, object]:
    hs = db.scalar(select(HospitalSettings).where(HospitalSettings.hospital_id == hospital_id))
    current = _settings_snapshot(hs) if hs else {}
    changes = {k: {"from": current.get(k), "to": v} for k, v in updates.items() if v is not None and current.get(k) != v}
    now = datetime.now(timezone.utc)
    future_appts = int(
        db.scalar(
            select(func.count(Appointment.appointment_id)).where(
                Appointment.hospital_id == hospital_id,
                Appointment.starts_at >= now,
                Appointment.status.in_(["confirmed", "checked_in", "waiting"]),
            )
        )
        or 0
    )
    warnings: list[str] = []
    if ("timezone" in changes or "operating_hours_json" in changes) and future_appts > 0:
        warnings.append(f"{future_appts} upcoming booked appointment(s) exist; existing bookings will not be cancelled automatically.")
    return {"changes": changes, "future_appointments_count": future_appts, "warnings": warnings}


def update_hospital_settings(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    updates: dict[str, object],
    change_summary: str | None = None,
    settings: Settings | None = None,
) -> dict[str, object]:
    hosp = _lock_hospital(db, hospital_id)
    get_or_init_hospital_settings(db, hospital_id=hospital_id, settings=settings)
    hs = db.scalar(select(HospitalSettings).where(HospitalSettings.hospital_id == hospital_id).with_for_update())
    assert hs is not None

    if "timezone" in updates and updates["timezone"] is not None:
        tz_name = str(updates["timezone"]).strip()
        try:
            ZoneInfo(tz_name)
        except ZoneInfoNotFoundError as exc:
            raise HTTPException(status_code=422, detail={"code": "INVALID_TIMEZONE", "message": f"Unknown timezone '{tz_name}'."}) from exc
        hs.timezone = tz_name
        hosp.timezone = tz_name

    if "display_name" in updates and updates["display_name"] is not None:
        hs.display_name = str(updates["display_name"]).strip()[:200]
        hosp.name = hs.display_name
    if "contact_phone" in updates and updates["contact_phone"] is not None:
        hs.contact_phone = str(updates["contact_phone"]).strip()[:32]
        hosp.phone = hs.contact_phone
    if "address" in updates and updates["address"] is not None:
        hs.address = str(updates["address"]).strip()[:400]
        hosp.address = hs.address

    for field in (
        "logo_url",
        "contact_email",
        "location_text",
        "preferred_language",
        "supported_languages",
        "operating_hours_json",
        "default_appointment_duration_minutes",
        "max_appointments_per_day",
        "checkin_window_minutes",
        "queue_config_json",
        "notification_preferences_json",
        "payment_methods_json",
        "laboratory_config_json",
        "document_header",
        "document_footer",
        "voice_config_json",
    ):
        if field in updates and updates[field] is not None:
            setattr(hs, field, updates[field])

    if isinstance(hs.operating_hours_json, dict) and hs.operating_hours_json.get("summary"):
        hosp.opening_hours = str(hs.operating_hours_json["summary"])[:255]

    hs.record_version += 1
    hs.updated_by_user_id = actor_user_id
    db.add(
        HospitalSettingsHistory(
            hospital_id=hospital_id,
            settings_id=hs.settings_id,
            version_number=hs.record_version,
            snapshot_json=_settings_snapshot(hs),
            change_summary=(change_summary or "Updated hospital configuration")[:300],
            changed_by_user_id=actor_user_id,
        )
    )
    record_audit_event(
        db,
        "admin.hospital_settings.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="hospital_settings",
        target_id=hs.settings_id,
        details={"version": str(hs.record_version)},
        commit=False,
    )
    db.commit()
    return get_or_init_hospital_settings(db, hospital_id=hospital_id, settings=settings)


def rollback_hospital_settings(
    db: Session,
    *,
    hospital_id: UUID,
    version_number: int,
    actor_user_id: UUID,
    settings: Settings | None = None,
) -> dict[str, object]:
    hist = db.scalar(
        select(HospitalSettingsHistory).where(
            HospitalSettingsHistory.hospital_id == hospital_id,
            HospitalSettingsHistory.version_number == version_number,
        )
    )
    if hist is None:
        raise HTTPException(status_code=404, detail={"code": "SETTINGS_VERSION_NOT_FOUND", "message": "Settings version not found."})
    return update_hospital_settings(
        db,
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        updates=dict(hist.snapshot_json),
        change_summary=f"Rollback to version {version_number}",
        settings=settings,
    )


def list_hospital_holidays(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.scalars(select(HospitalHoliday).where(HospitalHoliday.hospital_id == hospital_id).order_by(HospitalHoliday.holiday_date.asc())).all()
    return [
        {"holiday_id": str(h.holiday_id), "holiday_date": h.holiday_date.isoformat(), "name": h.name, "is_closed": h.is_closed, "notes": h.notes}
        for h in rows
    ]


def create_hospital_holiday(
    db: Session, *, hospital_id: UUID, holiday_date: date, name: str, is_closed: bool, notes: str | None, actor_user_id: UUID
) -> dict[str, object]:
    row = HospitalHoliday(
        hospital_id=hospital_id,
        holiday_date=holiday_date,
        name=name.strip()[:160],
        is_closed=is_closed,
        notes=notes.strip()[:300] if notes else None,
        created_by_user_id=actor_user_id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "HOLIDAY_EXISTS", "message": "Holiday already configured for this date."}) from exc
    return {"holiday_id": str(row.holiday_id), "holiday_date": row.holiday_date.isoformat(), "name": row.name, "is_closed": row.is_closed}


def list_departments_admin(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    depts = db.scalars(select(Department).where(Department.hospital_id == hospital_id).order_by(Department.name.asc())).all()
    scheds = {
        s.department_id: s
        for s in db.scalars(select(DepartmentSchedule).where(DepartmentSchedule.hospital_id == hospital_id)).all()
    }
    doc_counts = dict(
        db.execute(
            select(Doctor.department_id, func.count(Doctor.doctor_id))
            .where(Doctor.hospital_id == hospital_id, Doctor.is_active.is_(True))
            .group_by(Doctor.department_id)
        ).all()
    )
    appt_counts = dict(
        db.execute(
            select(Doctor.department_id, func.count(Appointment.appointment_id))
            .join(Appointment, Appointment.doctor_id == Doctor.doctor_id)
            .where(Appointment.hospital_id == hospital_id, Appointment.status.notin_(["cancelled"]))
            .group_by(Doctor.department_id)
        ).all()
    )
    return [
        {
            "department_id": str(d.department_id),
            "name": d.name,
            "description": d.description,
            "is_active": d.is_active,
            "active_doctors": int(doc_counts.get(d.department_id, 0)),
            "appointment_load": int(appt_counts.get(d.department_id, 0)),
            "head_user_id": str(scheds[d.department_id].head_user_id) if d.department_id in scheds and scheds[d.department_id].head_user_id else None,
            "working_hours": scheds[d.department_id].working_hours_json if d.department_id in scheds else {},
            "room_location": scheds[d.department_id].room_location if d.department_id in scheds else None,
            "services_summary": scheds[d.department_id].services_summary if d.department_id in scheds else None,
        }
        for d in depts
    ]


def upsert_department_admin(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    department_id: UUID | None = None,
    name: str | None = None,
    description: str | None = None,
    is_active: bool | None = None,
    head_user_id: UUID | None = None,
    working_hours: dict[str, object] | None = None,
    room_location: str | None = None,
    services_summary: str | None = None,
) -> dict[str, object]:
    if department_id is None:
        if not name or not description:
            raise HTTPException(status_code=422, detail={"code": "DEPARTMENT_FIELDS_REQUIRED", "message": "Name and description are required."})
        dept = Department(hospital_id=hospital_id, name=name.strip()[:120], description=description.strip()[:400], is_active=True if is_active is None else is_active)
        db.add(dept)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail={"code": "DEPARTMENT_EXISTS", "message": "Department name already exists."}) from exc
    else:
        dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id, Department.department_id == department_id).with_for_update())
        if dept is None:
            raise HTTPException(status_code=404, detail={"code": "DEPARTMENT_NOT_FOUND", "message": "Department not found."})
        if name is not None:
            dept.name = name.strip()[:120]
        if description is not None:
            dept.description = description.strip()[:400]
        if is_active is not None:
            dept.is_active = is_active

    sched = db.scalar(select(DepartmentSchedule).where(DepartmentSchedule.hospital_id == hospital_id, DepartmentSchedule.department_id == dept.department_id))
    if sched is None:
        sched = DepartmentSchedule(hospital_id=hospital_id, department_id=dept.department_id)
        db.add(sched)
    if head_user_id is not None:
        sched.head_user_id = head_user_id
    if working_hours is not None:
        sched.working_hours_json = dict(working_hours)
    if room_location is not None:
        sched.room_location = room_location.strip()[:200]
    if services_summary is not None:
        sched.services_summary = services_summary.strip()[:500]

    record_audit_event(
        db,
        "admin.department.saved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="department",
        target_id=dept.department_id,
        details={"name": dept.name, "is_active": str(dept.is_active)},
        commit=False,
    )
    db.commit()
    return next(d for d in list_departments_admin(db, hospital_id=hospital_id) if d["department_id"] == str(dept.department_id))


def list_doctors_admin(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    docs = db.scalars(select(Doctor).where(Doctor.hospital_id == hospital_id).order_by(Doctor.display_name.asc())).all()
    depts = {d.department_id: d.name for d in db.scalars(select(Department).where(Department.hospital_id == hospital_id)).all()}
    profs = {p.doctor_id: p for p in db.scalars(select(DoctorAdminProfile).where(DoctorAdminProfile.hospital_id == hospital_id)).all()}
    links = {
        a.doctor_id: a.user_id
        for a in db.scalars(select(DoctorStaffAssignment).where(DoctorStaffAssignment.hospital_id == hospital_id, DoctorStaffAssignment.is_active.is_(True))).all()
    }
    return [
        {
            "doctor_id": str(doc.doctor_id),
            "department_id": str(doc.department_id),
            "department_name": depts.get(doc.department_id),
            "display_name": doc.display_name,
            "specialty": doc.specialty,
            "profile_summary": doc.profile_summary,
            "room_number": doc.room_number,
            "is_active": doc.is_active,
            "staff_user_id": str(links[doc.doctor_id]) if doc.doctor_id in links else None,
            "designation": profs[doc.doctor_id].designation if doc.doctor_id in profs else None,
            "registration_number": profs[doc.doctor_id].registration_number if doc.doctor_id in profs else None,
            "supported_languages": profs[doc.doctor_id].supported_languages if doc.doctor_id in profs else ["en-IN"],
            "consultation_duration_minutes": profs[doc.doctor_id].consultation_duration_minutes if doc.doctor_id in profs else 20,
            "consultation_fee_ref": str(profs[doc.doctor_id].consultation_fee_ref) if doc.doctor_id in profs else "500.00",
            "followup_fee_ref": str(profs[doc.doctor_id].followup_fee_ref) if doc.doctor_id in profs else "300.00",
            "leave_status": profs[doc.doctor_id].leave_status if doc.doctor_id in profs else "available",
        }
        for doc in docs
    ]


def upsert_doctor_admin(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    doctor_id: UUID | None = None,
    department_id: UUID | None = None,
    display_name: str | None = None,
    specialty: str | None = None,
    profile_summary: str | None = None,
    room_number: str | None = None,
    is_active: bool | None = None,
    designation: str | None = None,
    registration_number: str | None = None,
    supported_languages: list[str] | None = None,
    consultation_duration_minutes: int | None = None,
    consultation_fee_ref: Decimal | None = None,
    followup_fee_ref: Decimal | None = None,
    leave_status: str | None = None,
    staff_user_id: UUID | None = None,
) -> dict[str, object]:
    if doctor_id is None:
        if not department_id or not display_name or not specialty:
            raise HTTPException(status_code=422, detail={"code": "DOCTOR_FIELDS_REQUIRED", "message": "department_id, display_name, and specialty are required."})
        dept = db.scalar(select(Department).where(Department.hospital_id == hospital_id, Department.department_id == department_id))
        if dept is None:
            raise HTTPException(status_code=404, detail={"code": "DEPARTMENT_NOT_FOUND", "message": "Department not found."})
        doc = Doctor(
            hospital_id=hospital_id,
            department_id=department_id,
            display_name=display_name.strip()[:160],
            specialty=specialty.strip()[:120],
            profile_summary=(profile_summary or f"{specialty} specialist").strip()[:500],
            room_number=room_number.strip()[:40] if room_number else None,
            is_active=True if is_active is None else is_active,
        )
        db.add(doc)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail={"code": "DOCTOR_EXISTS", "message": "Doctor already exists in this department."}) from exc
    else:
        doc = db.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id, Doctor.doctor_id == doctor_id).with_for_update())
        if doc is None:
            raise HTTPException(status_code=404, detail={"code": "DOCTOR_NOT_FOUND", "message": "Doctor not found."})
        if department_id is not None:
            doc.department_id = department_id
        if display_name is not None:
            doc.display_name = display_name.strip()[:160]
        if specialty is not None:
            doc.specialty = specialty.strip()[:120]
        if profile_summary is not None:
            doc.profile_summary = profile_summary.strip()[:500]
        if room_number is not None:
            doc.room_number = room_number.strip()[:40]
        if is_active is not None:
            doc.is_active = is_active

    prof = db.scalar(select(DoctorAdminProfile).where(DoctorAdminProfile.hospital_id == hospital_id, DoctorAdminProfile.doctor_id == doc.doctor_id))
    if prof is None:
        prof = DoctorAdminProfile(hospital_id=hospital_id, doctor_id=doc.doctor_id)
        db.add(prof)
    if designation is not None:
        prof.designation = designation.strip()[:120]
    if registration_number is not None:
        prof.registration_number = registration_number.strip()[:80]
    if supported_languages is not None:
        prof.supported_languages = list(supported_languages)
    if consultation_duration_minutes is not None:
        prof.consultation_duration_minutes = max(5, int(consultation_duration_minutes))
    if consultation_fee_ref is not None:
        prof.consultation_fee_ref = consultation_fee_ref
    if followup_fee_ref is not None:
        prof.followup_fee_ref = followup_fee_ref
    if leave_status is not None:
        prof.leave_status = leave_status

    if staff_user_id is not None:
        existing_link = db.scalar(
            select(DoctorStaffAssignment).where(DoctorStaffAssignment.hospital_id == hospital_id, DoctorStaffAssignment.doctor_id == doc.doctor_id)
        )
        if existing_link is None:
            db.add(DoctorStaffAssignment(hospital_id=hospital_id, user_id=staff_user_id, doctor_id=doc.doctor_id, is_active=True))
        else:
            existing_link.user_id = staff_user_id
            existing_link.is_active = True

    record_audit_event(
        db,
        "admin.doctor.saved",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="doctor",
        target_id=doc.doctor_id,
        details={"display_name": doc.display_name},
        commit=False,
    )
    db.commit()
    return next(d for d in list_doctors_admin(db, hospital_id=hospital_id) if d["doctor_id"] == str(doc.doctor_id))


def check_doctor_unavailability_impact(
    db: Session, *, hospital_id: UUID, doctor_id: UUID, start_dt: datetime, end_dt: datetime
) -> dict[str, object]:
    doc = db.scalar(select(Doctor).where(Doctor.hospital_id == hospital_id, Doctor.doctor_id == doctor_id))
    if doc is None:
        raise HTTPException(status_code=404, detail={"code": "DOCTOR_NOT_FOUND", "message": "Doctor not found."})
    affected = db.scalars(
        select(Appointment)
        .where(
            Appointment.hospital_id == hospital_id,
            Appointment.doctor_id == doctor_id,
            Appointment.starts_at >= start_dt,
            Appointment.starts_at <= end_dt,
            Appointment.status.in_(["confirmed", "checked_in", "waiting"]),
        )
        .order_by(Appointment.starts_at.asc())
    ).all()
    alternatives = db.scalars(
        select(Doctor).where(
            Doctor.hospital_id == hospital_id,
            Doctor.department_id == doc.department_id,
            Doctor.doctor_id != doctor_id,
            Doctor.is_active.is_(True),
        )
    ).all()
    return {
        "doctor_id": str(doctor_id),
        "affected_count": len(affected),
        "affected_appointments": [
            {"appointment_id": str(a.appointment_id), "patient_id": str(a.patient_id), "starts_at": a.starts_at.isoformat(), "status": a.status}
            for a in affected
        ],
        "suggested_alternatives": [
            {"doctor_id": str(alt.doctor_id), "display_name": alt.display_name, "specialty": alt.specialty}
            for alt in alternatives
        ],
    }


def list_staff_admin(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.execute(
        select(HospitalMembership, StaffUser)
        .join(StaffUser, StaffUser.user_id == HospitalMembership.user_id)
        .where(HospitalMembership.hospital_id == hospital_id)
        .order_by(StaffUser.display_name.asc())
    ).all()
    profs = {p.user_id: p for p in db.scalars(select(StaffProfile).where(StaffProfile.hospital_id == hospital_id)).all()}
    return [
        {
            "membership_id": str(m.membership_id),
            "user_id": str(u.user_id),
            "display_name": u.display_name,
            "email": u.email,
            "role": m.role,
            "permissions": sorted(ROLE_PERMISSIONS.get(StaffRole(m.role), frozenset())),
            "is_active": m.is_active,
            "account_active": u.is_active,
            "employee_reference": profs[u.user_id].employee_reference if u.user_id in profs else None,
            "department_id": str(profs[u.user_id].department_id) if u.user_id in profs and profs[u.user_id].department_id else None,
            "designation": profs[u.user_id].designation if u.user_id in profs else None,
            "employment_status": profs[u.user_id].employment_status if u.user_id in profs else ("active" if m.is_active else "suspended"),
            "joining_date": profs[u.user_id].joining_date.isoformat() if u.user_id in profs and profs[u.user_id].joining_date else None,
            "phone": profs[u.user_id].phone if u.user_id in profs else None,
        }
        for m, u in rows
    ]


def onboard_or_update_staff_admin(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    email: str,
    display_name: str,
    role: StaffRole,
    password: str | None = None,
    employee_reference: str | None = None,
    department_id: UUID | None = None,
    designation: str | None = None,
    joining_date: date | None = None,
    phone: str | None = None,
) -> dict[str, object]:
    norm_email = email.strip().lower()
    user = db.scalar(select(StaffUser).where(func.lower(StaffUser.email) == norm_email).with_for_update())
    if user is None:
        if not password:
            raise HTTPException(status_code=422, detail={"code": "PASSWORD_REQUIRED", "message": "Password is required for new staff accounts."})
        try:
            validate_password_strength(password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail={"code": "WEAK_PASSWORD", "message": str(exc)}) from exc
        user = StaffUser(email=norm_email, display_name=display_name.strip()[:160], password_hash=hash_password(password), is_active=True)
        db.add(user)
        db.flush()

    membership = db.scalar(
        select(HospitalMembership).where(HospitalMembership.hospital_id == hospital_id, HospitalMembership.user_id == user.user_id).with_for_update()
    )
    if membership is None:
        membership = HospitalMembership(hospital_id=hospital_id, user_id=user.user_id, role=role.value, is_active=True)
        db.add(membership)
        db.flush()
    else:
        if user.user_id == actor_user_id and membership.role != role.value:
            raise HTTPException(status_code=403, detail={"code": "SELF_ROLE_CHANGE_FORBIDDEN", "message": "Cannot modify your own role."})
        membership.role = role.value

    prof = db.scalar(select(StaffProfile).where(StaffProfile.hospital_id == hospital_id, StaffProfile.user_id == user.user_id))
    if prof is None:
        prof = StaffProfile(hospital_id=hospital_id, user_id=user.user_id)
        db.add(prof)
    if employee_reference is not None:
        prof.employee_reference = employee_reference.strip()[:64]
    if department_id is not None:
        prof.department_id = department_id
    if designation is not None:
        prof.designation = designation.strip()[:120]
    if joining_date is not None:
        prof.joining_date = joining_date
    if phone is not None:
        prof.phone = phone.strip()[:32]

    record_audit_event(
        db,
        "admin.staff.onboarded",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="hospital_membership",
        target_id=membership.membership_id,
        details={"role": role.value},
        commit=False,
    )
    db.commit()
    return next(s for s in list_staff_admin(db, hospital_id=hospital_id) if s["membership_id"] == str(membership.membership_id))


def update_staff_membership_admin(
    db: Session,
    *,
    hospital_id: UUID,
    membership_id: UUID,
    actor_user_id: UUID,
    role: StaffRole | None = None,
    is_active: bool | None = None,
    department_id: UUID | None = None,
    designation: str | None = None,
    employment_status: str | None = None,
) -> dict[str, object]:
    _lock_hospital(db, hospital_id)
    membership = db.scalar(
        select(HospitalMembership)
        .where(HospitalMembership.hospital_id == hospital_id, HospitalMembership.membership_id == membership_id)
        .with_for_update()
    )
    if membership is None:
        raise HTTPException(status_code=404, detail={"code": "MEMBERSHIP_NOT_FOUND", "message": "Staff membership not found."})

    if membership.user_id == actor_user_id and (
        (role is not None and role.value != membership.role) or (is_active is False)
    ):
        raise HTTPException(status_code=403, detail={"code": "SELF_PRIVILEGE_EDIT_FORBIDDEN", "message": "Cannot elevate or deactivate your own membership."})

    was_active_admin = membership.is_active and membership.role in _ADMIN_ROLES
    new_role = role.value if role is not None else membership.role
    new_active = is_active if is_active is not None else membership.is_active
    will_be_active_admin = new_active and new_role in _ADMIN_ROLES

    if was_active_admin and not will_be_active_admin:
        other_admins = int(
            db.scalar(
                select(func.count(HospitalMembership.membership_id)).where(
                    HospitalMembership.hospital_id == hospital_id,
                    HospitalMembership.membership_id != membership_id,
                    HospitalMembership.is_active.is_(True),
                    HospitalMembership.role.in_(list(_ADMIN_ROLES)),
                )
            )
            or 0
        )
        if other_admins == 0:
            raise HTTPException(status_code=409, detail={"code": "LAST_ADMIN_PROTECTED", "message": "Cannot remove or suspend the last active hospital administrator."})

    membership.role = new_role
    membership.is_active = new_active

    prof = db.scalar(select(StaffProfile).where(StaffProfile.hospital_id == hospital_id, StaffProfile.user_id == membership.user_id))
    if prof is None:
        prof = StaffProfile(hospital_id=hospital_id, user_id=membership.user_id)
        db.add(prof)
    if department_id is not None:
        prof.department_id = department_id
    if designation is not None:
        prof.designation = designation.strip()[:120]
    if employment_status is not None:
        prof.employment_status = employment_status
    elif is_active is False:
        prof.employment_status = "suspended"
    elif is_active is True and prof.employment_status == "suspended":
        prof.employment_status = "active"

    if is_active is False:
        # Revoke sessions only if user has no other active memberships across hospitals (protects shared multi-hospital accounts)
        other_active = int(
            db.scalar(
                select(func.count(HospitalMembership.membership_id)).where(
                    HospitalMembership.user_id == membership.user_id,
                    HospitalMembership.membership_id != membership_id,
                    HospitalMembership.is_active.is_(True),
                )
            )
            or 0
        )
        if other_active == 0:
            db.execute(
                update(StaffSession)
                .where(StaffSession.user_id == membership.user_id, StaffSession.revoked_at.is_(None))
                .values(revoked_at=datetime.now(timezone.utc))
            )

    record_audit_event(
        db,
        "admin.staff_membership.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="hospital_membership",
        target_id=membership.membership_id,
        details={"role": membership.role, "is_active": str(membership.is_active)},
        commit=False,
    )
    db.commit()
    return next(s for s in list_staff_admin(db, hospital_id=hospital_id) if s["membership_id"] == str(membership.membership_id))


def create_staff_shift(
    db: Session,
    *,
    hospital_id: UUID,
    actor_user_id: UUID,
    user_id: UUID,
    shift_date: date,
    start_time: str,
    end_time: str,
    department_id: UUID | None = None,
    break_minutes: int = 30,
    shift_template: str = "day",
    notes: str | None = None,
) -> dict[str, object]:
    if start_time >= end_time:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SHIFT_TIME", "message": "start_time must be before end_time."})
    # Lock existing shifts for user on that date to prevent concurrent overlap
    existing = db.scalars(
        select(StaffShift)
        .where(
            StaffShift.hospital_id == hospital_id,
            StaffShift.user_id == user_id,
            StaffShift.shift_date == shift_date,
            StaffShift.status != "cancelled",
        )
        .with_for_update()
    ).all()
    for s in existing:
        if start_time < s.end_time and end_time > s.start_time:
            raise HTTPException(status_code=409, detail={"code": "SHIFT_OVERLAP", "message": "Staff member already has an overlapping shift."})

    shift = StaffShift(
        hospital_id=hospital_id,
        user_id=user_id,
        department_id=department_id,
        shift_date=shift_date,
        start_time=start_time,
        end_time=end_time,
        break_minutes=max(0, break_minutes),
        shift_template=shift_template,
        notes=notes.strip()[:300] if notes else None,
        created_by_user_id=actor_user_id,
    )
    db.add(shift)
    record_audit_event(
        db,
        "admin.staff_shift.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="staff_shift",
        target_id=shift.shift_id,
        commit=False,
    )
    db.commit()
    return {
        "shift_id": str(shift.shift_id),
        "user_id": str(shift.user_id),
        "department_id": str(shift.department_id) if shift.department_id else None,
        "shift_date": shift.shift_date.isoformat(),
        "start_time": shift.start_time,
        "end_time": shift.end_time,
        "shift_template": shift.shift_template,
        "status": shift.status,
    }


def list_staff_shifts(
    db: Session, *, hospital_id: UUID, start_date: date | None = None, end_date: date | None = None, user_id: UUID | None = None
) -> list[dict[str, object]]:
    stmt = select(StaffShift, StaffUser.display_name).join(StaffUser, StaffUser.user_id == StaffShift.user_id).where(StaffShift.hospital_id == hospital_id)
    if start_date:
        stmt = stmt.where(StaffShift.shift_date >= start_date)
    if end_date:
        stmt = stmt.where(StaffShift.shift_date <= end_date)
    if user_id:
        stmt = stmt.where(StaffShift.user_id == user_id)
    rows = db.execute(stmt.order_by(StaffShift.shift_date.asc(), StaffShift.start_time.asc())).all()
    return [
        {
            "shift_id": str(s.shift_id),
            "user_id": str(s.user_id),
            "display_name": name,
            "department_id": str(s.department_id) if s.department_id else None,
            "shift_date": s.shift_date.isoformat(),
            "start_time": s.start_time,
            "end_time": s.end_time,
            "break_minutes": s.break_minutes,
            "shift_template": s.shift_template,
            "status": s.status,
        }
        for s, name in rows
    ]


def submit_leave_request(
    db: Session,
    *,
    hospital_id: UUID,
    user_id: UUID,
    start_date: date,
    end_date: date,
    reason: str,
    doctor_id: UUID | None = None,
) -> dict[str, object]:
    if end_date < start_date:
        raise HTTPException(status_code=422, detail={"code": "INVALID_LEAVE_DATES", "message": "end_date must be on or after start_date."})
    if doctor_id is None:
        dsa = db.scalar(select(DoctorStaffAssignment).where(DoctorStaffAssignment.hospital_id == hospital_id, DoctorStaffAssignment.user_id == user_id, DoctorStaffAssignment.is_active.is_(True)))
        if dsa:
            doctor_id = dsa.doctor_id
    req = StaffLeaveRequest(
        hospital_id=hospital_id,
        user_id=user_id,
        doctor_id=doctor_id,
        start_date=start_date,
        end_date=end_date,
        reason=reason.strip()[:400],
        status="requested",
    )
    db.add(req)
    db.commit()
    return {
        "leave_id": str(req.leave_id),
        "user_id": str(req.user_id),
        "doctor_id": str(req.doctor_id) if req.doctor_id else None,
        "start_date": req.start_date.isoformat(),
        "end_date": req.end_date.isoformat(),
        "status": req.status,
    }


def review_leave_request(
    db: Session,
    *,
    hospital_id: UUID,
    leave_id: UUID,
    reviewer_user_id: UUID,
    status: str,
    review_note: str | None = None,
) -> dict[str, object]:
    if status not in {"approved", "rejected", "cancelled"}:
        raise HTTPException(status_code=422, detail={"code": "INVALID_LEAVE_STATUS", "message": "Invalid leave status."})
    req = db.scalar(
        select(StaffLeaveRequest).where(StaffLeaveRequest.hospital_id == hospital_id, StaffLeaveRequest.leave_id == leave_id).with_for_update()
    )
    if req is None:
        raise HTTPException(status_code=404, detail={"code": "LEAVE_NOT_FOUND", "message": "Leave request not found."})
    if req.status != "requested":
        raise HTTPException(status_code=409, detail={"code": "LEAVE_ALREADY_REVIEWED", "message": f"Leave is already '{req.status}'."})
    if status == "approved" and req.user_id == reviewer_user_id:
        raise HTTPException(status_code=403, detail={"code": "SELF_LEAVE_APPROVAL_FORBIDDEN", "message": "Cannot approve your own leave request."})

    req.status = status
    req.reviewed_by_user_id = reviewer_user_id
    req.review_note = review_note.strip()[:300] if review_note else None
    req.reviewed_at = datetime.now(timezone.utc)

    impact: dict[str, object] = {"affected_count": 0, "affected_appointments": [], "suggested_alternatives": []}
    if status == "approved" and req.doctor_id is not None:
        hosp = db.get(Hospital, hospital_id)
        tz = ZoneInfo(hosp.timezone if hosp and hosp.timezone else "Asia/Kolkata")
        s_dt = datetime.combine(req.start_date, time.min, tzinfo=tz).astimezone(timezone.utc)
        e_dt = datetime.combine(req.end_date + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
        impact = check_doctor_unavailability_impact(db, hospital_id=hospital_id, doctor_id=req.doctor_id, start_dt=s_dt, end_dt=e_dt)

    record_audit_event(
        db,
        f"admin.leave.{status}",
        "success",
        hospital_id=hospital_id,
        actor_user_id=reviewer_user_id,
        target_type="staff_leave_request",
        target_id=req.leave_id,
        details={"affected_appointments": str(impact["affected_count"])},
        commit=False,
    )
    db.commit()
    return {
        "leave_id": str(req.leave_id),
        "status": req.status,
        "impact": impact,
    }


def list_leave_requests(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    rows = db.execute(
        select(StaffLeaveRequest, StaffUser.display_name)
        .join(StaffUser, StaffUser.user_id == StaffLeaveRequest.user_id)
        .where(StaffLeaveRequest.hospital_id == hospital_id)
        .order_by(StaffLeaveRequest.created_at.desc())
    ).all()
    return [
        {
            "leave_id": str(r.leave_id),
            "user_id": str(r.user_id),
            "display_name": name,
            "doctor_id": str(r.doctor_id) if r.doctor_id else None,
            "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat(),
            "reason": r.reason,
            "status": r.status,
            "review_note": r.review_note,
        }
        for r, name in rows
    ]


def sync_administrative_alerts(db: Session, *, hospital_id: UUID) -> list[dict[str, object]]:
    """Evaluate operational conditions and upsert deduplicated administrative alerts without clinical PHI."""
    candidates: list[tuple[str, str, str, str, str]] = []

    pending_po = int(db.scalar(select(func.count(PurchaseOrder.po_id)).where(PurchaseOrder.hospital_id == hospital_id, PurchaseOrder.status == "submitted")) or 0)
    if pending_po > 0:
        candidates.append(("procurement", "medium", "pending_po_approval", "Pending Purchase Orders", f"{pending_po} purchase order(s) awaiting administrative approval."))

    pending_amend = int(
        db.scalar(select(func.count(LaboratoryReportVersion.report_version_id)).where(LaboratoryReportVersion.hospital_id == hospital_id, LaboratoryReportVersion.status == "draft")) or 0
    )
    if pending_amend > 0:
        candidates.append(("laboratory", "high", "pending_lab_amendments", "Pending Report Amendments", f"{pending_amend} laboratory report amendment(s) awaiting independent review."))

    failed_notif = int(db.scalar(select(func.count(NotificationOutbox.outbox_id)).where(NotificationOutbox.hospital_id == hospital_id, NotificationOutbox.status == "failed")) or 0)
    if failed_notif > 0:
        candidates.append(("notifications", "medium", "failed_notifications", "Failed Notifications", f"{failed_notif} notification(s) failed delivery in outbox."))

    low_stock = int(
        db.scalar(
            select(func.count(InventoryProduct.product_id)).where(
                InventoryProduct.hospital_id == hospital_id,
                InventoryProduct.is_active.is_(True),
                InventoryProduct.reorder_threshold > 0,
                func.coalesce(
                    select(func.sum(InventoryBalance.quantity_on_hand))
                    .where(InventoryBalance.product_id == InventoryProduct.product_id)
                    .correlate(InventoryProduct)
                    .scalar_subquery(),
                    0,
                )
                <= InventoryProduct.reorder_threshold,
            )
        )
        or 0
    )
    if low_stock > 0:
        candidates.append(("inventory", "high", "low_stock_products", "Low Stock Products", f"{low_stock} active product(s) at or below reorder threshold."))

    for cat, sev, ckey, title, msg in candidates:
        existing = db.scalar(
            select(AdministrativeAlert).where(
                AdministrativeAlert.hospital_id == hospital_id,
                AdministrativeAlert.condition_key == ckey,
                AdministrativeAlert.status.in_(["open", "acknowledged", "escalated"]),
            )
        )
        if existing is None:
            db.add(AdministrativeAlert(hospital_id=hospital_id, category=cat, severity=sev, condition_key=ckey, title=title, message=msg, status="open"))
        else:
            existing.message = msg
    db.commit()
    return list_administrative_alerts(db, hospital_id=hospital_id)


def list_administrative_alerts(db: Session, *, hospital_id: UUID, status: str | None = None) -> list[dict[str, object]]:
    stmt = select(AdministrativeAlert).where(AdministrativeAlert.hospital_id == hospital_id)
    if status:
        stmt = stmt.where(AdministrativeAlert.status == status)
    rows = db.scalars(stmt.order_by(AdministrativeAlert.created_at.desc())).all()
    return [
        {
            "alert_id": str(a.alert_id),
            "category": a.category,
            "severity": a.severity,
            "condition_key": a.condition_key,
            "title": a.title,
            "message": a.message,
            "status": a.status,
            "resolution_note": a.resolution_note,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]


def update_administrative_alert(
    db: Session, *, hospital_id: UUID, alert_id: UUID, actor_user_id: UUID, action: str, resolution_note: str | None = None
) -> dict[str, object]:
    alert = db.scalar(select(AdministrativeAlert).where(AdministrativeAlert.hospital_id == hospital_id, AdministrativeAlert.alert_id == alert_id).with_for_update())
    if alert is None:
        raise HTTPException(status_code=404, detail={"code": "ALERT_NOT_FOUND", "message": "Administrative alert not found."})
    now = datetime.now(timezone.utc)
    if action == "acknowledge":
        alert.status = "acknowledged"
        alert.acknowledged_by_user_id = actor_user_id
        alert.acknowledged_at = now
    elif action == "resolve":
        alert.status = "resolved"
        alert.resolved_by_user_id = actor_user_id
        alert.resolved_at = now
        alert.resolution_note = resolution_note.strip()[:400] if resolution_note else None
    else:
        raise HTTPException(status_code=422, detail={"code": "INVALID_ALERT_ACTION", "message": "Action must be acknowledge or resolve."})
    record_audit_event(
        db,
        f"admin.alert.{action}",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="administrative_alert",
        target_id=alert.alert_id,
        commit=False,
    )
    db.commit()
    return {"alert_id": str(alert.alert_id), "status": alert.status}


def list_audit_events_filtered(
    db: Session,
    *,
    hospital_id: UUID,
    action: str | None = None,
    outcome: str | None = None,
    actor_user_id: UUID | None = None,
    limit: int = 100,
) -> list[dict[str, object]]:
    stmt = (
        select(AuditEvent, StaffUser.display_name)
        .outerjoin(StaffUser, StaffUser.user_id == AuditEvent.actor_user_id)
        .where(AuditEvent.hospital_id == hospital_id)
    )
    if action:
        stmt = stmt.where(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if outcome:
        stmt = stmt.where(AuditEvent.outcome == outcome.strip())
    if actor_user_id:
        stmt = stmt.where(AuditEvent.actor_user_id == actor_user_id)
    rows = db.execute(stmt.order_by(AuditEvent.occurred_at.desc()).limit(min(limit, 500))).all()
    out: list[dict[str, object]] = []
    for ev, actor_name in rows:
        safe_details: dict[str, object] = {}
        for k, v in (ev.details or {}).items():
            if any(sk in k.lower() for sk in _SENSITIVE_DETAIL_KEYS):
                safe_details[k] = "[REDACTED]"
            else:
                safe_details[k] = v
        out.append(
            {
                "event_id": str(ev.event_id),
                "action": ev.action,
                "outcome": ev.outcome,
                "actor_user_id": str(ev.actor_user_id) if ev.actor_user_id else None,
                "actor_name": actor_name,
                "target_type": ev.target_type,
                "target_id": str(ev.target_id) if ev.target_id else None,
                "reason_code": ev.reason_code,
                "details": safe_details,
                "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
            }
        )
    return out


def list_notification_outbox_admin(db: Session, *, hospital_id: UUID, status: str | None = None, limit: int = 100) -> list[dict[str, object]]:
    stmt = select(NotificationOutbox).where(NotificationOutbox.hospital_id == hospital_id)
    if status:
        stmt = stmt.where(NotificationOutbox.status == status)
    rows = db.scalars(stmt.order_by(NotificationOutbox.created_at.desc()).limit(min(limit, 300))).all()
    return [
        {
            "outbox_id": str(n.outbox_id),
            "event_type": n.event_type,
            "channel": n.channel,
            "status": n.status,
            "attempts": n.attempts,
            "last_error": n.last_error,
            "created_at": n.created_at.isoformat() if n.created_at else None,
            "sent_at": n.sent_at.isoformat() if n.sent_at else None,
        }
        for n in rows
    ]


def retry_notification_outbox_admin(db: Session, *, hospital_id: UUID, outbox_id: UUID, actor_user_id: UUID) -> dict[str, object]:
    row = db.scalar(select(NotificationOutbox).where(NotificationOutbox.hospital_id == hospital_id, NotificationOutbox.outbox_id == outbox_id).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "OUTBOX_NOT_FOUND", "message": "Notification outbox entry not found."})
    if row.status == "sent":
        return {"outbox_id": str(row.outbox_id), "status": row.status}
    row.status = "queued"
    row.next_attempt_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "admin.notification.retried",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="notification_outbox",
        target_id=row.outbox_id,
        commit=False,
    )
    db.commit()
    return {"outbox_id": str(row.outbox_id), "status": row.status}
