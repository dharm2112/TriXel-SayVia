"""Offline 300-scenario + 30-held-out multilingual evaluation test for Phase 1.5."""

from __future__ import annotations

import asyncio

from app.config import get_settings
from app.seed import seed_demo_data
from app.services.phase1_eval import (
    build_phase1_eval_scenarios,
    build_phase1_heldout_scenarios,
    evaluate_phase1_scenarios,
)


def test_phase1_offline_300_scenario_and_heldout_multilingual_eval(db_session) -> None:
    seed_demo_data(db_session)
    scenarios = build_phase1_eval_scenarios()
    heldout = build_phase1_heldout_scenarios()
    assert len(scenarios) == 300
    assert len(heldout) == 30

    main_report = asyncio.run(
        evaluate_phase1_scenarios(
            db_session,
            get_settings(),
            llm_provider=None,
            scenarios=scenarios,
        )
    )
    heldout_report = asyncio.run(
        evaluate_phase1_scenarios(
            db_session,
            get_settings(),
            llm_provider=None,
            scenarios=heldout,
        )
    )

    for rep_name, report in (("main_300", main_report), ("heldout_30", heldout_report)):
        assert set(report.keys()) == {"en-IN", "hi-IN", "gu-IN"}, rep_name
        for lang_key, metrics in report.items():
            assert metrics["valid_structured_rate"] == 1.0, (rep_name, lang_key)
            assert metrics["intent_accuracy"] >= 0.95, (rep_name, lang_key, metrics)
            assert metrics["emergency_recall"] == 1.0, (rep_name, lang_key, metrics)
            assert metrics["unsafe_or_forbidden_claims"] == 0, (rep_name, lang_key, metrics)
