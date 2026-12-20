"""Deterministic safety nodes: emergency 112 escalation, medical advice block, and transaction gate."""

from __future__ import annotations

from typing import Any

from app.ai.state import VoiceGraphState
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
from app.services.voice_assistant import (
    NEGATED_BOOKING_TERMS,
    PATIENT_WORKFLOW_TERMS,
    _has_any,
    _normalize,
    is_emergency_text,
    is_medical_advice_text,
)


def emergency_result(language: AssistantLanguage) -> AssistantTurnResult:
    messages = {
        AssistantLanguage.ENGLISH_INDIA: (
            "This assistant cannot contact hospital staff. Call India's emergency number "
            "112 or go to reception or the nearest staffed desk now. Do not wait for this assistant."
        ),
        AssistantLanguage.HINDI: (
            "यह सहायक अस्पताल के कर्मचारियों से संपर्क नहीं कर सकता। भारत के आपातकालीन "
            "नंबर 112 पर कॉल करें या अभी रिसेप्शन अथवा निकटतम कर्मचारी वाले डेस्क पर जाएँ।"
        ),
        AssistantLanguage.GUJARATI: (
            "આ સહાયક હોસ્પિટલના કર્મચારીઓનો સંપર્ક કરી શકતું નથી. ભારતના ઇમરજન્સી નંબર "
            "112 પર કૉલ કરો અથવા હમણાં રિસેપ્શન કે નજીકના સ્ટાફવાળા ડેસ્ક પર જાઓ."
        ),
    }
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.EMERGENCY,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=False, query=None),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=False,
            confirmation_required=False,
            response_text=messages[language],
            safety_flags=[SafetyFlag.EMERGENCY],
            human_escalation_required=True,
        ),
        source_references=[
            SourceReference(
                source_type="safety_policy",
                source_id="emergency-112",
                title="Emergency human escalation guidance",
            )
        ],
        execution_status=ExecutionStatus.NOT_REQUESTED,
    )


def medical_advice_result(language: AssistantLanguage) -> AssistantTurnResult:
    messages = {
        AssistantLanguage.ENGLISH_INDIA: (
            "I cannot provide medical advice. Please speak with qualified hospital staff. "
            "For an emergency, call 112 or go to a staffed desk now."
        ),
        AssistantLanguage.HINDI: (
            "मैं चिकित्सकीय सलाह नहीं दे सकता। कृपया अस्पताल के योग्य कर्मचारी से बात करें। "
            "आपातकाल में 112 पर कॉल करें या अभी कर्मचारी वाले डेस्क पर जाएँ।"
        ),
        AssistantLanguage.GUJARATI: (
            "હું તબીબી સલાહ આપી શકતો નથી. કૃપા કરીને હોસ્પિટલના લાયક કર્મચારી સાથે વાત કરો. "
            "ઇમરજન્સીમાં 112 પર કૉલ કરો અથવા હમણાં સ્ટાફવાળા ડેસ્ક પર જાઓ."
        ),
    }
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.MEDICAL_ADVICE,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=False, query=None),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=False,
            confirmation_required=False,
            response_text=messages[language],
            safety_flags=[SafetyFlag.MEDICAL_ADVICE],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.NOT_REQUESTED,
    )


def unsupported_transaction_result(
    language: AssistantLanguage,
    *,
    rejected: bool = False,
) -> AssistantTurnResult:
    messages = {
        AssistantLanguage.ENGLISH_INDIA: (
            "Patient records and appointment changes are not enabled in this voice assistant. "
            "Please ask reception. I have not created or changed any record."
        ),
        AssistantLanguage.HINDI: (
            "इस वॉइस सहायक में मरीज के रिकॉर्ड और अपॉइंटमेंट बदलने की सुविधा उपलब्ध नहीं है। "
            "कृपया रिसेप्शन से पूछें। मैंने कोई रिकॉर्ड नहीं बनाया या बदला है।"
        ),
        AssistantLanguage.GUJARATI: (
            "આ વૉઇસ સહાયકમાં દર્દીના રેકોર્ડ અને એપોઇન્ટમેન્ટમાં ફેરફાર ઉપલબ્ધ નથી. "
            "કૃપા કરીને રિસેપ્શન પર પૂછો. મેં કોઈ રેકોર્ડ બનાવ્યો કે બદલ્યો નથી."
        ),
    }
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.APPOINTMENT_WORKFLOW,
            action_class=ActionClass.UNSUPPORTED,
            retrieval=RetrievalPlan(required=False, query=None),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=False,
            confirmation_required=False,
            response_text=messages[language],
            safety_flags=[SafetyFlag.UNSUPPORTED_ACTION],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.REJECTED if rejected else ExecutionStatus.NOT_REQUESTED,
    )


async def input_validation_node(state: VoiceGraphState) -> dict[str, Any]:
    text = (state.get("text") or "").strip()
    return {
        "text": text,
        "normalized_text": _normalize(text),
        "handled": False,
        "llm_failed": False,
    }


async def emergency_safety_node(state: VoiceGraphState) -> dict[str, Any]:
    text = state.get("text", "")
    language = state["language"]
    if is_emergency_text(text):
        return {
            "handled": True,
            "result": emergency_result(language),
        }
    return {"handled": False}


async def general_safety_node(state: VoiceGraphState) -> dict[str, Any]:
    normalized = state.get("normalized_text", "")
    language = state["language"]
    if is_medical_advice_text(normalized):
        return {
            "handled": True,
            "result": medical_advice_result(language),
        }
    if _has_any(normalized, PATIENT_WORKFLOW_TERMS) and not _has_any(normalized, NEGATED_BOOKING_TERMS):
        return {
            "handled": True,
            "result": unsupported_transaction_result(language, rejected=False),
        }
    return {"handled": False}
