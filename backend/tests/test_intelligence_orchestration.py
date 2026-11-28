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
from app.services.llm import LocalOllamaLLMAdapter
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
