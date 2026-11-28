from app.auth.permissions import StaffRole
from app.schemas import AssistantLanguage
from app.services.rag_eval import RagEvalCase, evaluate_retrieval


def test_phase4_multilingual_fts_baseline_benchmark(
    client,
    db_session,
    seeded_hospital,
    create_staff_context,
) -> None:
    cookies, headers = create_staff_context(StaffRole.HOSPITAL_ADMIN.value)
    docs = [
        (
            "Visiting Hours EN",
            "en-IN",
            "visiting-en",
            "# Visiting Hours\nGeneral ward visiting hours are 4 PM to 6 PM daily.",
        ),
        (
            "મુલાકાત સમય GU",
            "gu-IN",
            "visiting-gu",
            "# મુલાકાત સમય\nદર્દીને મળવાનો સમય સાંજે 4 થી 6 વાગ્યાનો છે.",
        ),
        (
            "मुलाकात समय HI",
            "hi-IN",
            "visiting-hi",
            "# मिलने का समय\nमरीज से मिलने का समय शाम 4 से 6 बजे तक है।",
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

    cases = [
        RagEvalCase("general ward visiting hours", AssistantLanguage.ENGLISH_INDIA, "visiting-en", True),
        RagEvalCase("unrelated helicopter landing pad", AssistantLanguage.ENGLISH_INDIA, None, False),
        RagEvalCase("મળવાનો સમય", AssistantLanguage.GUJARATI, "visiting-gu", True),
        RagEvalCase("હેલિકોપ્ટર", AssistantLanguage.GUJARATI, None, False),
        RagEvalCase("मिलने का समय", AssistantLanguage.HINDI, "visiting-hi", True),
        RagEvalCase("हेलीकॉप्टर", AssistantLanguage.HINDI, None, False),
    ]
    report = evaluate_retrieval(db_session, hospital_id=seeded_hospital.hospital_id, cases=cases, k=5)
    for locale_key in ("en-IN", "gu-IN", "hi-IN"):
        assert report[locale_key]["recall_at_k"] == 1.0
        assert report[locale_key]["mrr"] == 1.0
        assert report[locale_key]["false_positive_rate"] == 0.0
