"""Queue routes: public minimal status, doctor-scoped staff controls, and WebSocket sync."""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, get_staff_context, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.services.audit import record_audit_event
from app.services.queue import (
    call_next_patient,
    check_in_queue_entry,
    get_hospital_local_date,
    get_or_create_queue_control,
    get_public_queue_snapshot,
    get_queue_status_for_token,
    list_staff_queue,
    update_queue_entry_status,
)
from app.services.tracking import resolve_active_tracking_session
from contextlib import contextmanager
import json
from urllib.parse import urlsplit

from app.services.ws_queue import consume_db_ws_ticket, issue_db_ws_ticket, queue_ws_manager


@contextmanager
def _short_lived_ws_db(websocket: WebSocket):
    override = websocket.app.dependency_overrides.get(get_db)
    gen = override() if override is not None else get_db()
    db = next(gen)
    try:
        yield db
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def _is_allowed_ws_origin(origin: str | None, settings: Settings) -> bool:
    if not origin:
        return True
    parsed = urlsplit(origin)
    expected = urlsplit(settings.frontend_origin)
    if (parsed.scheme, parsed.netloc) == (expected.scheme, expected.netloc):
        return True
    if settings.app_environment in {"development", "test"} and parsed.hostname in {"127.0.0.1", "localhost"}:
        return True
    return False


router = APIRouter(tags=["queue"])


@router.post("/staff/ws-ticket")
def create_staff_ws_ticket(
    doctor_id: UUID | None = None,
    staff: StaffContext = Depends(get_staff_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    ticket = issue_db_ws_ticket(
        db,
        hospital_id=staff.hospital.hospital_id,
        appointment_id=None,
        doctor_id=doctor_id,
        audience=staff.membership.role,
        staff_user_id=staff.user.user_id,
        staff_session_id=staff.session.session_id,
        role=staff.membership.role,
        ttl_seconds=60,
    )
    return {
        "ws_ticket": ticket,
        "hospital_id": str(staff.hospital.hospital_id),
        "audience": staff.membership.role,
        "expires_in_seconds": 60,
    }


@router.websocket("/ws/queue")
async def queue_websocket(
    websocket: WebSocket,
    hospital_id: UUID | None = None,
    doctor_id: UUID | None = None,
    ws_ticket: str | None = None,
    tracking_session: str | None = None,
) -> None:
    settings = get_settings()
    if not _is_allowed_ws_origin(websocket.headers.get("origin"), settings):
        await websocket.close(code=4403)
        return

    # Never accept reusable tracking_session credentials in WebSocket URL query strings
    if tracking_session is not None:
        await websocket.close(code=4401)
        return

    target_hospital_id = hospital_id or settings.hospital_id
    target_doctor_id = doctor_id
    appt_id: UUID | None = None
    audience = "public"
    staff_user_id: UUID | None = None
    role: str | None = None

    if ws_ticket:
        with _short_lived_ws_db(websocket) as db:
            rec = consume_db_ws_ticket(db, ws_ticket, hospital_id=target_hospital_id)
        if rec is None:
            await websocket.close(code=4401)
            return
        target_hospital_id = rec.hospital_id
        appt_id = rec.appointment_id
        target_doctor_id = rec.doctor_id if rec.doctor_id is not None else target_doctor_id
        audience = rec.audience
        staff_user_id = rec.staff_user_id
        role = rec.role

    await queue_ws_manager.connect(
        target_hospital_id,
        websocket,
        doctor_id=target_doctor_id,
        appointment_id=appt_id,
        audience=audience,
        staff_user_id=staff_user_id,
        role=role,
    )
    try:
        with _short_lived_ws_db(websocket) as db:
            snapshot = get_public_queue_snapshot(
                db,
                hospital_id=target_hospital_id,
                doctor_id=target_doctor_id,
            )
        await websocket.send_json(snapshot)
        while True:
            msg = await websocket.receive_text()
            low = msg.strip().lower()
            if low == "ping":
                await websocket.send_json({"event": "pong", "timestamp": datetime.now(timezone.utc).isoformat()})
                continue
            if msg.strip().startswith("{"):
                try:
                    data = json.loads(msg)
                except ValueError:
                    continue
                if isinstance(data, dict) and data.get("type") == "auth":
                    token = str(data.get("tracking_session") or "").strip()
                    if not token:
                        await websocket.close(code=4401)
                        return
                    with _short_lived_ws_db(websocket) as db:
                        try:
                            t_sess, _ = resolve_active_tracking_session(
                                db,
                                hospital_id=target_hospital_id,
                                session_token=token,
                            )
                        except HTTPException:
                            await websocket.close(code=4401)
                            return
                    queue_ws_manager.disconnect(target_hospital_id, websocket)
                    # Re-register with verified appointment scope (already accepted)
                    from app.services.ws_queue import _Subscriber

                    with queue_ws_manager._lock:
                        queue_ws_manager._connections[target_hospital_id].add(
                            _Subscriber(
                                websocket=websocket,
                                doctor_id=target_doctor_id,
                                appointment_id=t_sess.appointment_id,
                                audience="patient",
                            )
                        )
                    await websocket.send_json({"event": "auth.ok", "timestamp": datetime.now(timezone.utc).isoformat()})
    except WebSocketDisconnect:
        queue_ws_manager.disconnect(target_hospital_id, websocket)
    except Exception:
        queue_ws_manager.disconnect(target_hospital_id, websocket)


class QueueCallNextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queue_date: date | None = None
    doctor_id: UUID | None = None


class QueueStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=2, max_length=20)


class QueuePauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doctor_id: UUID
    queue_date: date | None = None
    pause_reason: str | None = Field(default=None, max_length=240)


class QueueDelayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doctor_id: UUID
    queue_date: date | None = None
    delay_minutes: int = Field(ge=0, le=240)


@router.get("/queue/status")
def public_queue_status(
    token_number: str | None = Query(default=None, min_length=2, max_length=16),
    appointment_id: UUID | None = None,
    queue_date: date | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    if token_number is None and appointment_id is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "QUEUE_LOOKUP_REQUIRED",
                "message": "Provide a token_number or appointment_id.",
            },
        )
    result = get_queue_status_for_token(
        db,
        hospital_id=settings.hospital_id,
        token_number=token_number,
        appointment_id=appointment_id,
        queue_date=queue_date,
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue token was not found."},
        )
    return result


@router.get("/staff/queue")
def staff_queue_list(
    queue_date: date | None = Query(default=None, alias="date"),
    doctor_id: UUID | None = None,
    department_id: UUID | None = None,
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    entries = list_staff_queue(
        db,
        hospital_id=hospital_id,
        queue_date=queue_date,
        doctor_id=doctor_id,
        department_id=department_id,
    )
    snapshot = get_public_queue_snapshot(
        db,
        hospital_id=hospital_id,
        queue_date=queue_date,
        doctor_id=doctor_id,
    )
    return {
        "queue_date": snapshot["queue_date"],
        "current_serving_token": snapshot["current_serving_token"],
        "waiting_count": snapshot["waiting_count"],
        "is_paused": snapshot["is_paused"],
        "delay_minutes": snapshot["delay_minutes"],
        "entries": entries,
    }


class QueueCheckInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow_override: bool = False
    override_reason: str | None = Field(default=None, max_length=240)


@router.post("/staff/queue/check-in/{appointment_id}")
async def staff_queue_check_in(
    appointment_id: UUID,
    body: QueueCheckInRequest | None = None,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    req = body or QueueCheckInRequest()
    if req.allow_override and not (req.override_reason and req.override_reason.strip()):
        raise HTTPException(
            status_code=422,
            detail={"code": "OVERRIDE_REASON_REQUIRED", "message": "An override reason is required for out-of-window check-in."},
        )
    entry = check_in_queue_entry(
        db,
        hospital_id=hospital_id,
        appointment_id=appointment_id,
        window_minutes=settings.queue_checkin_window_minutes,
        late_grace_minutes=settings.queue_checkin_late_grace_minutes,
        allow_override=req.allow_override,
    )
    record_audit_event(
        db,
        "queue.checked_in",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="queue_entry",
        target_id=entry.queue_entry_id,
        details={
            "token_number": entry.token_number,
            "override": str(req.allow_override).lower(),
            "override_reason": req.override_reason.strip() if req.override_reason else "",
        },
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(
        db,
        hospital_id=hospital_id,
        queue_date=entry.queue_date,
        doctor_id=entry.doctor_id,
    )
    await queue_ws_manager.broadcast(
        hospital_id,
        snapshot,
        doctor_id=entry.doctor_id,
        appointment_id=entry.appointment_id,
    )
    return {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
    }


@router.post("/staff/queue/call-next")
async def staff_queue_call_next(
    body: QueueCallNextRequest | None = None,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    req = body or QueueCallNextRequest()
    entry = call_next_patient(
        db,
        hospital_id=hospital_id,
        queue_date=req.queue_date,
        doctor_id=req.doctor_id,
    )
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_WAITING_PATIENTS", "message": "No waiting patients in the queue."},
        )
    record_audit_event(
        db,
        "queue.called_next",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="queue_entry",
        target_id=entry.queue_entry_id,
        details={"token_number": entry.token_number},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(
        db,
        hospital_id=hospital_id,
        queue_date=entry.queue_date,
        doctor_id=entry.doctor_id,
    )
    await queue_ws_manager.broadcast(
        hospital_id,
        snapshot,
        doctor_id=entry.doctor_id,
        appointment_id=entry.appointment_id,
    )
    return {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
    }


@router.post("/staff/queue/pause")
async def staff_queue_pause(
    body: QueuePauseRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=body.doctor_id, queue_date=q_date)
    ctrl.is_paused = True
    ctrl.pause_reason = body.pause_reason
    ctrl.updated_by_user_id = context.user.user_id
    record_audit_event(
        db,
        "queue.paused",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=body.doctor_id,
        details={"queue_date": q_date.isoformat()},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=body.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snapshot, doctor_id=body.doctor_id)
    return {"doctor_id": str(body.doctor_id), "queue_date": q_date.isoformat(), "is_paused": True, "pause_reason": ctrl.pause_reason}


@router.post("/staff/queue/resume")
async def staff_queue_resume(
    body: QueuePauseRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=body.doctor_id, queue_date=q_date)
    ctrl.is_paused = False
    ctrl.pause_reason = None
    ctrl.updated_by_user_id = context.user.user_id
    from app.services.notifications import evaluate_near_turn_notifications_for_queue

    evaluate_near_turn_notifications_for_queue(
        db,
        hospital_id=hospital_id,
        doctor_id=body.doctor_id,
        queue_date=q_date,
    )
    record_audit_event(
        db,
        "queue.resumed",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=body.doctor_id,
        details={"queue_date": q_date.isoformat()},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=body.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snapshot, doctor_id=body.doctor_id)
    return {"doctor_id": str(body.doctor_id), "queue_date": q_date.isoformat(), "is_paused": False}


@router.post("/staff/queue/delay")
async def staff_queue_delay(
    body: QueueDelayRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    q_date = body.queue_date or get_hospital_local_date(db, hospital_id)
    ctrl = get_or_create_queue_control(db, hospital_id=hospital_id, doctor_id=body.doctor_id, queue_date=q_date)
    ctrl.delay_minutes = body.delay_minutes
    ctrl.updated_by_user_id = context.user.user_id
    record_audit_event(
        db,
        "queue.delay_updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="doctor",
        target_id=body.doctor_id,
        details={"delay_minutes": str(body.delay_minutes)},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=q_date, doctor_id=body.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snapshot, doctor_id=body.doctor_id)
    return {"doctor_id": str(body.doctor_id), "queue_date": q_date.isoformat(), "delay_minutes": ctrl.delay_minutes}


@router.post("/staff/queue/recall/{queue_entry_id}")
async def staff_queue_recall(
    queue_entry_id: UUID,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Explicitly recall an already-called patient without advancing the queue."""
    from sqlalchemy import select
    from app.models import QueueEntry

    hospital_id = context.hospital.hospital_id
    entry = db.scalar(
        select(QueueEntry)
        .where(QueueEntry.hospital_id == hospital_id, QueueEntry.queue_entry_id == queue_entry_id)
        .with_for_update()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail={"code": "QUEUE_ENTRY_NOT_FOUND", "message": "Queue entry was not found."})
    if entry.status != "called":
        raise HTTPException(status_code=409, detail={"code": "INVALID_QUEUE_TRANSITION", "message": "Only a currently called patient can be recalled."})
    entry.called_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        "queue.recalled",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="queue_entry",
        target_id=entry.queue_entry_id,
        details={"token_number": entry.token_number},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date, doctor_id=entry.doctor_id)
    await queue_ws_manager.broadcast(hospital_id, snapshot, doctor_id=entry.doctor_id, appointment_id=entry.appointment_id)
    return {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
    }


@router.patch("/staff/queue/{queue_entry_id}")
async def staff_queue_update_status(
    queue_entry_id: UUID,
    body: QueueStatusUpdateRequest,
    context: StaffContext = Depends(require_permission("appointments:status:update")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    entry = update_queue_entry_status(
        db,
        hospital_id=hospital_id,
        queue_entry_id=queue_entry_id,
        new_status=body.status,
        window_minutes=settings.queue_checkin_window_minutes,
        late_grace_minutes=settings.queue_checkin_late_grace_minutes,
    )
    record_audit_event(
        db,
        "queue.status.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=context.user.user_id,
        target_type="queue_entry",
        target_id=entry.queue_entry_id,
        details={"status": entry.status, "token_number": entry.token_number},
        commit=False,
    )
    db.commit()
    snapshot = get_public_queue_snapshot(
        db,
        hospital_id=hospital_id,
        queue_date=entry.queue_date,
        doctor_id=entry.doctor_id,
    )
    await queue_ws_manager.broadcast(
        hospital_id,
        snapshot,
        doctor_id=entry.doctor_id,
        appointment_id=entry.appointment_id,
    )
    return {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
    }
