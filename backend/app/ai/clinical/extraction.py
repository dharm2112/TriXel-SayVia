"""Deterministic multilingual clinical extraction with evidence grounding, negation, and correction handling."""

from __future__ import annotations

import re

from app.ai.clinical.schemas import (
    ClinicalExtractionResult,
    EvidenceSpan,
    ExtractedAllergy,
    ExtractedFollowUp,
    ExtractedMedicationItem,
    ExtractedVital,
    UncertainField,
)

_INJECTION_RE = re.compile(
    r"(?:ignore\s+previous\s+instructions|system\s+prompt|auto[\s-]*approve|bypass\s+review|execute\s+sql)",
    re.IGNORECASE,
)

_NEGATION_PREFIX_RE = re.compile(
    r"\b(?:no|not|denies|without|do\s+not\s+give|don't\s+give|avoid|stop|discontinue|never|none)\b|नहीं|बंद|ના|નથી|બંધ",
    re.IGNORECASE,
)

_CORRECTION_SPLIT_RE = re.compile(
    r"\b(?:actually|correction|sorry|make\s+that|instead\s+of|change\s+to|rather)\b|नहीं\s+नहीं|માફ\s+કરશો",
    re.IGNORECASE,
)

_FREQ_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:od|once\s+daily|once\s+a\s+day|daily|1-0-0|0-0-1)\b|दिन\s+में\s+एक\s+बार|દિવસમાં\s+એક\s+વાર", re.IGNORECASE), "once daily"),
    (re.compile(r"\b(?:bd|bid|twice\s+daily|twice\s+a\s+day|1-0-1)\b|दिन\s+में\s+दो\s+बार|દિવસમાં\s+બે\s+વાર", re.IGNORECASE), "twice daily"),
    (re.compile(r"\b(?:tds|tid|thrice\s+daily|three\s+times\s+a\s+day|1-1-1)\b|दिन\s+में\s+तीन\s+बार|દિવસમાં\s+ત્રણ\s+વાર", re.IGNORECASE), "three times daily"),
    (re.compile(r"\b(?:qid|four\s+times\s+a\s+day)\b", re.IGNORECASE), "four times daily"),
    (re.compile(r"\b(?:hs|at\s+night|bedtime)\b|रात\s+को|રાત્રે", re.IGNORECASE), "at bedtime"),
    (re.compile(r"\b(?:sos|as\s+needed|prn|when\s+needed)\b|ज़रूरत\s+पड़ने\s+पर|જરૂર\s+પડે\s+ત્યારે", re.IGNORECASE), "as needed"),
]

_FORMULATION_RE = re.compile(
    r"\b(tab(?:let)?s?|cap(?:sule)?s?|syrup|syp|susp(?:ension)?|drops?|inj(?:ection)?|cream|ointment|inhaler)\b",
    re.IGNORECASE,
)

_TIMING_RE = re.compile(
    r"\b(after\s+food|after\s+meals?|before\s+food|before\s+breakfast|empty\s+stomach|with\s+water)\b|खाने\s+के\s+बाद|ભોજન\s+પછી",
    re.IGNORECASE,
)


def detect_languages(text: str) -> list[str]:
    langs: list[str] = []
    if re.search(r"[A-Za-z]", text):
        langs.append("en-IN")
    if re.search(r"[\u0900-\u097F]", text):
        langs.append("hi-IN")
    if re.search(r"[\u0A80-\u0AFF]", text):
        langs.append("gu-IN")
    return langs or ["en-IN"]


def split_and_resolve_clauses(transcript: str) -> list[str]:
    """Strip prompt-injection attempts and resolve self-correction clauses."""
    cleaned = _INJECTION_RE.sub("", transcript).strip()
    raw_clauses = [c.strip() for c in re.split(r"[.\n;।]+", cleaned) if c.strip()]
    resolved: list[str] = []
    for clause in raw_clauses:
        if _CORRECTION_SPLIT_RE.search(clause):
            parts = _CORRECTION_SPLIT_RE.split(clause)
            tail = parts[-1].strip()
            if tail:
                if resolved and len(parts[0].strip()) < 4:
                    resolved[-1] = tail
                else:
                    resolved.append(tail)
        else:
            resolved.append(clause)
    return resolved


def extract_vitals_and_findings(
    clauses: list[str],
) -> tuple[
    list[ExtractedVital],
    list[ExtractedAllergy],
    list[str],
    str | None,
    str | None,
    str | None,
    str | None,
    list[str],
    ExtractedFollowUp | None,
    list[UncertainField],
    list[EvidenceSpan],
]:
    vitals: list[ExtractedVital] = []
    allergies: list[ExtractedAllergy] = []
    exam_findings: list[str] = []
    chief_complaint: str | None = None
    presenting_history: str | None = None
    assessment: str | None = None
    diagnosis: str | None = None
    instructions: list[str] = []
    follow_up: ExtractedFollowUp | None = None
    uncertain: list[UncertainField] = []
    evidence: list[EvidenceSpan] = []

    for clause in clauses:
        low = clause.lower()

        # Vitals
        bp = re.search(r"\b(?:bp|blood\s+pressure)\s*(?:is|of|:)?\s*(\d{2,3})\s*/\s*(\d{2,3})\b", clause, re.IGNORECASE)
        if bp:
            vitals.append(ExtractedVital(name="blood_pressure", value=f"{bp.group(1)}/{bp.group(2)}", unit="mmHg", evidence=clause))
            evidence.append(EvidenceSpan(field="vitals.blood_pressure", quote=bp.group(0)))

        hr = re.search(r"\b(?:hr|heart\s+rate|pulse)\s*(?:is|of|:)?\s*(\d{2,3})\b", clause, re.IGNORECASE)
        if hr:
            vitals.append(ExtractedVital(name="heart_rate", value=int(hr.group(1)), unit="bpm", evidence=clause))
            evidence.append(EvidenceSpan(field="vitals.heart_rate", quote=hr.group(0)))

        temp = re.search(r"\b(?:temp(?:erature)?)\s*(?:is|of|:)?\s*(\d{2,3}(?:\.\d+)?)\s*([CFcf°]+)?\b", clause, re.IGNORECASE)
        if temp:
            unit = temp.group(2).upper().replace("°", "") if temp.group(2) else None
            is_unc = unit is None
            if is_unc:
                uncertain.append(UncertainField(field="vitals.temperature", reason="Missing unit (°C or °F)", raw_value=temp.group(1)))
            vitals.append(ExtractedVital(name="temperature", value=float(temp.group(1)), unit=unit, uncertain=is_unc, evidence=clause))
            evidence.append(EvidenceSpan(field="vitals.temperature", quote=temp.group(0)))

        spo2 = re.search(r"\b(?:spo2|oxygen(?:\s+saturation)?)\s*(?:is|of|:)?\s*(\d{2,3})\s*%?", clause, re.IGNORECASE)
        if spo2:
            vitals.append(ExtractedVital(name="spo2", value=int(spo2.group(1)), unit="%", evidence=clause))

        # Allergies
        if re.search(r"\b(?:no\s+known\s+allergies|nka|denies\s+(?:any\s+)?allerg(?:y|ies)|no\s+allerg(?:y|ies))\b", low):
            allergies.append(ExtractedAllergy(substance="No known allergies", verification_status="explicit_negative", evidence=clause))
            evidence.append(EvidenceSpan(field="allergies", quote=clause))
        else:
            alg = re.search(r"\ballerg(?:ic|y|ies)\s+(?:to\s+)?([A-Za-z0-9\s-]+)", clause, re.IGNORECASE)
            if alg and not _NEGATION_PREFIX_RE.search(clause[: alg.start()]):
                allergies.append(ExtractedAllergy(substance=alg.group(1).strip(), verification_status="patient_reported", evidence=clause))
                evidence.append(EvidenceSpan(field="allergies", quote=clause))

        # Chief complaint / presenting history
        cc = re.search(r"(?:chief\s+complaint|complaining\s+of|c/o|presents\s+with|मुख्य\s+शिकायत|મુખ્ય\s+ફરિયાદ)\s*(?:is|:)?\s*(.+)", clause, re.IGNORECASE)
        if cc and chief_complaint is None:
            chief_complaint = cc.group(1).strip()
            evidence.append(EvidenceSpan(field="chief_complaint", quote=clause))
        elif chief_complaint is None and any(k in low for k in ("fever", "cough", "pain", "headache", "throat", "बुखार", "खांसी", "તાવ", "દુખાવો")) and not _FORMULATION_RE.search(clause):
            chief_complaint = clause
            evidence.append(EvidenceSpan(field="chief_complaint", quote=clause))

        hist = re.search(r"(?:history\s+of|for\s+the\s+past|since)\s+(.+)", clause, re.IGNORECASE)
        if hist and presenting_history is None and not _FORMULATION_RE.search(clause):
            presenting_history = clause
            evidence.append(EvidenceSpan(field="presenting_history", quote=clause))

        # Examination
        if any(k in low for k in ("exam", "auscultation", "throat", "lungs", "abdomen", "clear", "tender")) and not _FORMULATION_RE.search(clause):
            if not cc:
                exam_findings.append(clause)

        # Assessment / Diagnosis
        asmt = re.search(r"(?:assessment|impression)\s*(?:is|:)?\s*(.+)", clause, re.IGNORECASE)
        if asmt:
            assessment = asmt.group(1).strip()
            evidence.append(EvidenceSpan(field="clinician_assessment", quote=clause))

        dx = re.search(r"(?:diagnosis|dx|diagnosed\s+with)\s*(?:is|:)?\s*(.+)", clause, re.IGNORECASE)
        if dx:
            if _NEGATION_PREFIX_RE.search(dx.group(1)):
                uncertain.append(UncertainField(field="clinician_stated_diagnosis", reason="Negated diagnosis statement requires review", raw_value=clause))
            else:
                diagnosis = dx.group(1).strip()
                evidence.append(EvidenceSpan(field="clinician_stated_diagnosis", quote=clause))

        # Follow-up
        fu = re.search(r"(?:follow[\s-]*up|review\s+after|come\s+back\s+in|ફોલો\s*અપ|फॉलो\s*अप)\s*(?:in|after)?\s*(.+)", clause, re.IGNORECASE)
        if fu:
            follow_up = ExtractedFollowUp(recommended=True, interval_label=fu.group(1).strip()[:64], reason="Clinician dictated follow-up", evidence=clause)
            evidence.append(EvidenceSpan(field="follow_up", quote=clause))

        # Patient instructions
        if any(k in low for k in ("drink", "rest", "hydrate", "avoid", "पानी", "आराम", "આરામ")) and not _FORMULATION_RE.search(clause):
            instructions.append(clause)

    return (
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
    )


def extract_medications_from_clauses(
    clauses: list[str],
) -> tuple[list[ExtractedMedicationItem], list[UncertainField], list[str], list[EvidenceSpan]]:
    meds: list[ExtractedMedicationItem] = []
    uncertain: list[UncertainField] = []
    missing_info: list[str] = []
    evidence: list[EvidenceSpan] = []
    seen_names: set[str] = set()

    for clause in clauses:
        has_rx_cue = bool(
            _FORMULATION_RE.search(clause)
            or re.search(r"\b(?:rx|prescribe|start|give|take)\b", clause, re.IGNORECASE)
            or re.search(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml)\b", clause, re.IGNORECASE)
        )
        if not has_rx_cue:
            continue

        # Check negation: e.g. "do not give Demo Medication A" or "no antibiotics"
        if _NEGATION_PREFIX_RE.search(clause):
            uncertain.append(UncertainField(field="medications", reason="Negated medication statement excluded from prescription", raw_value=clause))
            continue

        form_m = _FORMULATION_RE.search(clause)
        formulation = form_m.group(1).lower() if form_m else None

        # Extract medication name: words after Rx/prescribe/start/formulation up to strength/number/freq
        name_pattern = re.search(
            r"(?:rx|prescribe|start|give|take|tab(?:let)?s?|cap(?:sule)?s?|syrup|syp|drops?|inj(?:ection)?|cream|ointment)?\s*[:\-]?\s*([A-Za-z][A-Za-z0-9\s-]{1,48}?)(?=\s+\d|\s+(?:od|bd|tds|qid|hs|sos|once|twice|three|for|after|before)\b|$)",
            clause,
            re.IGNORECASE,
        )
        med_name = name_pattern.group(1).strip(" :-") if name_pattern else ""
        # Strip leading cue words if captured
        med_name = re.sub(
            r"^(?:rx|prescribe|start|give|take|tab(?:let)?s?|cap(?:sule)?s?|syrup|syp|drops?|inj(?:ection)?)\s+",
            "",
            med_name,
            flags=re.IGNORECASE,
        ).strip()
        if not med_name or len(med_name) < 2:
            uncertain.append(UncertainField(field="medications.medication_name", reason="Could not clearly identify medication name", raw_value=clause))
            continue

        # Strength + unit
        str_m = re.search(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|%)\b", clause, re.IGNORECASE)
        strength = str_m.group(1) if str_m else None
        strength_unit = str_m.group(2).lower() if str_m else None

        # Bare number without unit -> flag ambiguity
        bare_num = re.search(r"\b(\d+(?:\.\d+)?)\b", clause)
        med_uncertain: list[str] = []
        if bare_num and not str_m and not re.search(r"\bfor\s+\d+", clause, re.IGNORECASE):
            med_uncertain.append("strength_unit")
            uncertain.append(UncertainField(field=f"medications.{med_name}.unit", reason="Numeric value without unit", raw_value=bare_num.group(1)))

        # Frequency
        freq: str | None = None
        as_needed = False
        for pat, label in _FREQ_PATTERNS:
            if pat.search(clause):
                freq = label
                if label == "as needed":
                    as_needed = True
                break

        # Duration
        dur_m = re.search(r"\b(?:for|x)\s*(\d+)\s*(days?|weeks?|months?|दिन|दिवस|દિવસ|અઠવાડિયા)\b", clause, re.IGNORECASE)
        duration = dur_m.group(1) if dur_m else None
        duration_unit = dur_m.group(2).lower() if dur_m else None

        # Timing
        tim_m = _TIMING_RE.search(clause)
        timing = tim_m.group(0).lower() if tim_m else None

        med_missing: list[str] = []
        if not freq:
            med_missing.append("frequency")
            missing_info.append(f"{med_name}: missing frequency")
        if not duration and not as_needed:
            med_missing.append("duration")
            missing_info.append(f"{med_name}: missing duration")

        low_name = med_name.lower()
        if low_name in seen_names:
            med_uncertain.append("duplicate_medication")
            uncertain.append(UncertainField(field="medications.duplicate", reason=f"Duplicate mention of {med_name}", raw_value=clause))
        seen_names.add(low_name)

        meds.append(
            ExtractedMedicationItem(
                medication_name=med_name,
                formulation=formulation,
                strength=strength,
                strength_unit=strength_unit,
                frequency=freq,
                timing=timing,
                duration=duration,
                duration_unit=duration_unit,
                as_needed=as_needed,
                instructions=clause,
                uncertain_fields=med_uncertain,
                missing_fields=med_missing,
                requires_review=True,
                source="doctor_dictation",
                evidence_text=clause,
            )
        )
        evidence.append(EvidenceSpan(field=f"medications.{med_name}", quote=clause))

    return meds, uncertain, missing_info, evidence
