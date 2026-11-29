from collections import defaultdict
from threading import Lock
from uuid import UUID

from fastapi import WebSocket


class QueueConnectionManager:
    """Manages active WebSocket subscribers grouped by hospital_id."""

    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = Lock()

    async def connect(self, hospital_id: UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        with self._lock:
            self._connections[hospital_id].add(websocket)

    def disconnect(self, hospital_id: UUID, websocket: WebSocket) -> None:
        with self._lock:
            sockets = self._connections.get(hospital_id)
            if sockets is not None:
                sockets.discard(websocket)
                if not sockets:
                    self._connections.pop(hospital_id, None)

    async def broadcast(self, hospital_id: UUID, payload: dict[str, object]) -> None:
        with self._lock:
            targets = list(self._connections.get(hospital_id, ()))
        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(hospital_id, ws)


queue_ws_manager = QueueConnectionManager()
