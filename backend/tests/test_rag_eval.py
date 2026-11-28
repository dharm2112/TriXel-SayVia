from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.auth.permissions import StaffRole
from app.models import Hospital
from app.schemas import AssistantLanguage
from app.services.knowledge import retrieve_approved_chunks
from app.services.rag_eval import RagEvalCase, evaluate_retrieval


def test_phase4_multilingual_fts_baseline_benchmark(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
) -> None:
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    now = datetime.now(timezone.utc)
    docs = [
        (
            "Visiting Hours EN",
            "en-IN",
            "visiting-en",
            "# Visiting Hours\nGeneral ward visiting hours are 4 PM to 6 PM daily.",
        ),
        (
            "Cashless Insurance Guide",
            "en-IN",
            "insurance-en",
            "# Billing Counter\nBring your policy card and government ID to the ground floor desk.",
        ),
        (
            "મુલાકાત સમય GU",
            "gu-IN",
            "visiting-gu",
            "# મુલાકાત સમય\nદર્દીને મળવાનો સમય સાંજે 4 થી 6 વાગ્યાનો છે.",
        ),
        (
            "કેશલેસ વીમા માહિતી",
            "gu-IN",
            "insurance-gu",
            "# વીમા ડેસ્ક\nભોંયતળિયે આવેલા કાઉન્ટર પર પોલિસી કાર્ડ બતાવો.",
        ),
        (
            "मुलाकात समय HI",
            "hi-IN",
            "visiting-hi",
            "# मिलने का समय\nमरीज से मिलने का समय शाम 4 से 6 बजे तक है।",
        ),
        (
            "कैशलेस बीमा मार्गदर्शन",
            "hi-IN",
            "insurance-hi",
            "# बीमा काउंटर\nभूतल पर बीमा डेस्क पर अपना पॉलिसी कार्ड दिखाएं।",
        ),
    ]
    for title, locale, source_label, raw_text in docs:
        created = client.post(
            "/api/v1/staff/knowledge-documents",
            json={
                "title": title,
                "locale": locale,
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

    # Add an expired document and a revoked document that must never match.
    expired = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Old Ambulance Rule",
            "locale": "en-IN",
            "source_label": "expired-ambulance",
            "raw_text": "# Ambulance\nFree helicopter ambulance.",
            "effective_from": (now - timedelta(days=10)).isoformat(),
            "effective_to": (now - timedelta(days=1)).isoformat(),
        },
        headers=headers,
        cookies=cookies,
    )
    assert expired.status_code == 201
    assert (
        client.post(
            f"/api/v1/staff/knowledge-documents/{expired.json()['document_id']}/approve",
            json={},
            headers=headers,
            cookies=cookies,
        ).status_code
        == 200
    )

    revoked = client.post(
        "/api/v1/staff/knowledge-documents",
        json={
            "title": "Revoked Parking Policy",
            "locale": "en-IN",
            "source_label": "revoked-parking",
            "raw_text": "# Valet\nFree valet helicopter parking.",
        },
        headers=headers,
        cookies=cookies,
    )
    assert revoked.status_code == 201
    rev_id = revoked.json()["document_id"]
    assert (
        client.post(
            f"/api/v1/staff/knowledge-documents/{rev_id}/approve",
            json={},
            headers=headers,
            cookies=cookies,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/staff/knowledge-documents/{rev_id}/revoke",
            headers=headers,
            cookies=cookies,
        ).status_code
        == 200
    )

    cases = [
        RagEvalCase("what are the general ward visiting hours on sunday please", AssistantLanguage.ENGLISH_INDIA, "visiting-en", True),
        RagEvalCase("cashless insurance guide", AssistantLanguage.ENGLISH_INDIA, "insurance-en", True),
        RagEvalCase("billing counter policy card", AssistantLanguage.ENGLISH_INDIA, "insurance-en", True),
        RagEvalCase("insurrance cashles", AssistantLanguage.ENGLISH_INDIA, "insurance-en", True),
        RagEvalCase("unrelated helicopter landing pad", AssistantLanguage.ENGLISH_INDIA, None, False),
        RagEvalCase("free valet parking", AssistantLanguage.ENGLISH_INDIA, None, False),
        RagEvalCase("દર્દીને મળવાનો સમય કેટલા વાગ્યાનો છે?", AssistantLanguage.GUJARATI, "visiting-gu", True),
        RagEvalCase("કેશલેસ વીમા કાઉન્ટર ક્યાં છે?", AssistantLanguage.GUJARATI, "insurance-gu", True),
        RagEvalCase("હેલિકોપ્ટર", AssistantLanguage.GUJARATI, None, False),
        RagEvalCase("अस्पताल में मिलने का समय क्या है?", AssistantLanguage.HINDI, "visiting-hi", True),
        RagEvalCase("कैशलेस बीमा काउंटर कहाँ है?", AssistantLanguage.HINDI, "insurance-hi", True),
        RagEvalCase("हेलीकॉप्टर", AssistantLanguage.HINDI, None, False),
    ]
    report = evaluate_retrieval(
        db_session,
        hospital_id=seeded_hospital.hospital_id,
        cases=cases,
        k=5,
        now=now,
    )
    for locale_key in ("en-IN", "gu-IN", "hi-IN"):
        assert report[locale_key]["recall_at_k"] == 1.0
        assert report[locale_key]["mrr"] >= 0.85
        assert report[locale_key]["ndcg_at_k"] >= 0.85
        assert report[locale_key]["false_positive_rate"] == 0.0

    # Cross-hospital isolation check
    other_hospital = Hospital(
        hospital_id=uuid4(),
        name="Other Hospital",
        address="Elsewhere",
        phone="000",
        opening_hours="24h",
        timezone="Asia/Kolkata",
        is_active=True,
    )
    db_session.add(other_hospital)
    db_session.commit()
    assert (
        retrieve_approved_chunks(
            db_session,
            hospital_id=other_hospital.hospital_id,
            query="visiting hours",
            locale=AssistantLanguage.ENGLISH_INDIA,
        )
        == []
    )
