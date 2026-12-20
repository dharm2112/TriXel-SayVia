"""Compatibility facade delegating voice turn orchestration to the LangGraph workflow."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.ai.graph import run_voice_turn_graph
from app.ai.nodes.fallback import build_deterministic_result as _deterministic_result
from app.ai.nodes.safety import (
    emergency_result as _emergency_result,
    medical_advice_result as _medical_advice_result,
    unsupported_transaction_result as _unsupported_transaction_result,
)
from app.ai.nodes.validation import (
    rag_source_references as _rag_source_references,
    ungrounded_clarification_result as _ungrounded_clarification_result,
)
from app.ai.providers import LLMProvider
from app.ai.schemas import DISABLED_VOICE_ACTIONS
from app.config import Settings
from app.schemas import AssistantLanguage, AssistantTurnResult


async def orchestrate_voice_turn(
    *,
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    history: list[dict[str, str]],
    llm_provider: LLMProvider | None = None,
) -> AssistantTurnResult:
    result, _ = await run_voice_turn_graph(
        text=text,
        language=language,
        db=db,
        settings=settings,
        history=history,
        llm_provider=llm_provider,
        booking_state=None,
        has_voice_session=False,
    )
    return result


__all__ = [
    "DISABLED_VOICE_ACTIONS",
    "_deterministic_result",
    "_emergency_result",
    "_medical_advice_result",
    "_rag_source_references",
    "_ungrounded_clarification_result",
    "_unsupported_transaction_result",
    "orchestrate_voice_turn",
]
