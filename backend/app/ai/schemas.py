"""Structured output schemas and permission validators for the AI layer."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas import (
    ActionClass,
    ActionName,
    ActionProposal,
    AssistantDecision,
    AssistantLanguage,
    AssistantTurnResult,
    ExecutionStatus,
    Intent,
    LookupPlan,
    RetrievalPlan,
    SafetyFlag,
    SourceReference,
)

DISABLED_VOICE_ACTIONS = frozenset(
    {
        ActionName.REGISTER_PATIENT,
        ActionName.LOOK_UP_APPOINTMENT,
        ActionName.BOOK_APPOINTMENT,
    }
)

ALLOWED_READ_ONLY_ACTIONS = frozenset(
    {
        ActionName.NONE,
        ActionName.GET_HOSPITAL_INFO,
        ActionName.LIST_DEPARTMENTS,
        ActionName.LIST_DOCTORS,
        ActionName.FIND_CONFIGURED_ROUTE,
    }
)


class IntentClassification(BaseModel):
    """Lightweight structured classification for conditional graph routing."""

    model_config = ConfigDict(extra="forbid", strict=True)

    intent: Intent
    requires_retrieval: bool = False
    requires_database_lookup: bool = False
    clarification_needed: bool = False
    missing_information: list[str] = Field(default_factory=list, max_length=8)


def validate_decision_permissions(decision: AssistantDecision) -> tuple[bool, str | None]:
    """Validate that an LLM-generated AssistantDecision respects backend permissions."""
    if decision.proposed_action.name in DISABLED_VOICE_ACTIONS:
        return False, f"Action '{decision.proposed_action.name.value}' is disabled in general voice orchestration."
    if decision.action_class == ActionClass.TRANSACTION:
        return False, "Transaction action_class cannot be proposed directly by the LLM."
    if decision.confirmation_required:
        return False, "Confirmation-gated transactions are handled only by the dedicated booking workflow."
    return True, None


__all__ = [
    "ALLOWED_READ_ONLY_ACTIONS",
    "ActionClass",
    "ActionName",
    "ActionProposal",
    "AssistantDecision",
    "AssistantLanguage",
    "AssistantTurnResult",
    "DISABLED_VOICE_ACTIONS",
    "ExecutionStatus",
    "Intent",
    "IntentClassification",
    "LookupPlan",
    "RetrievalPlan",
    "SafetyFlag",
    "SourceReference",
    "validate_decision_permissions",
]
