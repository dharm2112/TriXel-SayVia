"""System prompt and LangChain ChatPromptTemplate for structured AssistantDecision."""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate

from app.services.prompt import (
    SYSTEM_PROMPT,
    SYSTEM_PROMPT_WITH_SCHEMA,
    build_system_prompt_with_schema,
)

# Escape curly braces in the static system prompt so ChatPromptTemplate treats them literally.
_ESCAPED_SYSTEM_PROMPT = SYSTEM_PROMPT.replace("{", "{{").replace("}", "}}")

DECISION_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", _ESCAPED_SYSTEM_PROMPT),
        ("human", "{user_payload}"),
    ]
)

__all__ = [
    "DECISION_PROMPT",
    "SYSTEM_PROMPT",
    "SYSTEM_PROMPT_WITH_SCHEMA",
    "build_system_prompt_with_schema",
]
