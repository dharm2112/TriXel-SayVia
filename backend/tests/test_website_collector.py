"""FE-08: Tests for authorized hospital website data collection."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.orm import Session

from app.auth.sessions import DEVELOPMENT_ISSUER
from app.models import Hospital, StaffUser
from app.schemas import AssistantLanguage
from app.services.knowledge import approve_document, retrieve_approved_chunks
from app.services.website_collector import (
    WebsiteAccessRestrictedError,
    WebsiteValidationError,
    import_website_to_knowledge_drafts,
    validate_public_website_url,
)

SAMPLE_HOSPITAL_HTML = """<!doctype html>
<html>
  <head><title>CHARUSAT Hospital - Changa, Anand</title></head>
  <body>
    <nav><a href="/home">Home</a></nav>
    <script>console.log("ignore me");</script>
    <h2>Orthopaedics Department</h2>
    <p>The Orthopaedics department includes Dr. Sanjaykumar Chauhan and Dr. Hiren Patel with OPD timings Monday to Saturday.</p>
    <h2>Frequently Asked Questions</h2>
    <p>24/7 Emergency and Trauma services and wheelchair facilities are available at the hospital campus.</p>
  </body>
</html>
"""


def _mock_client(
    *,
    robots_text: str = "User-agent: *\nAllow: /\n",
    robots_status: int = 200,
    page_html: str = SAMPLE_HOSPITAL_HTML,
    page_status: int = 200,
    content_type: str = "text/html; charset=utf-8",
) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(robots_status, text=robots_text)
        return httpx.Response(
            page_status,
            text=page_html,
            headers={"content-type": content_type},
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def _create_actor(db_session: Session) -> StaffUser:
    user = StaffUser(
        oidc_issuer=DEVELOPMENT_ISSUER,
        oidc_subject=f"admin-{uuid4()}",
        email=f"admin-{uuid4()}@example.invalid",
        display_name="Test Admin",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_validate_public_website_url_blocks_ssrf_targets() -> None:
    for bad_url in [
        "ftp://hospital.example.org/info",
        "http://localhost:8000/admin",
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data",
        "https://192.168.1.10/opd",
        "https://internal.local/docs",
    ]:
        with pytest.raises(WebsiteValidationError):
            validate_public_website_url(bad_url)


def test_import_respects_robots_txt(
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    actor = _create_actor(db_session)
    with _mock_client(robots_text="User-agent: *\nDisallow: /private\n") as http_client:
        with pytest.raises(WebsiteAccessRestrictedError):
            import_website_to_knowledge_drafts(
                db_session,
                hospital_id=seeded_hospital.hospital_id,
                actor_user_id=actor.user_id,
                url="https://93.184.216.34/private/doctors",
                locale=AssistantLanguage.ENGLISH_INDIA,
                http_client=http_client,
            )


def test_import_creates_unapproved_drafts_with_metadata_and_deduplicates(
    db_session: Session,
    seeded_hospital: Hospital,
) -> None:
    actor = _create_actor(db_session)
    fixed_now = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)

    with _mock_client() as http_client:
        first = import_website_to_knowledge_drafts(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            actor_user_id=actor.user_id,
            url="https://93.184.216.34/departments",
            locale=AssistantLanguage.ENGLISH_INDIA,
            http_client=http_client,
            now=fixed_now,
        )

    assert len(first.created_documents) == 2
    assert first.skipped_duplicates == 0
    for doc in first.created_documents:
        assert doc.status == "draft"
        assert "Source URL: https://93.184.216.34/departments" in doc.raw_text
        assert "Verification Status: unverified_draft" in doc.raw_text
        assert "ignore me" not in doc.raw_text

    # Drafts MUST NOT be retrieved by RAG before staff approval
    pre_approve = retrieve_approved_chunks(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        locale=AssistantLanguage.ENGLISH_INDIA,
        query="Orthopaedics Dr. Sanjaykumar Chauhan",
        now=fixed_now,
    )
    assert all(
        chunk.document_id not in {d.document_id for d in first.created_documents}
        for chunk in pre_approve
    )

    # Second import of identical content skips duplicates
    with _mock_client() as http_client:
        second = import_website_to_knowledge_drafts(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            actor_user_id=actor.user_id,
            url="https://93.184.216.34/departments",
            locale=AssistantLanguage.ENGLISH_INDIA,
            http_client=http_client,
            now=fixed_now,
        )
    assert len(second.created_documents) == 0
    assert second.skipped_duplicates == 2

    # Approving makes the imported draft retrievable by RAG
    approved = approve_document(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        document_id=first.created_documents[0].document_id,
        actor_user_id=actor.user_id,
        now=fixed_now,
    )
    assert approved.status == "approved"

    post_approve = retrieve_approved_chunks(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        locale=AssistantLanguage.ENGLISH_INDIA,
        query="Orthopaedics Dr. Sanjaykumar Chauhan",
        now=fixed_now,
    )
    assert any(chunk.document_id == approved.document_id for chunk in post_approve)


def test_import_website_route_requires_settings_permission(
    client,
    create_staff_context,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Receptionist cannot import website drafts
    rec_cookies, rec_headers = create_staff_context("receptionist")
    forbidden = client.post(
        "/api/v1/staff/knowledge-documents/import-website",
        cookies=rec_cookies,
        headers=rec_headers,
        json={"url": "https://charusathospital.org/", "locale": "en-IN"},
    )
    assert forbidden.status_code == 403

    # Admin can import website drafts
    monkeypatch.setattr(
        "app.api.routes.knowledge.import_website_to_knowledge_drafts",
        lambda db, **kwargs: type(
            "Res",
            (),
            {
                "source_url": kwargs["url"],
                "collected_at": datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc),
                "created_documents": [],
                "skipped_duplicates": 1,
            },
        )(),
    )
    admin_cookies, admin_headers = create_staff_context("hospital_admin")
    ok = client.post(
        "/api/v1/staff/knowledge-documents/import-website",
        cookies=admin_cookies,
        headers=admin_headers,
        json={"url": "https://charusathospital.org/", "locale": "en-IN"},
    )
    assert ok.status_code == 201
    assert ok.json()["skipped_duplicates"] == 1
