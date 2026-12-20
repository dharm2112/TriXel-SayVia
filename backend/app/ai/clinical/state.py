"""Typed LangGraph state for doctor clinical dictation (isolated from patient assistant)."""

from __future__ import annotations

from typing import TypedDict

from app.ai.clinical.schemas import (
    ClinicalExtractionResult,
    EvidenceSpan,
    ExtractedAllergy,
    ExtractedFollowUp,
    ExtractedMedicationItem,
    ExtractedVital,
    UncertainField,
)


class ClinicalDictationState(TypedDict, total=False):
    transcript: str
    cleaned_clauses: list[str]
    detected_languages: list[str]
    chief_complaint: str | None
    presenting_history: str | None
    past_medical_history: str | None
    allergies: list[ExtractedAllergy]
    current_medications: list[str]
    examination_findings: list[str]
    vitals: list[ExtractedVital]
    clinician_assessment: str | None
    clinician_stated_diagnosis: str | None
    management_plan: list[str]
    medications: list[ExtractedMedicationItem]
    patient_instructions: list[str]
    follow_up: ExtractedFollowUp | None
    uncertain_fields: list[UncertainField]
    missing_information: list[str]
    evidence_spans: list[EvidenceSpan]
    result: ClinicalExtractionResult
