"""Hospital, doctor, and private-tracking WebSocket manager with single-use tickets and PG LISTEN/NOTIFY."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import secrets
from threading import Event as ThreadEvent, Lock, Thread
from uuid import UUID, uuid4

from fastapi import WebSocket
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
PG_QUEUE_CHANNEL = "sayvia_queue_events"


@dataclass
class WsTicketRecord:
    hospital_id: UUID
    appointment_id: UUID | None
    doctor_id: UUID | None
    expires_at: datetime
    audience: str = "patient"
    staff_user_id: UUID | None = None
    staff_session_id: UUID | None = None
    role: str | None = None


class WsTicketStore:
    """Short-lived, single-use WebSocket ticket store (avoids putting session tokens in URLs)."""

    def __init__(self, ttl_seconds: int = 60) -> None:
        self._ttl = timedelta(seconds=ttl_seconds)
        self._tickets: dict[str, WsTicketRecord] = {}
        self._lock = Lock()

    def issue(
        self,
        *,
        hospital_id: UUID,
        appointment_id: UUID,
        doctor_id: UUID | None = None,
    ) -> str:
        now = datetime.now(timezone.utc)
        ticket = secrets.token_urlsafe(24)
        with self._lock:
            expired = [k for k, v in self._tickets.items() if v.expires_at <= now]
            for k in expired:
                self._tickets.pop(k, None)
            self._tickets[ticket] = WsTicketRecord(
                hospital_id=hospital_id,
                appointment_id=appointment_id,
                doctor_id=doctor_id,
                expires_at=now + self._ttl,
            )
        return ticket

    def consume(self, ticket: str, *, hospital_id: UUID | None = None) -> WsTicketRecord | None:
        now = datetime.now(timezone.utc)
        with self._lock:
            rec = self._tickets.pop(ticket.strip(), None)
        if rec is None or rec.expires_at <= now:
            return None
        if hospital_id is not None and rec.hospital_id != hospital_id:
            return None
        return rec


ws_ticket_store = WsTicketStore()


def issue_db_ws_ticket(
    db: Session,
    *,
    hospital_id: UUID,
    appointment_id: UUID | None = None,
    doctor_id: UUID | None = None,
    audience: str = "patient",
    staff_user_id: UUID | None = None,
    staff_session_id: UUID | None = None,
    role: str | None = None,
    ttl_seconds: int = 60,
) -> str:
    """Issue a DB-backed, single-use, cross-instance WebSocket ticket."""
    from app.models import WebSocketTicket

    now = datetime.now(timezone.utc)
    raw = secrets.token_urlsafe(24)
    ticket_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    # Opportunistic cleanup of expired tickets
    db.execute(delete(WebSocketTicket).where(WebSocketTicket.expires_at <= now))
    db.add(
        WebSocketTicket(
            ticket_id=uuid4(),
            hospital_id=hospital_id,
            appointment_id=appointment_id,
            doctor_id=doctor_id,
            audience=audience,
            staff_user_id=staff_user_id,
            staff_session_id=staff_session_id,
            role=role,
            ticket_hash=ticket_hash,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
    )
    db.commit()
    return raw


def consume_db_ws_ticket(
    db: Session,
    raw_ticket: str,
    *,
    hospital_id: UUID | None = None,
) -> WsTicketRecord | None:
    """Atomically consume a single-use WebSocket ticket across any backend instance."""
    from app.models import HospitalMembership, StaffSession, StaffUser, WebSocketTicket

    cleaned = raw_ticket.strip()
    if not cleaned:
        return None
    now = datetime.now(timezone.utc)
    ticket_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    stmt = (
        update(WebSocketTicket)
        .where(
            WebSocketTicket.ticket_hash == ticket_hash,
            WebSocketTicket.consumed_at.is_(None),
            WebSocketTicket.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(
            WebSocketTicket.hospital_id,
            WebSocketTicket.appointment_id,
            WebSocketTicket.doctor_id,
            WebSocketTicket.expires_at,
            WebSocketTicket.audience,
            WebSocketTicket.staff_user_id,
            WebSocketTicket.staff_session_id,
            WebSocketTicket.role,
        )
    )
    if hospital_id is not None:
        stmt = stmt.where(WebSocketTicket.hospital_id == hospital_id)
    row = db.execute(stmt).one_or_none()
    db.commit()
    if row is None:
        return None

    rec = WsTicketRecord(
        hospital_id=row[0],
        appointment_id=row[1],
        doctor_id=row[2],
        expires_at=row[3],
        audience=row[4] or "patient",
        staff_user_id=row[5],
        staff_session_id=row[6],
        role=row[7],
    )
    # Staff tickets must still have an active user, unrevoked session, and matching active hospital membership
    if rec.audience != "patient":
        if rec.staff_user_id is None or rec.staff_session_id is None:
            return None
        user = db.get(StaffUser, rec.staff_user_id)
        sess = db.get(StaffSession, rec.staff_session_id)
        if user is None or not user.is_active:
            return None
        sess_exp = sess.expires_at.replace(tzinfo=timezone.utc) if sess and sess.expires_at.tzinfo is None else (sess.expires_at if sess else None)
        if sess is None or sess.revoked_at is not None or sess_exp is None or sess_exp <= now:
            return None
        from sqlalchemy import select

        membership = db.scalar(
            select(HospitalMembership).where(
                HospitalMembership.hospital_id == rec.hospital_id,
                HospitalMembership.user_id == rec.staff_user_id,
                HospitalMembership.is_active.is_(True),
            )
        )
        if membership is None or (rec.role and membership.role != rec.role):
            return None
    return rec


@dataclass(eq=False)
class _Subscriber:
    websocket: WebSocket
    doctor_id: UUID | None = None
    appointment_id: UUID | None = None
    audience: str = "public"
    staff_user_id: UUID | None = None
    role: str | None = None


PHARMACIST_INVENTORY_EVENTS = frozenset({
    "inventory.stock_updated",
    "inventory.batch_recalled",
    "inventory.recall_issued",
    "inventory.stock_reserved",
    "inventory.reservation_created",
    "inventory.reservation_expired",
    "inventory.reservation_renewed",
    "inventory.reservation_released",
})

PATIENT_BILLING_EVENTS = frozenset({
    "billing.charge_created",
    "billing.invoice_issued",
    "billing.payment_pending",
    "billing.payment_confirmed",
    "billing.payment_failed",
    "billing.refund_confirmed",
    "billing.balance_updated",
})

PATIENT_LAB_EVENTS = frozenset({
    "laboratory.order_created",
    "laboratory.order_updated",
    "laboratory.report_released",
    "laboratory.report_amended",
})


def _is_event_allowed_for_subscriber(
    sub: _Subscriber,
    event_name: str,
    *,
    appointment_id: UUID | None = None,
) -> bool:
    if sub.audience == "public":
        return event_name == "queue.updated"
    if sub.audience == "patient":
        if event_name == "queue.updated":
            return True
        if (
            event_name in {"tracking.updated", "pharmacy.ready", "pharmacy.dispensed", "pharmacy.partially_dispensed"}
            or event_name in PATIENT_BILLING_EVENTS
            or event_name in PATIENT_LAB_EVENTS
        ):
            return sub.appointment_id is not None and appointment_id is not None and sub.appointment_id == appointment_id
        return False
    if sub.audience == "doctor":
        return event_name == "queue.updated" or event_name.startswith(("clinical.", "prescription.", "pharmacy.", "laboratory."))
    if sub.audience == "receptionist":
        return (
            event_name == "queue.updated"
            or event_name.startswith(("appointment.", "tracking."))
            or event_name in {"billing.charge_created", "billing.invoice_issued", "billing.payment_confirmed", "billing.balance_updated"}
        )
    if sub.audience in {"laboratory_staff", "laboratory_reviewer", "laboratory_manager"}:
        return event_name == "queue.updated" or event_name.startswith("laboratory.")
    if sub.audience == "pharmacist":
        return (
            event_name == "queue.updated"
            or event_name.startswith(("pharmacy.", "prescription."))
            or event_name in PHARMACIST_INVENTORY_EVENTS
            or event_name in {"billing.charge_created", "billing.invoice_issued", "billing.payment_confirmed"}
        )
    if sub.audience == "inventory_manager":
        return event_name.startswith(("inventory.", "pharmacy."))
    if sub.audience in {"cashier", "billing_manager", "accountant"}:
        return event_name == "queue.updated" or event_name.startswith("billing.") or event_name == "laboratory.billing_updated"
    if sub.audience in {"hospital_admin", "hospital_owner", "read_only_analyst"}:
        return event_name == "queue.updated" or event_name.startswith(("inventory.", "pharmacy.", "appointment.", "prescription.", "billing.", "laboratory.", "admin."))
    if sub.audience in {"operations_manager", "department_head", "hr_manager", "auditor"}:
        return event_name == "queue.updated" or event_name.startswith(("inventory.", "pharmacy.", "appointment.", "laboratory.", "admin."))
    return False


class QueueConnectionManager:
    """Manages active WebSocket subscribers and cross-instance PostgreSQL LISTEN/NOTIFY sync."""

    def __init__(self) -> None:
        self._connections: dict[UUID, set[_Subscriber]] = defaultdict(set)
        self._lock = Lock()
        self._seq = 0
        self._worker_epoch = uuid4().hex[:8]
        self._pg_dsn: str | None = None
        self._listener_thread: Thread | None = None
        self._listener_active = False
        self._stop_thread_event: ThreadEvent | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def configure_postgres_sync(self, database_url: str | None) -> None:
        if not database_url or "sqlite" in database_url.lower():
            self._pg_dsn = None
            return
        dsn = database_url.replace("postgresql+psycopg://", "postgresql://").replace(
            "postgres+psycopg://", "postgresql://"
        )
        self._pg_dsn = dsn

    async def start_listener(self) -> None:
        if not self._pg_dsn or self._listener_thread is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._stop_thread_event = ThreadEvent()
        self._listener_thread = Thread(target=self._pg_listen_thread, daemon=True)
        self._listener_thread.start()

    async def stop_listener(self) -> None:
        if self._stop_thread_event is not None:
            self._stop_thread_event.set()
        if self._listener_thread is not None:
            self._listener_thread.join(timeout=2.0)
            self._listener_thread = None
        self._listener_active = False

    def _pg_listen_thread(self) -> None:
        import psycopg

        backoff = 1.0
        while self._stop_thread_event is not None and not self._stop_thread_event.is_set():
            try:
                assert self._pg_dsn is not None
                with psycopg.connect(self._pg_dsn, autocommit=True) as conn:
                    conn.execute(f"LISTEN {PG_QUEUE_CHANNEL}")
                    self._listener_active = True
                    backoff = 1.0
                    while not self._stop_thread_event.is_set():
                        for notify in conn.notifies(timeout=0.5):
                            if self._stop_thread_event.is_set():
                                break
                            try:
                                envelope = json.loads(notify.payload)
                                hosp = UUID(envelope["hospital_id"])
                                doc = UUID(envelope["doctor_id"]) if envelope.get("doctor_id") else None
                                appt = UUID(envelope["appointment_id"]) if envelope.get("appointment_id") else None
                                payload = envelope["payload"]
                                if self._loop is not None and not self._loop.is_closed():
                                    asyncio.run_coroutine_threadsafe(
                                        self._dispatch_local(hosp, payload, doctor_id=doc, appointment_id=appt),
                                        self._loop,
                                    )
                            except Exception:
                                logger.warning("Malformed PG queue notification payload ignored")
            except Exception as exc:
                self._listener_active = False
                if self._stop_thread_event is not None and self._stop_thread_event.is_set():
                    break
                logger.warning("PG LISTEN/NOTIFY disconnected (%s); retrying in %.1fs", type(exc).__name__, backoff)
                self._stop_thread_event.wait(backoff)
                backoff = min(15.0, backoff * 2.0)

    async def connect(
        self,
        hospital_id: UUID,
        websocket: WebSocket,
        *,
        doctor_id: UUID | None = None,
        appointment_id: UUID | None = None,
        audience: str = "public",
        staff_user_id: UUID | None = None,
        role: str | None = None,
    ) -> _Subscriber:
        await websocket.accept()
        sub = _Subscriber(
            websocket=websocket,
            doctor_id=doctor_id,
            appointment_id=appointment_id,
            audience=audience,
            staff_user_id=staff_user_id,
            role=role,
        )
        with self._lock:
            self._connections[hospital_id].add(sub)
        return sub

    def disconnect(self, hospital_id: UUID, websocket: WebSocket) -> None:
        with self._lock:
            subs = self._connections.get(hospital_id)
            if subs is not None:
                to_remove = [s for s in subs if s.websocket is websocket]
                for s in to_remove:
                    subs.discard(s)
                if not subs:
                    self._connections.pop(hospital_id, None)

    async def _dispatch_local(
        self,
        hospital_id: UUID,
        payload: dict[str, object],
        *,
        doctor_id: UUID | None = None,
        appointment_id: UUID | None = None,
    ) -> None:
        with self._lock:
            self._seq += 1
            seq = self._seq
            targets = list(self._connections.get(hospital_id, ()))

        enriched = {
            **payload,
            "event_id": str(uuid4()),
            "worker_epoch": self._worker_epoch,
            "seq": seq,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        event_name = str(payload.get("event") or "")
        stale: list[WebSocket] = []
        for sub in targets:
            if not _is_event_allowed_for_subscriber(sub, event_name, appointment_id=appointment_id):
                continue
            if sub.appointment_id is not None and appointment_id is not None and sub.appointment_id != appointment_id:
                continue
            if sub.doctor_id is not None and doctor_id is not None and sub.doctor_id != doctor_id:
                continue
            try:
                await sub.websocket.send_json(enriched)
            except Exception:
                stale.append(sub.websocket)
        for ws in stale:
            self.disconnect(hospital_id, ws)

    async def broadcast(
        self,
        hospital_id: UUID,
        payload: dict[str, object],
        *,
        doctor_id: UUID | None = None,
        appointment_id: UUID | None = None,
    ) -> None:
        if self._pg_dsn:
            try:
                import psycopg

                envelope = json.dumps(
                    {
                        "hospital_id": str(hospital_id),
                        "doctor_id": str(doctor_id) if doctor_id else None,
                        "appointment_id": str(appointment_id) if appointment_id else None,
                        "payload": payload,
                    }
                )

                def _send_notify() -> None:
                    assert self._pg_dsn is not None
                    with psycopg.connect(self._pg_dsn, autocommit=True) as conn:
                        conn.execute(f"SELECT pg_notify('{PG_QUEUE_CHANNEL}', %s)", (envelope,))

                await asyncio.to_thread(_send_notify)
                if self._listener_active:
                    return
            except Exception as exc:
                logger.warning("PG NOTIFY failed (%s); falling back to local dispatch", type(exc).__name__)

        await self._dispatch_local(hospital_id, payload, doctor_id=doctor_id, appointment_id=appointment_id)

    def broadcast_sync(
        self,
        hospital_id: UUID,
        payload: dict[str, object],
        *,
        doctor_id: UUID | None = None,
        appointment_id: UUID | None = None,
    ) -> None:
        """Synchronous post-commit event publisher safe from FastAPI worker threads."""
        if self._pg_dsn:
            try:
                import psycopg

                envelope = json.dumps(
                    {
                        "hospital_id": str(hospital_id),
                        "doctor_id": str(doctor_id) if doctor_id else None,
                        "appointment_id": str(appointment_id) if appointment_id else None,
                        "payload": payload,
                    }
                )
                with psycopg.connect(self._pg_dsn, autocommit=True) as conn:
                    conn.execute(f"SELECT pg_notify('{PG_QUEUE_CHANNEL}', %s)", (envelope,))
                if self._listener_active:
                    return
            except Exception as exc:
                logger.warning("PG sync NOTIFY failed (%s); falling back to loop dispatch", type(exc).__name__)

        if self._loop is not None and not self._loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(
                    self._dispatch_local(hospital_id, payload, doctor_id=doctor_id, appointment_id=appointment_id),
                    self._loop,
                )
            except Exception as exc:
                logger.warning("Sync WS dispatch failed (%s)", type(exc).__name__)


queue_ws_manager = QueueConnectionManager()
