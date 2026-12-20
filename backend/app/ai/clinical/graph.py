"""Compiled LangGraph workflow for doctor clinical dictation and evidence-grounded extraction."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.ai.clinical.extraction import (
    detect_languages,
    extract_medications_from_clauses,
    extract_vitals_and_findings,
    split_and_resolve_clauses,
)
from app.ai.clinical.schemas import ClinicalExtractionResult
from app.ai.clinical.state import ClinicalDictationState


def _node_input_validation(state: ClinicalDictationState) -> ClinicalDictationState:
    transcript = (state.get("transcript") or "").strip()
    return {"transcript": transcript}


def _node_transcript_processing(state: ClinicalDictationState) -> ClinicalDictationState:
    transcript = state.get("transcript") or ""
    return {
        "detected_languages": detect_languages(transcript),
        "cleaned_clauses": split_and_resolve_clauses(transcript),
    }


def _node_clinical_extraction(state: ClinicalDictationState) -> ClinicalDictationState:
    clauses = state.get("cleaned_clauses") or []
    (
        vitals,
        allergies,
        exam_findings,
        chief_complaint,
        presenting_history,
        assessment,
        diagnosis,
        instructions,
        follow_up,
        uncertain,
        evidence,
    ) = extract_vitals_and_findings(clauses)
    return {
        "vitals": vitals,
        "allergies": allergies,
        "examination_findings": exam_findings,
        "chief_complaint": chief_complaint,
        "presenting_history": presenting_history,
        "clinician_assessment": assessment,
        "clinician_stated_diagnosis": diagnosis,
        "patient_instructions": instructions,
        "follow_up": follow_up,
        "uncertain_fields": uncertain,
        "evidence_spans": evidence,
    }


def _node_medication_extraction(state: ClinicalDictationState) -> ClinicalDictationState:
    clauses = state.get("cleaned_clauses") or []
    meds, med_unc, missing, med_ev = extract_medications_from_clauses(clauses)
    return {
        "medications": meds,
        "uncertain_fields": list(state.get("uncertain_fields") or []) + med_unc,
        "missing_information": missing,
        "evidence_spans": list(state.get("evidence_spans") or []) + med_ev,
    }


def _node_evidence_and_review(state: ClinicalDictationState) -> ClinicalDictationState:
    transcript_low = (state.get("transcript") or "").lower()
    verified_spans = [
        sp for sp in (state.get("evidence_spans") or []) if sp.quote.lower() in transcript_low
    ]
    result = ClinicalExtractionResult(
        detected_languages=list(state.get("detected_languages") or ["en-IN"]),
        chief_complaint=state.get("chief_complaint"),
        presenting_history=state.get("presenting_history"),
        past_medical_history=state.get("past_medical_history"),
        allergies=list(state.get("allergies") or []),
        current_medications=list(state.get("current_medications") or []),
        examination_findings=list(state.get("examination_findings") or []),
        vitals=list(state.get("vitals") or []),
        clinician_assessment=state.get("clinician_assessment"),
        clinician_stated_diagnosis=state.get("clinician_stated_diagnosis"),
        management_plan=list(state.get("management_plan") or []),
        medications=list(state.get("medications") or []),
        patient_instructions=list(state.get("patient_instructions") or []),
        follow_up=state.get("follow_up"),
        uncertain_fields=list(state.get("uncertain_fields") or []),
        missing_information=list(state.get("missing_information") or []),
        evidence_spans=verified_spans,
        requires_doctor_review=True,
    )
    return {"result": result}


def _build_clinical_graph():
    builder = StateGraph(ClinicalDictationState)
    builder.add_node("input_validation", _node_input_validation)
    builder.add_node("transcript_processing", _node_transcript_processing)
    builder.add_node("clinical_extraction", _node_clinical_extraction)
    builder.add_node("medication_extraction", _node_medication_extraction)
    builder.add_node("evidence_and_review", _node_evidence_and_review)

    builder.add_edge(START, "input_validation")
    builder.add_edge("input_validation", "transcript_processing")
    builder.add_edge("transcript_processing", "clinical_extraction")
    builder.add_edge("clinical_extraction", "medication_extraction")
    builder.add_edge("medication_extraction", "evidence_and_review")
    builder.add_edge("evidence_and_review", END)
    return builder.compile()


CLINICAL_DICTATION_GRAPH = _build_clinical_graph()


def run_clinical_extraction(transcript: str) -> ClinicalExtractionResult:
    """Execute the compiled clinical dictation LangGraph and return strict validated draft suggestions."""
    out = CLINICAL_DICTATION_GRAPH.invoke({"transcript": transcript})
    return out["result"]
