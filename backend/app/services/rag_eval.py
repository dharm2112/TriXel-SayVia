from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.schemas import AssistantLanguage
from app.services.knowledge import retrieve_approved_chunks


@dataclass(frozen=True)
class RagEvalCase:
    query: str
    locale: AssistantLanguage
    expected_source_label: str | None
    should_match: bool = True


def evaluate_retrieval(
    db: Session,
    *,
    hospital_id: UUID,
    cases: list[RagEvalCase],
    k: int = 5,
    now: datetime | None = None,
) -> dict[str, dict[str, float]]:
    by_locale: dict[str, list[RagEvalCase]] = {}
    for case in cases:
        by_locale.setdefault(case.locale.value, []).append(case)

    report: dict[str, dict[str, float]] = {}
    for locale_key, locale_cases in by_locale.items():
        positive_cases = [c for c in locale_cases if c.should_match]
        negative_cases = [c for c in locale_cases if not c.should_match]

        hits_at_k = 0
        reciprocal_ranks: list[float] = []
        for case in positive_cases:
            results = retrieve_approved_chunks(
                db,
                hospital_id=hospital_id,
                query=case.query,
                locale=case.locale,
                limit=k,
                now=now,
            )
            rank = next(
                (
                    idx + 1
                    for idx, item in enumerate(results)
                    if item.source_label == case.expected_source_label
                ),
                None,
            )
            if rank is not None:
                hits_at_k += 1
                reciprocal_ranks.append(1.0 / rank)
            else:
                reciprocal_ranks.append(0.0)

        false_positives = 0
        for case in negative_cases:
            results = retrieve_approved_chunks(
                db,
                hospital_id=hospital_id,
                query=case.query,
                locale=case.locale,
                limit=k,
                now=now,
            )
            if results:
                false_positives += 1

        report[locale_key] = {
            "recall_at_k": (hits_at_k / len(positive_cases)) if positive_cases else 1.0,
            "mrr": (sum(reciprocal_ranks) / len(positive_cases)) if positive_cases else 1.0,
            "false_positive_rate": (
                false_positives / len(negative_cases) if negative_cases else 0.0
            ),
        }

    return report
