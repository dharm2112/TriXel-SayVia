"""Booking and queue workflow node delegating to voice_booking service."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.ai.state import VoiceGraphState
from app.services.voice_booking import handle_voice_booking_or_queue_turn


async def booking_queue_node(state: VoiceGraphState, config: RunnableConfig) -> dict[str, Any]:
    if not state.get("has_voice_session"):
        return {"handled": False}

    cfg = config.get("configurable") or {}
    db = cfg["db"]
    settings = cfg["settings"]

    handled = await handle_voice_booking_or_queue_turn(
        text=state["text"],
        language=state["language"],
        db=db,
        settings=settings,
        current_state=state.get("booking_state"),
        voice_session_id=state.get("voice_session_id"),
    )
    if handled is None:
        return {"handled": False}

    result, updated_booking_state = handled
    return {
        "handled": True,
        "result": result,
        "updated_booking_state": updated_booking_state,
    }
