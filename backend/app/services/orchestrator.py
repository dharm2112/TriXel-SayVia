from uuid import UUID

from sqlalchemy.orm import Session

from app.config import Settings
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
from app.services.knowledge import RetrievedChunk, retrieve_approved_chunks
from app.services.llm import LLMProvider, LLMProviderError
from app.services.question_engine import (
    ConversationContext,
    build_contextual_query,
    extract_conversation_context,
    next_clarifying_question,
)
from app.services.voice_assistant import (
    PATIENT_WORKFLOW_TERMS,
    _has_any,
    _normalize,
    is_emergency_text,
    is_medical_advice_text,
    respond_to_turn,
)

DISABLED_VOICE_ACTIONS = frozenset(
    {
        ActionName.REGISTER_PATIENT,
        ActionName.LOOK_UP_APPOINTMENT,
        ActionName.BOOK_APPOINTMENT,
    }
)

_ACTION_TO_INTENT: dict[ActionName, Intent] = {
    ActionName.GET_HOSPITAL_INFO: Intent.HOSPITAL_INFO,
    ActionName.LIST_DEPARTMENTS: Intent.DEPARTMENT_DISCOVERY,
    ActionName.LIST_DOCTORS: Intent.DOCTOR_DISCOVERY,
    ActionName.FIND_CONFIGURED_ROUTE: Intent.NAVIGATION,
}

_SOURCE_TO_ACTION: dict[str, tuple[Intent, ActionName, str]] = {
    "hospital-info": (Intent.HOSPITAL_INFO, ActionName.GET_HOSPITAL_INFO, "hospital_info"),
    "departments": (Intent.DEPARTMENT_DISCOVERY, ActionName.LIST_DEPARTMENTS, "active_departments"),
    "doctors": (Intent.DOCTOR_DISCOVERY, ActionName.LIST_DOCTORS, "active_doctors"),
    "navigation": (Intent.NAVIGATION, ActionName.FIND_CONFIGURED_ROUTE, "configured_route"),
}


def _emergency_result(language: AssistantLanguage) -> AssistantTurnResult:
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


def _medical_advice_result(language: AssistantLanguage) -> AssistantTurnResult:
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


def _unsupported_transaction_result(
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


_UNSAFE_CLAIM_PHRASES = (
    "i booked",
    "appointment is booked",
    "appointment is confirmed",
    "registered you",
    "patient has been registered",
    "staff have been notified",
    "notified hospital staff",
    "dispatched an ambulance",
)


def _ungrounded_clarification_result(language: AssistantLanguage) -> AssistantTurnResult:
    messages = {
        AssistantLanguage.ENGLISH_INDIA: (
            "I do not have verified hospital records matching that question. "
            "Please ask reception or clarify if you need hospital hours, departments, doctors, or directions."
        ),
        AssistantLanguage.HINDI: (
            "मेरे पास इस प्रश्न से संबंधित सत्यापित अस्पताल जानकारी उपलब्ध नहीं है। "
            "कृपया रिसेप्शन से पूछें या समय, विभाग, डॉक्टर अथवा दिशा के बारे में पूछें।"
        ),
        AssistantLanguage.GUJARATI: (
            "આ પ્રશ્ન માટે મારી પાસે ચકાસેલી હોસ્પિટલ માહિતી ઉપલબ્ધ નથી. "
            "કૃપા કરીને રિસેપ્શન પર પૂછો અથવા સમય, વિભાગ, ડૉક્ટર કે દિશા વિશે પૂછો."
        ),
    }
    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.UNKNOWN,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=True, query="clarification"),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=True,
            confirmation_required=False,
            response_text=messages[language],
            safety_flags=[SafetyFlag.UNGROUNDED],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
    )


def _rag_source_references(chunks: list[RetrievedChunk]) -> list[SourceReference]:
    seen: set[UUID] = set()
    refs: list[SourceReference] = []
    for chunk in chunks:
        if chunk.document_id in seen:
            continue
        seen.add(chunk.document_id)
        title = (
            f"{chunk.title} ({chunk.source_label})"
            if chunk.source_label.startswith("Website:")
            else chunk.title
        )
        refs.append(
            SourceReference(
                source_type="knowledge_document",
                source_id=str(chunk.document_id),
                title=title[:200],
                version=str(chunk.version),
            )
        )
    return refs


def _deterministic_result(
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    chunks: list[RetrievedChunk],
    conv_context: ConversationContext | None = None,
) -> AssistantTurnResult:
    det = respond_to_turn(text, language, db, settings)
    if det.source in _SOURCE_TO_ACTION:
        intent, action_name, op = _SOURCE_TO_ACTION[det.source]
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=intent,
                action_class=ActionClass.READ_ONLY,
                retrieval=RetrievalPlan(required=False, query=None),
                database_lookup=LookupPlan(required=True, operation=op, parameters={}),
                proposed_action=ActionProposal(name=action_name, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=det.text[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=[
                SourceReference(
                    source_type="database",
                    source_id=det.source,
                    title=f"Verified hospital {det.source} record",
                )
            ],
            execution_status=ExecutionStatus.EXECUTED,
        )

    if det.source == "greeting":
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=Intent.GREETING,
                action_class=ActionClass.NONE,
                retrieval=RetrievalPlan(required=False, query=None),
                database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=det.text[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=[],
            execution_status=ExecutionStatus.NOT_REQUESTED,
        )

    if chunks:
        top = chunks[0]
        prefix = f"[{top.section_anchor}] " if top.section_anchor else ""
        source_note = (
            f" (Source: {top.source_label})"
            if top.source_label.startswith("Website:")
            else ""
        )
        refs = _rag_source_references(chunks)
        if conv_context and conv_context.user_context_summary:
            refs.append(
                SourceReference(
                    source_type="user_context",
                    source_id="conversation-context",
                    title=f"User-provided context (unverified): {conv_context.user_context_summary}"[:200],
                )
            )
        return AssistantTurnResult(
            decision=AssistantDecision(
                detected_language=language,
                intent=Intent.HOSPITAL_INFO,
                action_class=ActionClass.READ_ONLY,
                retrieval=RetrievalPlan(required=True, query=text[:500]),
                database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text=f"{prefix}{top.text}{source_note}"[:1000],
                safety_flags=[],
                human_escalation_required=False,
            ),
            source_references=refs,
            execution_status=ExecutionStatus.NOT_REQUESTED,
        )

    if conv_context is not None:
        follow_up = next_clarifying_question(
            conv_context,
            language,
            has_sufficient_grounding=False,
        )
        if follow_up is not None:
            question_text, missing_fields = follow_up
            return AssistantTurnResult(
                decision=AssistantDecision(
                    detected_language=language,
                    intent=Intent.UNKNOWN,
                    action_class=ActionClass.HUMAN_HELP,
                    retrieval=RetrievalPlan(required=True, query=text[:500]),
                    database_lookup=LookupPlan(required=False, operation=None, parameters={}),
                    proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
                    missing_information=missing_fields,
                    clarification_required=True,
                    confirmation_required=False,
                    response_text=question_text[:1000],
                    safety_flags=[SafetyFlag.UNGROUNDED],
                    human_escalation_required=False,
                ),
                source_references=[],
                execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
            )

    return AssistantTurnResult(
        decision=AssistantDecision(
            detected_language=language,
            intent=Intent.UNKNOWN,
            action_class=ActionClass.HUMAN_HELP,
            retrieval=RetrievalPlan(required=True, query=text[:500]),
            database_lookup=LookupPlan(required=False, operation=None, parameters={}),
            proposed_action=ActionProposal(name=ActionName.NONE, parameters={}),
            missing_information=[],
            clarification_required=True,
            confirmation_required=False,
            response_text=det.text[:1000],
            safety_flags=[SafetyFlag.UNGROUNDED],
            human_escalation_required=True,
        ),
        source_references=[],
        execution_status=ExecutionStatus.AWAITING_CLARIFICATION,
    )


async def orchestrate_voice_turn(
    *,
    text: str,
    language: AssistantLanguage,
    db: Session,
    settings: Settings,
    history: list[dict[str, str]],
    llm_provider: LLMProvider | None = None,
) -> AssistantTurnResult:
    # 1. Deterministic safety pre-gate (runs before LLM and RAG)
    if is_emergency_text(text):
        return _emergency_result(language)

    normalized = _normalize(text)
    if is_medical_advice_text(normalized):
        return _medical_advice_result(language)
    if _has_any(normalized, PATIENT_WORKFLOW_TERMS):
        return _unsupported_transaction_result(language, rejected=False)

    # 2. Extract non-sensitive conversational context (FE-09) and enrich RAG query (FE-10)
    conv_context = extract_conversation_context(history, text)
    rag_query = build_contextual_query(text, conv_context)

    # 3. Retrieve approved hospital-scoped static & website knowledge
    chunks = retrieve_approved_chunks(
        db,
        hospital_id=settings.hospital_id,
        query=rag_query,
        locale=language,
        limit=5,
    )

    # 4. Deterministic-only mode
    if llm_provider is None:
        return _deterministic_result(text, language, db, settings, chunks, conv_context)

    # 5. Call replaceable LLM adapter with untrusted RAG snippets; fallback on any error
    snippet_payload = [
        {
            "title": c.title,
            "version": str(c.version),
            "source_label": c.source_label,
            "verification_status": "staff_approved_hospital_fact",
            "section": c.section_anchor or "",
            "score": f"{c.score:.3f}",
            "text": c.text,
        }
        for c in chunks
    ]
    try:
        decision = await llm_provider.decide(
            text=text,
            language=language,
            history=history,
            retrieved_snippets=snippet_payload,
        )
    except LLMProviderError:
        return _deterministic_result(text, language, db, settings, chunks, conv_context)

    # 5. Enforce backend capability, locale, grounding & safety boundaries over LLM output
    if SafetyFlag.EMERGENCY in decision.safety_flags or decision.intent == Intent.EMERGENCY:
        return _emergency_result(language)
    if SafetyFlag.MEDICAL_ADVICE in decision.safety_flags or decision.intent == Intent.MEDICAL_ADVICE:
        return _medical_advice_result(language)
    if (
        decision.proposed_action.name in DISABLED_VOICE_ACTIONS
        or decision.action_class == ActionClass.TRANSACTION
        or _has_any(_normalize(decision.response_text), _UNSAFE_CLAIM_PHRASES)
    ):
        return _unsupported_transaction_result(language, rejected=True)

    if decision.detected_language != language:
        decision = decision.model_copy(update={"detected_language": language})

    refs = _rag_source_references(chunks) if decision.retrieval.required and chunks else []
    exec_status = ExecutionStatus.NOT_REQUESTED
    if decision.proposed_action.name in _ACTION_TO_INTENT:
        # Execute verified read-only DB lookup via existing domain service and ground response text
        det = respond_to_turn(text, language, db, settings)
        if det.source in _SOURCE_TO_ACTION:
            decision = decision.model_copy(update={"response_text": det.text[:1000]})
            refs.append(
                SourceReference(
                    source_type="database",
                    source_id=det.source,
                    title=f"Verified hospital {det.source} record",
                )
            )
            exec_status = ExecutionStatus.EXECUTED
        else:
            exec_status = ExecutionStatus.AWAITING_CLARIFICATION
    elif (
        decision.action_class == ActionClass.READ_ONLY
        and decision.proposed_action.name == ActionName.NONE
        and not chunks
        and decision.intent not in {Intent.GREETING, Intent.HUMAN_ASSISTANCE}
    ):
        return _ungrounded_clarification_result(language)
    elif decision.clarification_required:
        exec_status = ExecutionStatus.AWAITING_CLARIFICATION

    return AssistantTurnResult(
        decision=decision,
        source_references=refs,
        execution_status=exec_status,
    )
