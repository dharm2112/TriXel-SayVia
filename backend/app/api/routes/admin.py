"""Phase 9 centralized hospital administration, staff, scheduling, analytics, export, and AI routes."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.config import Settings, get_settings
from app.db import get_db
from app.services.admin_ai import handle_admin_ai_query
from app.services.admin_analytics import (
    METRIC_DEFINITIONS,
    get_financial_analytics,
    get_laboratory_analytics,
    get_live_operations_overview,
    get_operations_analytics,
    get_pharmacy_inventory_analytics,
)
from app.services.admin_exports import create_and_run_export_job, download_export_job_bytes, list_export_jobs
from app.services.admin_operations import (
    check_doctor_unavailability_impact,
    create_hospital_holiday,
    create_staff_shift,
    get_or_init_hospital_settings,
    list_administrative_alerts,
    list_audit_events_filtered,
    list_departments_admin,
    list_doctors_admin,
    list_hospital_holidays,
    list_leave_requests,
    list_notification_outbox_admin,
    list_staff_admin,
    list_staff_shifts,
    onboard_or_update_staff_admin,
    preview_hospital_settings_update,
    retry_notification_outbox_admin,
    review_leave_request,
    rollback_hospital_settings,
    submit_leave_request,
    sync_administrative_alerts,
    update_administrative_alert,
    update_hospital_settings,
    update_staff_membership_admin,
    upsert_department_admin,
    upsert_doctor_admin,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _perms(ctx: StaffContext) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(StaffRole(ctx.membership.role), frozenset())


class HospitalSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = None
    logo_url: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    location_text: str | None = None
    timezone: str | None = None
    preferred_language: str | None = None
    supported_languages: list[str] | None = None
    operating_hours_json: dict[str, object] | None = None
    default_appointment_duration_minutes: int | None = None
    max_appointments_per_day: int | None = None
    checkin_window_minutes: int | None = None
    queue_config_json: dict[str, object] | None = None
    notification_preferences_json: dict[str, object] | None = None
    payment_methods_json: list[str] | None = None
    laboratory_config_json: dict[str, object] | None = None
    document_header: str | None = None
    document_footer: str | None = None
    voice_config_json: dict[str, object] | None = None
    change_summary: str | None = None


class HolidayCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    holiday_date: date
    name: str = Field(min_length=2, max_length=160)
    is_closed: bool = True
    notes: str | None = None


class DepartmentUpsertInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, min_length=2, max_length=400)
    is_active: bool | None = None
    head_user_id: UUID | None = None
    working_hours: dict[str, object] | None = None
    room_location: str | None = None
    services_summary: str | None = None


class DoctorUpsertInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_id: UUID | None = None
    department_id: UUID | None = None
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    specialty: str | None = Field(default=None, min_length=2, max_length=120)
    profile_summary: str | None = None
    room_number: str | None = None
    is_active: bool | None = None
    designation: str | None = None
    registration_number: str | None = None
    supported_languages: list[str] | None = None
    consultation_duration_minutes: int | None = None
    consultation_fee_ref: Decimal | None = None
    followup_fee_ref: Decimal | None = None
    leave_status: str | None = None
    staff_user_id: UUID | None = None


class StaffOnboardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    display_name: str = Field(min_length=2, max_length=160)
    role: StaffRole
    password: str | None = None
    employee_reference: str | None = None
    department_id: UUID | None = None
    designation: str | None = None
    joining_date: date | None = None
    phone: str | None = None


class StaffMembershipPatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: StaffRole | None = None
    is_active: bool | None = None
    department_id: UUID | None = None
    designation: str | None = None
    employment_status: str | None = None


class ShiftCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    shift_date: date
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    department_id: UUID | None = None
    break_minutes: int = 30
    shift_template: str = "day"
    notes: str | None = None


class LeaveSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    end_date: date
    reason: str = Field(min_length=3, max_length=400)
    doctor_id: UUID | None = None


class LeaveReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    review_note: str | None = None


class AlertActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    resolution_note: str | None = None


class ExportCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_type: str
    export_format: str
    date_range: str = "today"
    start_date: date | None = None
    end_date: date | None = None


class AdminAiQueryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=500)
    language: str = "en-IN"


@router.get("/overview")
def get_admin_overview(
    date_range: str = Query(default="today"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    department_id: UUID | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_live_operations_overview(
        db,
        hospital_id=ctx.hospital.hospital_id,
        permissions=_perms(ctx),
        date_range=date_range,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
    )


@router.get("/analytics/definitions")
def get_metric_definitions(ctx: StaffContext = Depends(require_permission("admin:overview:read"))) -> dict[str, object]:
    return {"definitions": METRIC_DEFINITIONS}


@router.get("/analytics/operations")
def get_ops_analytics_route(
    date_range: str = Query(default="today"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    department_id: UUID | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("analytics:operations:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_operations_analytics(
        db,
        hospital_id=ctx.hospital.hospital_id,
        date_range=date_range,
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
    )


@router.get("/analytics/finance")
def get_fin_analytics_route(
    date_range: str = Query(default="today"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("analytics:financial:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_financial_analytics(
        db, hospital_id=ctx.hospital.hospital_id, date_range=date_range, start_date=start_date, end_date=end_date
    )


@router.get("/analytics/pharmacy-inventory")
def get_pharm_inv_analytics_route(
    ctx: StaffContext = Depends(require_permission("analytics:pharmacy:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_pharmacy_inventory_analytics(db, hospital_id=ctx.hospital.hospital_id)


@router.get("/analytics/laboratory")
def get_lab_analytics_route(
    ctx: StaffContext = Depends(require_permission("analytics:laboratory:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_laboratory_analytics(db, hospital_id=ctx.hospital.hospital_id)


@router.get("/settings")
def get_settings_route(
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return get_or_init_hospital_settings(db, hospital_id=ctx.hospital.hospital_id, settings=settings)


@router.post("/settings/preview")
def preview_settings_route(
    payload: HospitalSettingsPatch,
    ctx: StaffContext = Depends(require_permission("admin:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return preview_hospital_settings_update(db, hospital_id=ctx.hospital.hospital_id, updates=payload.model_dump(exclude={"change_summary"}))


@router.patch("/settings")
def patch_settings_route(
    payload: HospitalSettingsPatch,
    ctx: StaffContext = Depends(require_permission("admin:settings:manage")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return update_hospital_settings(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        updates=payload.model_dump(exclude={"change_summary"}),
        change_summary=payload.change_summary,
        settings=settings,
    )


@router.post("/settings/rollback/{version_number}")
def rollback_settings_route(
    version_number: int,
    ctx: StaffContext = Depends(require_permission("admin:settings:manage")),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return rollback_hospital_settings(
        db, hospital_id=ctx.hospital.hospital_id, version_number=version_number, actor_user_id=ctx.user.user_id, settings=settings
    )


@router.get("/holidays")
def get_holidays_route(
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_hospital_holidays(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/holidays", status_code=201)
def post_holiday_route(
    payload: HolidayCreateInput,
    ctx: StaffContext = Depends(require_permission("admin:settings:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return create_hospital_holiday(
        db,
        hospital_id=ctx.hospital.hospital_id,
        holiday_date=payload.holiday_date,
        name=payload.name,
        is_closed=payload.is_closed,
        notes=payload.notes,
        actor_user_id=ctx.user.user_id,
    )


@router.get("/departments")
def get_departments_route(
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_departments_admin(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/departments")
def upsert_department_route(
    payload: DepartmentUpsertInput,
    ctx: StaffContext = Depends(require_permission("admin:department:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return upsert_department_admin(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.get("/doctors")
def get_doctors_route(
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_doctors_admin(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/doctors")
def upsert_doctor_route(
    payload: DoctorUpsertInput,
    ctx: StaffContext = Depends(require_permission("admin:doctor:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return upsert_doctor_admin(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.get("/doctors/{doctor_id}/unavailability-impact")
def get_doctor_impact_route(
    doctor_id: UUID,
    start_dt: datetime = Query(...),
    end_dt: datetime = Query(...),
    ctx: StaffContext = Depends(require_permission("admin:doctor:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return check_doctor_unavailability_impact(
        db, hospital_id=ctx.hospital.hospital_id, doctor_id=doctor_id, start_dt=start_dt, end_dt=end_dt
    )


@router.get("/staff")
def get_staff_route(
    ctx: StaffContext = Depends(require_permission("staff:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_staff_admin(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/staff", status_code=201)
def post_staff_route(
    payload: StaffOnboardInput,
    ctx: StaffContext = Depends(require_permission("admin:staff:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return onboard_or_update_staff_admin(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.patch("/staff/{membership_id}")
def patch_staff_route(
    membership_id: UUID,
    payload: StaffMembershipPatchInput,
    ctx: StaffContext = Depends(require_permission("admin:staff:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return update_staff_membership_admin(
        db,
        hospital_id=ctx.hospital.hospital_id,
        membership_id=membership_id,
        actor_user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.get("/roles")
def get_roles_matrix_route(ctx: StaffContext = Depends(require_permission("admin:overview:read"))) -> list[dict[str, object]]:
    return [
        {"role": role.value, "permissions": sorted(perms)}
        for role, perms in sorted(ROLE_PERMISSIONS.items(), key=lambda kv: kv[0].value)
    ]


@router.get("/shifts")
def get_shifts_route(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    user_id: UUID | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_staff_shifts(db, hospital_id=ctx.hospital.hospital_id, start_date=start_date, end_date=end_date, user_id=user_id)


@router.post("/shifts", status_code=201)
def post_shift_route(
    payload: ShiftCreateInput,
    ctx: StaffContext = Depends(require_permission("admin:schedule:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return create_staff_shift(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.get("/leaves")
def get_leaves_route(
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_leave_requests(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/leaves", status_code=201)
def post_leave_route(
    payload: LeaveSubmitInput,
    ctx: StaffContext = Depends(require_permission("staff:access")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return submit_leave_request(
        db,
        hospital_id=ctx.hospital.hospital_id,
        user_id=ctx.user.user_id,
        **payload.model_dump(),
    )


@router.post("/leaves/{leave_id}/review")
def post_review_leave_route(
    leave_id: UUID,
    payload: LeaveReviewInput,
    ctx: StaffContext = Depends(require_permission("admin:leave:approve")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return review_leave_request(
        db,
        hospital_id=ctx.hospital.hospital_id,
        leave_id=leave_id,
        reviewer_user_id=ctx.user.user_id,
        status=payload.status,
        review_note=payload.review_note,
    )


@router.get("/alerts")
def get_alerts_route(
    sync: bool = Query(default=False),
    status: str | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    if sync:
        return sync_administrative_alerts(db, hospital_id=ctx.hospital.hospital_id)
    return list_administrative_alerts(db, hospital_id=ctx.hospital.hospital_id, status=status)


@router.post("/alerts/{alert_id}")
def post_alert_action_route(
    alert_id: UUID,
    payload: AlertActionInput,
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return update_administrative_alert(
        db,
        hospital_id=ctx.hospital.hospital_id,
        alert_id=alert_id,
        actor_user_id=ctx.user.user_id,
        action=payload.action,
        resolution_note=payload.resolution_note,
    )


@router.get("/audit")
def get_audit_route(
    action: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    actor_user_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: StaffContext = Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_audit_events_filtered(
        db,
        hospital_id=ctx.hospital.hospital_id,
        action=action,
        outcome=outcome,
        actor_user_id=actor_user_id,
        limit=limit,
    )


@router.get("/notifications")
def get_notifications_route(
    status: str | None = Query(default=None),
    ctx: StaffContext = Depends(require_permission("notifications:manage")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_notification_outbox_admin(db, hospital_id=ctx.hospital.hospital_id, status=status)


@router.post("/notifications/{outbox_id}/retry")
def post_retry_notification_route(
    outbox_id: UUID,
    ctx: StaffContext = Depends(require_permission("notifications:manage")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return retry_notification_outbox_admin(
        db, hospital_id=ctx.hospital.hospital_id, outbox_id=outbox_id, actor_user_id=ctx.user.user_id
    )


@router.get("/exports")
def get_exports_route(
    ctx: StaffContext = Depends(require_permission("analytics:export")),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_export_jobs(db, hospital_id=ctx.hospital.hospital_id)


@router.post("/exports", status_code=201)
def post_export_route(
    payload: ExportCreateInput,
    ctx: StaffContext = Depends(require_permission("analytics:export")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return create_and_run_export_job(
        db,
        hospital_id=ctx.hospital.hospital_id,
        actor_user_id=ctx.user.user_id,
        permissions=_perms(ctx),
        **payload.model_dump(),
    )


@router.get("/exports/{job_id}/download")
def download_export_route(
    job_id: UUID,
    ctx: StaffContext = Depends(require_permission("analytics:export")),
    db: Session = Depends(get_db),
) -> Response:
    job, data, media = download_export_job_bytes(
        db,
        hospital_id=ctx.hospital.hospital_id,
        job_id=job_id,
        actor_user_id=ctx.user.user_id,
        permissions=_perms(ctx),
    )
    return Response(
        content=data,
        media_type=media,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{job.report_type}.{job.export_format}"',
        },
    )


@router.post("/ai-assistant")
def post_ai_assistant_route(
    payload: AdminAiQueryInput,
    ctx: StaffContext = Depends(require_permission("admin:overview:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return handle_admin_ai_query(
        db,
        hospital_id=ctx.hospital.hospital_id,
        permissions=_perms(ctx),
        transcript=payload.transcript,
        language=payload.language,
    )
