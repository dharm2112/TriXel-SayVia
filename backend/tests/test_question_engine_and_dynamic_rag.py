"""FE-09 & FE-10: Tests for conversational question engine and dynamic RAG integration."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import httpx
from sqlalchemy.orm import Session

from app.auth.sessions import DEVELOPMENT_ISSUER
from app.config import get_settings
from app.models import Hospital, StaffUser
from app.schemas import AssistantLanguage, ExecutionStatus
from app.services.knowledge import approve_document
from app.services.orchestrator import orchestrate_voice_turn
from app.services.question_engine import (
    build_contextual_query,
    extract_conversation_context,
    next_clarifying_question,
)
from app.services.website_collector import import_website_to_knowledge_drafts


def test_question_engine_asks_one_question_for_unclear_multilingual_inputs() -> None:
    for lang, vague in [
        (AssistantLanguage.ENGLISH_INDIA, "help"),
        (AssistantLanguage.HINDI, "मदद"),
        (AssistantLanguage.GUJARATI, "મદદ"),
    ]:
        ctx = extract_conversation_context([], vague)
        assert ctx.is_unclear is True
        follow_up = next_clarifying_question(ctx, lang, has_sufficient_grounding=False)
        assert follow_up is not None
        question_text, missing = follow_up
        assert "?" in question_text
        assert missing == ["hospital_topic"]
        # Never asks for sensitive personal/medical info
        lower_q = question_text.lower()
        assert "aadhaar" not in lower_q
        assert "phone" not in lower_q
        assert "diagnosis" not in lower_q


def test_question_engine_handles_corrections_and_skips_when_sufficient() -> None:
    history = [{"role": "user", "text": "Where is Dental?"}]
    ctx = extract_conversation_context(history, "Actually I meant Cardiology")
    assert ctx.correction_detected is True
    assert ctx.department == "Cardiology"
    assert "Cardiology" in build_contextual_query("What are the timings?", ctx)

    # When sufficient grounding exists, no clarifying question is asked
    assert next_clarifying_question(ctx, AssistantLanguage.ENGLISH_INDIA, has_sufficient_grounding=True) is None


def test_dynamic_rag_integrates_approved_website_facts_and_distinguishes_user_context(
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    actor = StaffUser(
        oidc_issuer=DEVELOPMENT_ISSUER,
        oidc_subject=f"admin-{uuid4()}",
        email=f"admin-{uuid4()}@example.invalid",
        display_name="Test Admin",
    )
    db_session.add(actor)
    db_session.commit()
    db_session.refresh(actor)

    html = """<!doctype html>
    <html><body>
      <h2>Orthopaedics Department</h2>
      <p>Orthopaedics offers arthroscopy and joint replacement facilities with Dr. Sanjaykumar Chauhan.</p>
    </body></html>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    fixed_now = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        imported = import_website_to_knowledge_drafts(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            actor_user_id=actor.user_id,
            url="https://93.184.216.34/orthopaedics",
            locale=AssistantLanguage.ENGLISH_INDIA,
            http_client=http_client,
            now=fixed_now,
        )

    approve_document(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        document_id=imported.created_documents[0].document_id,
        actor_user_id=actor.user_id,
        now=fixed_now,
    )

    settings = get_settings()
    history = [{"role": "user", "text": "Tell me about Orthopaedics"}]
    result = asyncio.run(
        orchestrate_voice_turn(
            text="What arthroscopy and joint replacement facilities are offered?",
            language=AssistantLanguage.ENGLISH_INDIA,
            db=db_session,
            settings=settings,
            history=history,
            llm_provider=None,
        )
    )

    assert "arthroscopy and joint replacement" in result.decision.response_text
    assert "Website: 93.184.216.34/orthopaedics" in result.decision.response_text

    source_types = {ref.source_type for ref in result.source_references}
    assert "knowledge_document" in source_types
    assert "user_context" in source_types
    user_refs = [ref for ref in result.source_references if ref.source_type == "user_context"]
    assert "unverified" in user_refs[0].title.lower()


def test_unclear_turn_triggers_clarification_instead_of_unsupported_claim(
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    settings = get_settings()
    result = asyncio.run(
        orchestrate_voice_turn(
            text="where",
            language=AssistantLanguage.ENGLISH_INDIA,
            db=db_session,
            settings=settings,
            history=[],
            llm_provider=None,
        )
    )
    assert result.decision.clarification_required is True
    assert result.execution_status == ExecutionStatus.AWAITING_CLARIFICATION
    assert "?" in result.decision.response_text
