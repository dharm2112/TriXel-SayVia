from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.config import Settings, get_settings
from app.db import get_db
from app.services.audit import record_audit_event
from app.services.queue import (
    call_next_patient,
    get_public_queue_snapshot,
    get_queue_status_for_token,
    list_staff_queue,
    update_queue_entry_status,
)
from app.services.ws_queue import queue_ws_manager

router = APIRouter(tags=["queue"])


class QueueCallNextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    queue_date: date | None = None
    doctor_id: UUID | None = None


class QueueStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(min_length=2, max_length=16)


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
    context: StaffContext = Depends(require_permission("appointments:read")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    entries = list_staff_queue(db, hospital_id=hospital_id, queue_date=queue_date)
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=queue_date)
    return {
        "queue_date": snapshot["queue_date"],
        "current_serving_token": snapshot["current_serving_token"],
        "waiting_count": snapshot["waiting_count"],
        "entries": entries,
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
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date)
    await queue_ws_manager.broadcast(hospital_id, snapshot)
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
) -> dict[str, object]:
    hospital_id = context.hospital.hospital_id
    entry = update_queue_entry_status(
        db,
        hospital_id=hospital_id,
        queue_entry_id=queue_entry_id,
        new_status=body.status,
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
    snapshot = get_public_queue_snapshot(db, hospital_id=hospital_id, queue_date=entry.queue_date)
    await queue_ws_manager.broadcast(hospital_id, snapshot)
    return {
        "queue_entry_id": entry.queue_entry_id,
        "token_number": entry.token_number,
        "status": entry.status,
        "queue_date": entry.queue_date.isoformat(),
    }


@router.websocket("/ws/queue")
async def queue_websocket(
    websocket: WebSocket,
    hospital_id: UUID | None = None,
    db: Session = Depends(get_db),
) -> None:
    target_hospital_id = hospital_id or get_settings().hospital_id
    await queue_ws_manager.connect(target_hospital_id, websocket)
    try:
        snapshot = get_public_queue_snapshot(db, hospital_id=target_hospital_id)
        await websocket.send_json(snapshot)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        queue_ws_manager.disconnect(target_hospital_id, websocket)
    except Exception:
        queue_ws_manager.disconnect(target_hospital_id, websocket)
