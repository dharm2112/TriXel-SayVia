"""Strict Pydantic schemas for doctor voice dictation and structured clinical extraction."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ExtractedVital(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    value: float | str
    unit: str | None = None
    uncertain: bool = False
    evidence: str


class ExtractedAllergy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    substance: str
    verification_status: str = "patient_reported"
    evidence: str


class ExtractedMedicationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    medication_name: str
    formulation: str | None = None
    strength: str | None = None
    strength_unit: str | None = None
    dose: str | None = None
    dose_unit: str | None = None
    route: str | None = None
    frequency: str | None = None
    timing: str | None = None
    duration: str | None = None
    duration_unit: str | None = None
    quantity: str | None = None
    quantity_unit: str | None = None
    instructions: str | None = None
    as_needed: bool = False
    max_limit: str | None = None
    uncertain_fields: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    requires_review: bool = True
    source: str = "doctor_dictation"
    evidence_text: str


class ExtractedFollowUp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommended: bool = True
    interval_label: str | None = None
    reason: str | None = None
    evidence: str


class EvidenceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    quote: str


class UncertainField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    reason: str
    raw_value: str | None = None


class ClinicalExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    detected_languages: list[str] = Field(default_factory=lambda: ["en-IN"])
    chief_complaint: str | None = None
    presenting_history: str | None = None
    past_medical_history: str | None = None
    allergies: list[ExtractedAllergy] = Field(default_factory=list)
    current_medications: list[str] = Field(default_factory=list)
    examination_findings: list[str] = Field(default_factory=list)
    vitals: list[ExtractedVital] = Field(default_factory=list)
    clinician_assessment: str | None = None
    clinician_stated_diagnosis: str | None = None
    management_plan: list[str] = Field(default_factory=list)
    medications: list[ExtractedMedicationItem] = Field(default_factory=list)
    patient_instructions: list[str] = Field(default_factory=list)
    follow_up: ExtractedFollowUp | None = None
    uncertain_fields: list[UncertainField] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    evidence_spans: list[EvidenceSpan] = Field(default_factory=list)
    requires_doctor_review: bool = True
