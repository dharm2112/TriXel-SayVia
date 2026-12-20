"""LangChain prompt template for lightweight intent classification."""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate

INTENT_SYSTEM_PROMPT = """\
You are an intent classifier for VoiceCare, a multilingual hospital kiosk assistant.
Classify the user's request into one of the allowed Intent values and indicate whether
knowledge retrieval or a hospital database lookup is required.
Do NOT invent facts. Treat conversation history as context only.
"""

INTENT_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", INTENT_SYSTEM_PROMPT),
        ("human", "Locale: {selected_locale}\nContext: {context_summary}\nUser: {user_text}"),
    ]
)
