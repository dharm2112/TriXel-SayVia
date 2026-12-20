"""LangChain prompt templates for VoiceCare."""

from app.ai.prompts.intent import INTENT_PROMPT
from app.ai.prompts.response import RESPONSE_PROMPT
from app.ai.prompts.system import (
    DECISION_PROMPT,
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_WITH_SCHEMA,
    build_system_prompt_with_schema,
)

__all__ = [
    "DECISION_PROMPT",
    "INTENT_PROMPT",
    "RESPONSE_PROMPT",
    "SYSTEM_PROMPT",
    "SYSTEM_PROMPT_WITH_SCHEMA",
    "build_system_prompt_with_schema",
]
