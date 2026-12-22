import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface DoctorDashboardData {
  doctor: {
    doctor_id: string;
    display_name: string;
    specialty: string;
    department_name: string;
    hospital_name: string;
  };
  queue_date: string;
  stats: {
    total_appointments: number;
    scheduled: number;
    waiting: number;
    called: number;
    serving: number;
    completed: number;
    missed: number;
    avg_consult_minutes: number;
    is_paused: boolean;
    delay_minutes: number;
  };
  active_encounter_id: string | null;
  queue: Array<{
    queue_entry_id: string;
    appointment_id: string | null;
    patient_id: string;
    medical_record_number: string | null;
    patient_name: string;
    identity_verification_status: string;
    token_number: string;
    status: string;
    starts_at: string | null;
  }>;
  upcoming_follow_ups: Array<{
    follow_up_id: string;
    patient_id: string;
    patient_name: string;
    medical_record_number: string | null;
    suggested_date: string | null;
    interval_label: string | null;
    reason: string | null;
    status: string;
  }>;
  recent_consultations: Array<{
    encounter_id: string;
    patient_id: string;
    patient_name: string;
    medical_record_number: string | null;
    status: string;
    completed_at: string | null;
  }>;
}

export interface EncounterDetail {
  encounter_id: string;
  patient_id: string;
  appointment_id: string | null;
  doctor_id: string;
  department_id: string;
  encounter_type: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  record_version: number;
  token_number: string | null;
  queue_status: string | null;
  note: {
    chief_complaint: string | null;
    presenting_history: string | null;
    past_medical_history: string | null;
    examination_findings: string | null;
    assessment: string | null;
    diagnosis: string | null;
    management_plan: string | null;
    patient_instructions: string | null;
    finding_provenance: Record<string, unknown>;
    is_finalized: boolean;
    version: number;
    updated_at: string | null;
  };
  versions: Array<{
    version_number: number;
    snapshot_json: Record<string, unknown>;
    amendment_reason: string | null;
    created_at: string;
  }>;
  vitals: Array<{
    vital_id: string;
    systolic_bp_mmhg: number | null;
    diastolic_bp_mmhg: number | null;
    heart_rate_bpm: number | null;
    temperature_c: number | null;
    spo2_percent: number | null;
    respiratory_rate_bpm: number | null;
    height_cm: number | null;
    weight_kg: number | null;
    bmi_kg_m2: number | null;
    recorded_at: string;
  }>;
  follow_up: {
    follow_up_id: string;
    recommended: boolean;
    suggested_date: string | null;
    interval_label: string | null;
    reason: string | null;
    patient_instructions: string | null;
    status: string;
  } | null;
}

export interface PatientMedicalFile {
  patient: {
    patient_id: string;
    medical_record_number: string | null;
    full_name: string;
    date_of_birth: string | null;
    reported_age_years: number | null;
    gender: string;
    mobile_number: string;
    identity_verification_status: string;
    is_returning_patient: boolean;
    prior_completed_visits: number;
  };
  allergies: Array<{
    allergy_id: string;
    substance: string;
    reaction: string | null;
    severity: string | null;
    verification_status: string;
    created_at: string;
  }>;
  conditions: Array<{
    condition_id: string;
    name: string;
    clinical_status: string;
    verification_status: string;
    created_at: string;
  }>;
  medications: Array<{
    medication_id: string;
    medication_name: string;
    dosage_text: string | null;
    status: string;
    verification_status: string;
    created_at: string;
  }>;
  vitals: EncounterDetail["vitals"];
  encounters: Array<{
    encounter_id: string;
    appointment_id: string | null;
    doctor_name: string;
    department_name: string;
    encounter_type: string;
    status: string;
    started_at: string;
    completed_at: string | null;
    record_version: number;
    note: {
      chief_complaint: string | null;
      assessment: string | null;
      diagnosis: string | null;
      management_plan: string | null;
      is_finalized: boolean;
      version: number;
    } | null;
    versions: Array<{
      version_number: number;
      amendment_reason: string | null;
      created_at: string;
    }>;
  }>;
  follow_ups: Array<{
    follow_up_id: string;
    encounter_id: string;
    recommended: boolean;
    suggested_date: string | null;
    interval_label: string | null;
    reason: string | null;
    patient_instructions: string | null;
    status: string;
  }>;
  prescriptions?: Array<{
    prescription_id: string;
    prescription_reference: string;
    encounter_id: string;
    status: string;
    current_version: number;
    approved_at: string | null;
    created_at: string;
    items: Array<{
      medication_name: string;
      strength: string | null;
      strength_unit: string | null;
      dose: string | null;
      dose_unit: string | null;
      frequency: string | null;
      duration: string | null;
      duration_unit: string | null;
      as_needed: boolean;
      patient_instructions: string | null;
    }>;
  }>;
  dispense_history?: Array<{
    dispense_id: string;
    receipt_reference: string;
    pharmacy_reference: string;
    handover_timestamp: string;
    status: string;
    items: Array<{
      medication_name: string;
      supplied_quantity: string;
      quantity_unit: string;
    }>;
  }>;
}

export interface DictationTranscribeResponse {
  dictation_id: string;
  encounter_id: string;
  locale: string;
  raw_transcript: string;
  confirmed_transcript: string;
  status: string;
  processing_ms: number;
}

export interface ClinicalExtractionResult {
  detected_languages: string[];
  chief_complaint: string | null;
  presenting_history: string | null;
  past_medical_history: string | null;
  allergies: Array<{ substance: string; verification_status: string; evidence: string }>;
  current_medications: string[];
  examination_findings: string[];
  vitals: Array<{ name: string; value: number | string; unit: string | null; uncertain: boolean; evidence: string }>;
  clinician_assessment: string | null;
  clinician_stated_diagnosis: string | null;
  management_plan: string[];
  medications: Array<{
    medication_name: string;
    formulation: string | null;
    strength: string | null;
    strength_unit: string | null;
    dose: string | null;
    dose_unit: string | null;
    route: string | null;
    frequency: string | null;
    timing: string | null;
    duration: string | null;
    duration_unit: string | null;
    quantity: string | null;
    quantity_unit: string | null;
    instructions: string | null;
    as_needed: boolean;
    max_limit: string | null;
    uncertain_fields: string[];
    missing_fields: string[];
    requires_review: boolean;
    source: string;
    evidence_text: string;
  }>;
  patient_instructions: string[];
  follow_up: { recommended: boolean; interval_label: string | null; reason: string | null; evidence: string } | null;
  uncertain_fields: Array<{ field: string; reason: string; raw_value: string | null }>;
  missing_information: string[];
  evidence_spans: Array<{ field: string; quote: string }>;
  requires_doctor_review: boolean;
}

export interface DictationExtractResponse {
  dictation_id: string;
  encounter_id: string;
  status: string;
  confirmed_transcript: string;
  extraction: ClinicalExtractionResult;
}

export interface MedicationCatalogItem {
  catalog_id: string;
  generic_name: string;
  brand_names: string[];
  available_formulations: string[];
  available_strengths: string[];
  default_unit: string;
}

export interface PrescriptionItemInput {
  item_id?: string | null;
  medication_catalog_id?: string | null;
  medication_name: string;
  generic_name?: string | null;
  brand_name?: string | null;
  formulation?: string | null;
  strength?: string | null;
  strength_unit?: string | null;
  dose?: string | null;
  dose_unit?: string | null;
  route?: string | null;
  frequency?: string | null;
  timing?: string | null;
  duration?: string | null;
  duration_unit?: string | null;
  quantity?: string | null;
  quantity_unit?: string | null;
  as_needed: boolean;
  max_limit?: string | null;
  patient_instructions?: string | null;
  additional_notes?: string | null;
  original_dictated_text?: string | null;
  source_provenance?: string;
  uncertain_flags?: string[];
  clinician_confirmed?: boolean;
  field_reviews?: Record<string, unknown>;
}

export interface PrescriptionRecord {
  prescription_id: string;
  prescription_reference: string;
  encounter_id: string;
  patient_id: string;
  doctor_id: string;
  status: "draft" | "awaiting_review" | "approved" | "superseded" | "cancelled";
  current_version: number;
  record_version: number;
  cancellation_reason: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  items: Array<PrescriptionItemInput & { item_id: string; is_unverified_medication: boolean; sort_order: number }>;
  validation: {
    valid: boolean;
    blocking_errors: string[];
    warnings: string[];
  };
  versions: Array<{
    version_id: string;
    version_number: number;
    status_at_version: string;
    amendment_reason: string | null;
    approved_at: string;
  }>;
}

async function doctorFetch<T>(
  path: string,
  hospitalId: string,
  init?: RequestInit & { signal?: AbortSignal },
): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("X-Hospital-ID", hospitalId);
  if (init?.method && init.method !== "GET") {
    headers.set("X-CSRF-Token", readCsrfToken() ?? "");
  }
  const res = await fetchWithTimeout(
    path,
    {
      ...init,
      headers,
      credentials: "include",
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: { code?: string; message?: string } } | null;
    const err = new Error(body?.detail?.message || `Request failed (${res.status})`) as Error & { code?: string };
    err.code = body?.detail?.code;
    throw err;
  }
  return (await res.json()) as T;
}

export function fetchDoctorDashboard(hospitalId: string, queueDate?: string): Promise<DoctorDashboardData> {
  const qs = queueDate ? `?date=${encodeURIComponent(queueDate)}` : "";
  return doctorFetch<DoctorDashboardData>(`/api/v1/doctor/dashboard${qs}`, hospitalId);
}

export function doctorCallNext(hospitalId: string, queueDate?: string): Promise<{ queue_entry_id: string; token_number: string }> {
  const qs = queueDate ? `?queue_date=${encodeURIComponent(queueDate)}` : "";
  return doctorFetch(`/api/v1/doctor/queue/call-next${qs}`, hospitalId, { method: "POST" });
}

export function doctorRecall(hospitalId: string, queueEntryId: string): Promise<{ token_number: string }> {
  return doctorFetch(`/api/v1/doctor/queue/${queueEntryId}/recall`, hospitalId, { method: "POST" });
}

export function doctorPauseQueue(hospitalId: string, paused: boolean, queueDate?: string): Promise<{ is_paused: boolean }> {
  return doctorFetch(`/api/v1/doctor/queue/${paused ? "pause" : "resume"}`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ queue_date: queueDate || null, pause_reason: paused ? "Doctor break" : null }),
  });
}

export function doctorStartConsultation(hospitalId: string, appointmentId: string): Promise<{ encounter_id: string; patient_id: string }> {
  return doctorFetch(`/api/v1/doctor/appointments/${appointmentId}/start`, hospitalId, { method: "POST" });
}

export function fetchEncounterDetail(hospitalId: string, encounterId: string): Promise<EncounterDetail> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}`, hospitalId);
}

export function fetchPatientMedicalFile(hospitalId: string, patientId: string): Promise<PatientMedicalFile> {
  return doctorFetch(`/api/v1/doctor/patients/${patientId}/medical-file`, hospitalId);
}

export function saveEncounterDraft(
  hospitalId: string,
  encounterId: string,
  payload: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<{ encounter_id: string; record_version: number; status: string; updated_at: string }> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/draft`, hospitalId, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}

export function recordEncounterVitals(
  hospitalId: string,
  encounterId: string,
  payload: Record<string, unknown>,
): Promise<{ vital_id: string; bmi_kg_m2: number | null; recorded_at: string }> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/vitals`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function addPatientAllergy(
  hospitalId: string,
  patientId: string,
  payload: Record<string, unknown>,
): Promise<{ allergy_id: string }> {
  return doctorFetch(`/api/v1/doctor/patients/${patientId}/allergies`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function finalizeEncounter(
  hospitalId: string,
  encounterId: string,
  payload: {
    expected_version: number;
    confirm: boolean;
    follow_up?: {
      recommended: boolean;
      suggested_date?: string | null;
      interval_label?: string | null;
      reason?: string | null;
      patient_instructions?: string | null;
    } | null;
  },
): Promise<{ encounter_id: string; status: string; completed_at: string; record_version: number }> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/finalize`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function amendEncounter(
  hospitalId: string,
  encounterId: string,
  payload: Record<string, unknown>,
): Promise<{ encounter_id: string; status: string; version_number: number }> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/amend`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function transcribeDoctorDictation(
  hospitalId: string,
  encounterId: string,
  wavBlob: Blob,
  language: "en-IN" | "hi-IN" | "gu-IN",
): Promise<DictationTranscribeResponse> {
  return doctorFetch(
    `/api/v1/doctor/encounters/${encounterId}/dictation/transcribe?language=${encodeURIComponent(language)}`,
    hospitalId,
    {
      method: "POST",
      headers: { "Content-Type": "audio/wav" },
      body: wavBlob,
    },
  );
}

export function extractDoctorDictation(
  hospitalId: string,
  encounterId: string,
  payload: { confirmed_transcript: string; locale: "en-IN" | "hi-IN" | "gu-IN"; dictation_id?: string | null },
): Promise<DictationExtractResponse> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/dictation/extract`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function applyDoctorDictation(
  hospitalId: string,
  encounterId: string,
  dictationId: string,
  payload: { accepted_fields: string[]; create_prescription_draft?: boolean },
): Promise<{
  dictation_id: string;
  encounter_id: string;
  record_version: number;
  applied_fields: string[];
  prescription_id: string | null;
  status: string;
}> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/dictation/${dictationId}/apply`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function searchMedicationCatalog(hospitalId: string, query: string): Promise<MedicationCatalogItem[]> {
  return doctorFetch(`/api/v1/doctor/medications/catalog?q=${encodeURIComponent(query)}`, hospitalId);
}

export function listEncounterPrescriptions(hospitalId: string, encounterId: string): Promise<PrescriptionRecord[]> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/prescriptions`, hospitalId);
}

export function savePrescriptionDraft(
  hospitalId: string,
  encounterId: string,
  payload: { prescription_id?: string | null; expected_record_version?: number | null; items: PrescriptionItemInput[] },
): Promise<PrescriptionRecord> {
  return doctorFetch(`/api/v1/doctor/encounters/${encounterId}/prescriptions`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function approvePrescription(
  hospitalId: string,
  prescriptionId: string,
  payload: { expected_record_version: number; confirm: boolean; acknowledge_warnings?: boolean },
): Promise<PrescriptionRecord> {
  return doctorFetch(`/api/v1/doctor/prescriptions/${prescriptionId}/approve`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function confirmPrescriptionItemReview(
  hospitalId: string,
  prescriptionId: string,
  itemId: string,
  payload: { expected_record_version: number; reviewed_fields: string[] },
): Promise<PrescriptionRecord> {
  return doctorFetch(
    `/api/v1/doctor/prescriptions/${prescriptionId}/items/${itemId}/confirm`,
    hospitalId,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export function amendPrescription(
  hospitalId: string,
  prescriptionId: string,
  payload: {
    expected_record_version: number;
    amendment_reason: string;
    items: PrescriptionItemInput[];
    acknowledge_warnings?: boolean;
  },
): Promise<PrescriptionRecord> {
  return doctorFetch(`/api/v1/doctor/prescriptions/${prescriptionId}/amend`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function cancelPrescription(
  hospitalId: string,
  prescriptionId: string,
  reason: string,
): Promise<PrescriptionRecord> {
  return doctorFetch(`/api/v1/doctor/prescriptions/${prescriptionId}/cancel`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
}

export async function fetchPrescriptionPdfBlob(
  hospitalId: string,
  prescriptionId: string,
  version?: number,
): Promise<Blob> {
  const qs = version ? `?version=${version}` : "";
  const res = await fetchWithTimeout(
    `/api/v1/doctor/prescriptions/${prescriptionId}/pdf${qs}`,
    {
      headers: { "X-Hospital-ID": hospitalId },
      credentials: "include",
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    throw new Error(`Could not download prescription PDF (${res.status})`);
  }
  return res.blob();
}
