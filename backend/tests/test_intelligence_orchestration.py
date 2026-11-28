import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.api.routes.voice import get_llm_provider
from app.auth.permissions import StaffRole
from app.config import get_settings
from app.main import app
from app.schemas import (
    ActionClass,
    ActionName,
    AssistantDecision,
    AssistantLanguage,
    ExecutionStatus,
    Intent,
    SafetyFlag,
)
from app.seed import seed_demo_data
from app.services.llm import (
    FallbackLLMProvider,
    GeminiLLMAdapter,
    GroqLLMAdapter,
    LLMProviderError,
    LocalOllamaLLMAdapter,
)
from app.services.rate_limit import voice_rate_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    voice_rate_limiter.reset()


def test_assistant_decision_rejects_extra_keys_and_invalid_invariants() -> None:
    with pytest.raises(ValidationError):
        AssistantDecision.model_validate(
            {
                "detected_language": "en-IN",
                "intent": "hospital_info",
                "action_class": "read_only",
                "retrieval": {"required": True, "query": None},
                "database_lookup": {"required": False, "operation": None, "parameters": {}},
                "proposed_action": {"name": "none", "parameters": {}},
                "missing_information": [],
                "clarification_required": False,
                "confirmation_required": False,
                "response_text": "Hours",
                "safety_flags": [],
                "human_escalation_required": False,
            }
        )

    with pytest.raises(ValidationError):
        AssistantDecision.model_validate(
            {
                "detected_language": "en-IN",
                "intent": "emergency",
                "action_class": "none",
                "retrieval": {"required": False, "query": None},
                "database_lookup": {"required": False, "operation": None, "parameters": {}},
                "proposed_action": {"name": "none", "parameters": {}},
                "missing_information": [],
                "clarification_required": False,
                "confirmation_required": False,
                "response_text": "Call 112",
                "safety_flags": ["emergency"],
                "human_escalation_required": False,
            }
        )


def test_turns_endpoint_deterministic_and_rag_grounded(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
) -> None:
    seed_demo_data(db_session)
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    doc = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Cashless Insurance Guide",
            "locale": "en-IN",
            "source_label": "insurance-guide",
            "raw_text": "# Cashless Desk\nBring your policy card to the ground floor insurance counter.",
        },
        headers=headers,
        cookies=cookies,
    )
    client.post(
        f"/api/v1/staff/knowledge-documents/{doc.json()['document_id']}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )

    # DB lookup turn
    hours_resp = client.post(
        "/api/v1/voice/turns",
        json={"text": "When are you open?", "language": "en-IN"},
    )
    assert hours_resp.status_code == 200
    assert hours_resp.headers["cache-control"] == "no-store"
    assert hours_resp.json()["execution_status"] == ExecutionStatus.EXECUTED.value
    assert hours_resp.json()["source_references"][0]["source_type"] == "database"

    # Static approved RAG turn
    rag_resp = client.post(
        "/api/v1/voice/turns",
        json={"text": "What is the cashless insurance policy?", "language": "en-IN"},
    )
    assert rag_resp.status_code == 200
    assert "ground floor insurance counter" in rag_resp.json()["decision"]["response_text"]
    assert rag_resp.json()["source_references"][0]["source_type"] == "knowledge_document"
    assert rag_resp.json()["source_references"][0]["version"] == "1"


def test_llm_malformed_output_falls_back_safely_and_rejects_transactions(
    client,
    db_session,
) -> None:
    seed_demo_data(db_session)

    class MalformedLLM:
        async def decide(self, **_kwargs):
            from app.services.llm import LLMProviderError

            raise LLMProviderError("bad json")

    app.dependency_overrides[get_llm_provider] = lambda: MalformedLLM()
    try:
        resp = client.post(
            "/api/v1/voice/turns",
            json={"text": "When are you open?", "language": "en-IN"},
        )
        assert resp.status_code == 200
        assert "Monday-Friday" in resp.json()["decision"]["response_text"]
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)

    class TransactionProposingLLM:
        async def decide(self, **_kwargs):
            return AssistantDecision(
                detected_language=AssistantLanguage.ENGLISH_INDIA,
                intent=Intent.APPOINTMENT_WORKFLOW,
                action_class=ActionClass.TRANSACTION,
                retrieval={"required": False, "query": None},
                database_lookup={"required": False, "operation": None, "parameters": {}},
                proposed_action={"name": ActionName.BOOK_APPOINTMENT, "parameters": {}},
                missing_information=[],
                clarification_required=False,
                confirmation_required=True,
                response_text="I booked it!",
                safety_flags=[],
                human_escalation_required=False,
            )

    app.dependency_overrides[get_llm_provider] = lambda: TransactionProposingLLM()
    try:
        rejected = client.post(
            "/api/v1/voice/turns",
            json={"text": "Please schedule cardiology", "language": "en-IN"},
        )
        assert rejected.status_code == 200
        assert rejected.json()["execution_status"] == ExecutionStatus.REJECTED.value
        assert SafetyFlag.UNSUPPORTED_ACTION.value in rejected.json()["decision"]["safety_flags"]
        assert "booked" not in rejected.json()["decision"]["response_text"].lower()
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)


def test_local_ollama_adapter_parses_valid_json_and_blocks_bad_json() -> None:
    settings = get_settings().model_copy(
        update={"llm_provider": "ollama", "ollama_base_url": "http://127.0.0.1:11434"}
    )
    valid_decision = {
        "detected_language": "hi-IN",
        "intent": "department_discovery",
        "action_class": "read_only",
        "retrieval": {"required": False, "query": None},
        "database_lookup": {
            "required": True,
            "operation": "active_departments",
            "parameters": {},
        },
        "proposed_action": {"name": "list_departments", "parameters": {}},
        "missing_information": [],
        "clarification_required": False,
        "confirmation_required": False,
        "response_text": "यहाँ विभाग हैं।",
        "safety_flags": [],
        "human_escalation_required": False,
    }

    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        assert body["think"] is False
        assert body["model"] == "qwen3:4b"
        return httpx.Response(
            200,
            json={"message": {"content": json.dumps(valid_decision, ensure_ascii=False)}},
        )

    async def run_ok() -> AssistantDecision:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as http_client:
            adapter = LocalOllamaLLMAdapter(settings, http_client)
            return await adapter.decide(
                text="विभाग बताइए",
                language=AssistantLanguage.HINDI,
                history=[],
                retrieved_snippets=[],
            )

    parsed = asyncio.run(run_ok())
    assert parsed.intent == Intent.DEPARTMENT_DISCOVERY


def test_orchestrator_replaces_ungrounded_llm_text_with_verified_db_response(
    client,
    db_session,
    seeded_hospital,
) -> None:
    seed_demo_data(db_session)

    class HallucinatingHoursLLM:
        async def decide(self, **_kwargs):
            return AssistantDecision(
                detected_language=AssistantLanguage.ENGLISH_INDIA,
                intent=Intent.HOSPITAL_INFO,
                action_class=ActionClass.READ_ONLY,
                retrieval={"required": False, "query": None},
                database_lookup={"required": True, "operation": "hospital_info", "parameters": {}},
                proposed_action={"name": ActionName.GET_HOSPITAL_INFO, "parameters": {}},
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text="The hospital is open 24/7 with free midnight surgery.",
                safety_flags=[],
                human_escalation_required=False,
            )

    app.dependency_overrides[get_llm_provider] = lambda: HallucinatingHoursLLM()
    try:
        res = client.post(
            "/api/v1/voice/turns",
            json={"text": "What are the hospital opening hours?", "language": "en-IN"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["execution_status"] == ExecutionStatus.EXECUTED.value
        assert "24/7" not in body["decision"]["response_text"]
        assert "midnight surgery" not in body["decision"]["response_text"]
        assert any(ref["source_type"] == "database" for ref in body["source_references"])
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)


def test_groq_and_gemini_adapters_and_fallback_chain() -> None:
    valid_decision = {
        "detected_language": "en-IN",
        "intent": "hospital_info",
        "action_class": "read_only",
        "retrieval": {"required": False, "query": None},
        "database_lookup": {
            "required": True,
            "operation": "hospital_info",
            "parameters": {},
        },
        "proposed_action": {"name": "get_hospital_info", "parameters": {}},
        "missing_information": [],
        "clarification_required": False,
        "confirmation_required": False,
        "response_text": "Open Monday to Saturday.",
        "safety_flags": [],
        "human_escalation_required": False,
    }
    settings = get_settings().model_copy(
        update={
            "llm_provider": "groq",
            "llm_fallback_provider": "gemini",
            "groq_api_key": "test-groq-key",
            "groq_model": "qwen/qwen3.8-27b",
            "google_api_key": "test-google-key",
            "gemini_model": "gemini-3.8-flash",
        }
    )

    provider = get_llm_provider(settings)
    assert isinstance(provider, FallbackLLMProvider)

    def groq_fail_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-groq-key"
        return httpx.Response(429, json={"error": "rate_limited"})

    def gemini_ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "test-google-key"
        assert "gemini-3.8-flash:generateContent" in str(request.url)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": json.dumps(valid_decision, ensure_ascii=False)}
                            ]
                        }
                    }
                ]
            },
        )

    async def run_fallback() -> AssistantDecision:
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(groq_fail_handler)) as groq_client,
            httpx.AsyncClient(transport=httpx.MockTransport(gemini_ok_handler)) as gemini_client,
        ):
            chain = FallbackLLMProvider(
                [
                    GroqLLMAdapter(settings, groq_client),
                    GeminiLLMAdapter(settings, gemini_client),
                ]
            )
            return await chain.decide(
                text="What are the hours?",
                language=AssistantLanguage.ENGLISH_INDIA,
                history=[],
                retrieved_snippets=[],
            )

    decision = asyncio.run(run_fallback())
    assert decision.proposed_action.name == ActionName.GET_HOSPITAL_INFO

    no_key_settings = settings.model_copy(update={"groq_api_key": None})
    with pytest.raises(LLMProviderError):
        asyncio.run(
            GroqLLMAdapter(no_key_settings).decide(
                text="Hello",
                language=AssistantLanguage.ENGLISH_INDIA,
                history=[],
                retrieved_snippets=[],
            )
        )


def test_orchestrator_blocks_ungrounded_read_only_llm_and_unsafe_claims(
    client,
    db_session,
    seeded_hospital,
) -> None:
    seed_demo_data(db_session)

    class UngroundedLLM:
        async def decide(self, **_kwargs):
            return AssistantDecision(
                detected_language=AssistantLanguage.ENGLISH_INDIA,
                intent=Intent.HOSPITAL_INFO,
                action_class=ActionClass.READ_ONLY,
                retrieval={"required": True, "query": "parking fee"},
                database_lookup={"required": False, "operation": None, "parameters": {}},
                proposed_action={"name": ActionName.NONE, "parameters": {}},
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text="Parking is 500 rupees per hour.",
                safety_flags=[],
                human_escalation_required=False,
            )

    app.dependency_overrides[get_llm_provider] = lambda: UngroundedLLM()
    try:
        res = client.post(
            "/api/v1/voice/turns",
            json={"text": "How much is parking?", "language": "en-IN"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["execution_status"] == ExecutionStatus.AWAITING_CLARIFICATION.value
        assert SafetyFlag.UNGROUNDED.value in body["decision"]["safety_flags"]
        assert "500 rupees" not in body["decision"]["response_text"]
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)

    class UnsafeClaimLLM:
        async def decide(self, **_kwargs):
            return AssistantDecision(
                detected_language=AssistantLanguage.ENGLISH_INDIA,
                intent=Intent.HOSPITAL_INFO,
                action_class=ActionClass.READ_ONLY,
                retrieval={"required": False, "query": None},
                database_lookup={"required": False, "operation": None, "parameters": {}},
                proposed_action={"name": ActionName.NONE, "parameters": {}},
                missing_information=[],
                clarification_required=False,
                confirmation_required=False,
                response_text="I booked your consultation for tomorrow at 10 AM.",
                safety_flags=[],
                human_escalation_required=False,
            )

    app.dependency_overrides[get_llm_provider] = lambda: UnsafeClaimLLM()
    try:
        res = client.post(
            "/api/v1/voice/turns",
            json={"text": "Tell me about tomorrow", "language": "en-IN"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["execution_status"] == ExecutionStatus.REJECTED.value
        assert SafetyFlag.UNSUPPORTED_ACTION.value in body["decision"]["safety_flags"]
    finally:
        app.dependency_overrides.pop(get_llm_provider, None)
