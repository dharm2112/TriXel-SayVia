"""Doctor room & location workflow node delegating to doctor_location service."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.ai.state import VoiceGraphState
from app.services.doctor_location import handle_doctor_location_query


async def doctor_location_node(state: VoiceGraphState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable") or {}
    db = cfg["db"]
    settings = cfg["settings"]

    handled = handle_doctor_location_query(
        db,
        settings=settings,
        text=state["text"],
        language=state["language"],
        booking_state=state.get("booking_state"),
    )
    if handled is None:
        return {"handled": False}

    result, updated_booking_state = handled
    return {
        "handled": True,
        "result": result,
        "updated_booking_state": updated_booking_state,
    }
