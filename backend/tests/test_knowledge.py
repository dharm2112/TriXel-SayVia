from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import select

from app.auth.permissions import StaffRole
from app.models import AuditEvent, Hospital, KnowledgeChunk, KnowledgeDocument
from app.schemas import AssistantLanguage
from app.services.knowledge import retrieve_approved_chunks


def test_knowledge_rbac_requires_hospital_admin(client, create_staff_context) -> None:
    cookies, headers = create_staff_context(StaffRole.RECEPTIONIST.value)
    resp = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Visiting Hours",
            "locale": "en-IN",
            "source_label": "visiting-policy",
            "raw_text": "# Visiting\nVisitors are allowed from 4 PM to 6 PM.",
        },
        headers=headers,
        cookies=cookies,
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "PERMISSION_DENIED"


def test_draft_approve_supersede_and_revoke_lifecycle(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
) -> None:
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)

    # 1. Create draft v1
    v1_resp = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Visiting Rules",
            "locale": "en-IN",
            "source_label": "visiting-rules",
            "raw_text": "# General Ward\nVisiting hours are 16:00 to 18:00 daily.",
        },
        headers=headers,
        cookies=cookies,
    )
    assert v1_resp.status_code == 201
    v1_id = v1_resp.json()["document_id"]
    assert v1_resp.json()["status"] == "draft"
    assert v1_resp.json()["version"] == 1

    # Draft is NOT retrievable
    assert (
        retrieve_approved_chunks(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            query="visiting hours",
            locale=AssistantLanguage.ENGLISH_INDIA,
        )
        == []
    )

    # 2. Approve v1 -> retrievable
    approve_v1 = client.post(
        f"/api/v1/staff/knowledge-documents/{v1_id}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )
    assert approve_v1.status_code == 200
    assert approve_v1.json()["status"] == "approved"

    hits = retrieve_approved_chunks(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        query="visiting hours",
        locale=AssistantLanguage.ENGLISH_INDIA,
    )
    assert len(hits) == 1
    assert hits[0].version == 1
    assert hits[0].section_anchor == "General Ward"
    assert "16:00 to 18:00" in hits[0].text

    # 3. Create and approve v2 -> supersedes v1 atomically
    v2_resp = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Visiting Rules",
            "locale": "en-IN",
            "source_label": "visiting-rules",
            "raw_text": "# General Ward\nVisiting hours are 17:00 to 19:00 daily.",
        },
        headers=headers,
        cookies=cookies,
    )
    assert v2_resp.status_code == 201
    assert v2_resp.json()["version"] == 2
    v2_id = v2_resp.json()["document_id"]

    approve_v2 = client.post(
        f"/api/v1/staff/knowledge-documents/{v2_id}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )
    assert approve_v2.status_code == 200

    v1_row = db_session.get(KnowledgeDocument, UUID(v1_id))
    assert v1_row is not None
    assert v1_row.status == "superseded"
    assert (
        db_session.scalar(
            select(KnowledgeChunk).where(KnowledgeChunk.document_id == UUID(v1_id))
        )
        is None
    )

    hits_v2 = retrieve_approved_chunks(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        query="visiting hours",
        locale=AssistantLanguage.ENGLISH_INDIA,
    )
    assert len(hits_v2) == 1
    assert hits_v2[0].version == 2
    assert "17:00 to 19:00" in hits_v2[0].text

    # 4. Revoke v2 -> immediately removed from retrieval
    revoke_v2 = client.post(
        f"/api/v1/staff/knowledge-documents/{v2_id}/revoke",
        headers=headers,
        cookies=cookies,
    )
    assert revoke_v2.status_code == 200
    assert revoke_v2.json()["status"] == "revoked"
    assert (
        retrieve_approved_chunks(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            query="visiting hours",
            locale=AssistantLanguage.ENGLISH_INDIA,
        )
        == []
    )
    assert (
        db_session.scalar(
            select(AuditEvent).where(AuditEvent.action == "knowledge.approved")
        )
        is not None
    )


def test_effective_dates_and_cross_hospital_isolation(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
) -> None:
    other_hospital_id = UUID("77777777-7777-4777-8777-777777777777")
    db_session.add(
        Hospital(
            hospital_id=other_hospital_id,
            name="Other Hospital",
            address="Other Address",
            phone="+91-00000-00002",
            opening_hours="09:00-17:00",
            timezone="Asia/Kolkata",
        )
    )
    db_session.commit()

    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    expired_resp = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Old Policy",
            "locale": "en-IN",
            "source_label": "old-policy",
            "raw_text": "Old parking fee is waived.",
            "effective_from": (now - timedelta(days=10)).isoformat(),
            "effective_to": (now - timedelta(days=1)).isoformat(),
        },
        headers=headers,
        cookies=cookies,
    )
    doc_id = expired_resp.json()["document_id"]
    client.post(
        f"/api/v1/staff/knowledge-documents/{doc_id}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )

    assert (
        retrieve_approved_chunks(
            db_session,
            hospital_id=seeded_hospital.hospital_id,
            query="parking fee",
            locale=AssistantLanguage.ENGLISH_INDIA,
            now=now,
        )
        == []
    )

    # Cross-hospital retrieval returns zero hits
    active_resp = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Parking Guide",
            "locale": "en-IN",
            "source_label": "parking-guide",
            "raw_text": "Visitor parking is behind Gate 2.",
        },
        headers=headers,
        cookies=cookies,
    )
    client.post(
        f"/api/v1/staff/knowledge-documents/{active_resp.json()['document_id']}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )
    assert (
        retrieve_approved_chunks(
            db_session,
            hospital_id=other_hospital_id,
            query="Visitor parking Gate 2",
            locale=AssistantLanguage.ENGLISH_INDIA,
            now=now,
        )
        == []
    )


@pytest.mark.parametrize(
    ("locale", "source_label", "title", "raw_text", "query", "expected_snippet"),
    [
        (
            AssistantLanguage.GUJARATI,
            "faq-gu",
            "મુલાકાત નિયમો",
            "# મુલાકાત સમય\nદર્દીને મળવાનો સમય સાંજે 4 થી 6 વાગ્યાનો છે.",
            "મળવાનો સમય",
            "સાંજે 4 થી 6",
        ),
        (
            AssistantLanguage.HINDI,
            "faq-hi",
            "मुलाकात नियम",
            "# मिलने का समय\nमरीज से मिलने का समय शाम 4 से 6 बजे तक है।",
            "मिलने का समय",
            "शाम 4 से 6",
        ),
        (
            AssistantLanguage.ENGLISH_INDIA,
            "faq-en",
            "Insurance Desk",
            "# Billing\nThe cashless insurance desk is on the ground floor near reception.",
            "cashless insurance desk",
            "ground floor near reception",
        ),
    ],
)
def test_multilingual_fts_retrieval_baseline(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
    locale: AssistantLanguage,
    source_label: str,
    title: str,
    raw_text: str,
    query: str,
    expected_snippet: str,
) -> None:
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)

    created = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": title,
            "locale": locale.value,
            "source_label": source_label,
            "raw_text": raw_text,
        },
        headers=headers,
        cookies=cookies,
    )
    assert created.status_code == 201
    approved = client.post(
        f"/api/v1/staff/knowledge-documents/{created.json()['document_id']}/approve",
        json={},
        headers=headers,
        cookies=cookies,
    )
    assert approved.status_code == 200

    hits = retrieve_approved_chunks(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        query=query,
        locale=locale,
    )
    assert len(hits) >= 1
    assert expected_snippet in hits[0].text
