"use client";

import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface DiagnosticServiceRecord {
  service_id: string;
  code: string;
  display_name: string;
  category: string;
  is_panel: boolean;
  requires_specimen: boolean;
  requires_appointment: boolean;
  turnaround_minutes: number;
  result_format: string;
  billing_service_id: string | null;
  reference_schema: Array<Record<string, unknown>>;
  catalog_version: number;
}

export interface LabOrderRecord {
  order_id: string;
  order_reference: string;
  patient_id: string;
  patient_name: string | null;
  patient_mrn: string | null;
  appointment_id: string | null;
  encounter_id: string | null;
  ordering_doctor_id: string | null;
  priority: string;
  clinical_context: string;
  status: string;
  record_version: number;
  created_at: string | null;
  items: Array<{
    order_item_id: string;
    service_id: string;
    service_code: string;
    service_name: string;
    is_panel: boolean;
    requires_specimen: boolean;
    status: string;
    billing_charge_id: string | null;
    reference_schema: Array<Record<string, unknown>>;
    result: {
      result_id: string;
      status: string;
      current_version: number;
      record_version: number;
      summary_text: string | null;
      is_flagged_abnormal: boolean;
      reviewer_comment: string | null;
      components: Array<{
        component_code: string;
        component_name: string;
        value_type: string;
        numeric_value: string | null;
        text_value: string | null;
        unit: string | null;
        reference_range_text: string | null;
        reference_source: string | null;
        flag: string | null;
      }>;
    } | null;
  }>;
  specimens: Array<{
    specimen_id: string;
    order_item_id: string;
    specimen_reference: string;
    barcode_value: string;
    status: string;
    rejection_reason: string | null;
    replacement_for_specimen_id: string | null;
    registered_at: string | null;
  }>;
  report: {
    report_id: string;
    report_reference: string;
    current_version: number;
    record_version?: number;
    status: string;
    released_at: string | null;
    versions?: Array<{
      report_version_id: string;
      version_number: number;
      status: string;
      amendment_reason: string | null;
      requested_by_user_id: string | null;
      diff: { items?: Array<Record<string, unknown>> } | null;
      released_at: string | null;
    }>;
  } | null;
  diagnostic_appointments?: Array<{
    diagnostic_appointment_id: string;
    resource_id: string | null;
    scheduled_start: string;
    scheduled_end: string;
    attendance_status: string;
  }>;
}

export interface DiagnosticResourceRecord {
  resource_id: string;
  code: string;
  name: string;
  resource_type: string;
  capacity: number;
  working_start_hour: number;
  working_end_hour: number;
  lab_department_id: string | null;
  maintenance_windows: Array<{ start: string; end: string }>;
  is_active: boolean;
}

export interface DiagnosticAppointmentRecord {
  diagnostic_appointment_id: string;
  order_id: string;
  order_reference: string | null;
  patient_id: string;
  patient_name: string | null;
  resource_id: string | null;
  scheduled_start: string;
  scheduled_end: string;
  attendance_status: string;
  notes: string | null;
}

async function labFetch<T>(path: string, hospitalId: string, init: RequestInit = {}): Promise<T> {
  const csrf = readCsrfToken();
  const extra: Record<string, string> = {};
  if (init.method && init.method !== "GET" && csrf) {
    extra["X-CSRF-Token"] = csrf;
  }
  const res = await fetchWithTimeout(
    path,
    {
      ...init,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-Hospital-ID": hospitalId,
        ...extra,
        ...(init.headers || {}),
      },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const msg = body?.detail?.message || body?.detail || `Laboratory request failed (${res.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return (await res.json()) as T;
}

export function fetchLabDashboard(hospitalId: string): Promise<Record<string, number>> {
  return labFetch("/api/v1/laboratory/dashboard", hospitalId);
}

export function fetchLabCatalog(hospitalId: string, q?: string): Promise<DiagnosticServiceRecord[]> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return labFetch(`/api/v1/laboratory/catalog${qs}`, hospitalId);
}

export function createLabCatalogService(
  hospitalId: string,
  payload: {
    code: string;
    display_name: string;
    category: string;
    requires_specimen: boolean;
    requires_appointment: boolean;
    turnaround_minutes: number;
    result_format: string;
    billing_service_id?: string | null;
    reference_schema?: Array<Record<string, unknown>>;
  },
): Promise<DiagnosticServiceRecord> {
  return labFetch("/api/v1/laboratory/catalog", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchLabOrders(hospitalId: string, params?: { status?: string; q?: string; patient_id?: string }): Promise<LabOrderRecord[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set("status", params.status);
  if (params?.q) sp.set("q", params.q);
  if (params?.patient_id) sp.set("patient_id", params.patient_id);
  const qs = sp.toString() ? `?${sp.toString()}` : "";
  return labFetch(`/api/v1/laboratory/orders${qs}`, hospitalId);
}

export function createLabOrder(
  hospitalId: string,
  payload: {
    patient_id: string;
    service_ids: string[];
    appointment_id?: string | null;
    encounter_id?: string | null;
    ordering_doctor_id?: string | null;
    priority?: string;
    clinical_context?: string;
    submit?: boolean;
  },
  idempotencyKey: string,
): Promise<LabOrderRecord> {
  return labFetch("/api/v1/laboratory/orders", hospitalId, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function registerLabSpecimen(
  hospitalId: string,
  payload: { order_item_id: string; barcode_value?: string | null; replacement_for_specimen_id?: string | null },
): Promise<{ specimen_id: string; specimen_reference: string; barcode_value: string; status: string }> {
  return labFetch("/api/v1/laboratory/specimens", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function rejectLabSpecimen(hospitalId: string, specimenId: string, reason: string): Promise<{ specimen_id: string; status: string }> {
  return labFetch(`/api/v1/laboratory/specimens/${specimenId}/reject`, hospitalId, {
    method: "POST",
    body: JSON.stringify({ reason, request_recollection: true }),
  });
}

export function saveLabResultDraft(
  hospitalId: string,
  orderItemId: string,
  payload: {
    components: Array<{ component_code: string; component_name: string; value_type: string; numeric_value?: string; text_value?: string; unit?: string; flag?: string }>;
    summary_text?: string;
    is_flagged_abnormal?: boolean;
    expected_version?: number;
  },
): Promise<{ result_id: string; status: string; record_version: number }> {
  return labFetch(`/api/v1/laboratory/order-items/${orderItemId}/results`, hospitalId, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitLabResult(hospitalId: string, resultId: string, expectedVersion?: number): Promise<{ result_id: string; status: string }> {
  return labFetch(`/api/v1/laboratory/results/${resultId}/submit`, hospitalId, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion ?? null }),
  });
}

export function reviewLabResult(
  hospitalId: string,
  resultId: string,
  payload: { approve: boolean; comment?: string; expected_version?: number },
): Promise<{ result_id: string; status: string }> {
  return labFetch(`/api/v1/laboratory/results/${resultId}/review`, hospitalId, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function releaseLabReport(hospitalId: string, orderId: string): Promise<{ report_id: string; report_reference: string; current_version: number; status: string }> {
  return labFetch(`/api/v1/laboratory/orders/${orderId}/release`, hospitalId, { method: "POST", body: "{}" });
}

export function requestReportAmendment(
  hospitalId: string,
  reportId: string,
  payload: {
    reason: string;
    updated_item_results: Array<{
      order_item_id: string;
      summary_text?: string;
      components?: Array<Record<string, unknown>>;
    }>;
    expected_report_version?: number;
  },
): Promise<{ report_version_id: string; version_number: number; status: string; diff: Record<string, unknown> | null }> {
  return labFetch(`/api/v1/laboratory/reports/${reportId}/amendments`, hospitalId, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reviewReportAmendment(
  hospitalId: string,
  reportId: string,
  versionNumber: number,
  payload: { approve: boolean; comment?: string },
): Promise<{ report_version_id: string; version_number: number; status: string }> {
  return labFetch(`/api/v1/laboratory/reports/${reportId}/amendments/${versionNumber}/review`, hospitalId, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchLabResources(hospitalId: string, includeInactive = false): Promise<DiagnosticResourceRecord[]> {
  return labFetch(`/api/v1/laboratory/resources${includeInactive ? "?include_inactive=true" : ""}`, hospitalId);
}

export function createLabResource(
  hospitalId: string,
  payload: {
    code: string;
    name: string;
    resource_type?: string;
    capacity?: number;
    working_start_hour?: number;
    working_end_hour?: number;
    maintenance_windows?: Array<{ start: string; end: string }>;
  },
): Promise<DiagnosticResourceRecord> {
  return labFetch("/api/v1/laboratory/resources", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function updateLabResource(
  hospitalId: string,
  resourceId: string,
  payload: {
    name?: string;
    capacity?: number;
    working_start_hour?: number;
    working_end_hour?: number;
    maintenance_windows?: Array<{ start: string; end: string }>;
    is_active?: boolean;
  },
): Promise<DiagnosticResourceRecord> {
  return labFetch(`/api/v1/laboratory/resources/${resourceId}`, hospitalId, { method: "PATCH", body: JSON.stringify(payload) });
}

export function fetchDiagnosticAppointments(hospitalId: string, resourceId?: string): Promise<DiagnosticAppointmentRecord[]> {
  const qs = resourceId ? `?resource_id=${encodeURIComponent(resourceId)}` : "";
  return labFetch(`/api/v1/laboratory/appointments${qs}`, hospitalId);
}

export function scheduleDiagnosticAppointment(
  hospitalId: string,
  orderId: string,
  payload: { scheduled_start: string; scheduled_end: string; resource_id?: string | null; notes?: string },
  idempotencyKey?: string,
): Promise<{ diagnostic_appointment_id: string; attendance_status: string; resource_id: string | null }> {
  return labFetch(`/api/v1/laboratory/orders/${orderId}/appointments`, hospitalId, {
    method: "POST",
    headers: idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    body: JSON.stringify(payload),
  });
}

export function rescheduleDiagnosticAppointment(
  hospitalId: string,
  appointmentId: string,
  payload: { scheduled_start: string; scheduled_end: string; resource_id?: string | null },
): Promise<{ diagnostic_appointment_id: string; scheduled_start: string; scheduled_end: string }> {
  return labFetch(`/api/v1/laboratory/appointments/${appointmentId}/reschedule`, hospitalId, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function cancelDiagnosticAppointment(hospitalId: string, appointmentId: string): Promise<{ diagnostic_appointment_id: string; attendance_status: string }> {
  return labFetch(`/api/v1/laboratory/appointments/${appointmentId}/cancel`, hospitalId, { method: "POST", body: "{}" });
}

export function fetchLabAlerts(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return labFetch("/api/v1/laboratory/alerts", hospitalId);
}

export function acknowledgeLabAlertApi(hospitalId: string, alertId: string, resolutionComment?: string): Promise<{ alert_id: string; status: string }> {
  return labFetch(`/api/v1/laboratory/alerts/${alertId}/acknowledge`, hospitalId, {
    method: "POST",
    body: JSON.stringify({ resolution_comment: resolutionComment ?? null }),
  });
}

export function queryStaffLabVoice(
  hospitalId: string,
  payload: { transcript: string; language?: string; patient_id?: string | null },
): Promise<{ draft_services?: Array<{ service_id: string; code: string; display_name: string }>; response_text: string }> {
  return labFetch("/api/v1/laboratory/voice-query", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export async function fetchPatientTrackingDiagnostics(trackingSession: string): Promise<{
  appointment_id: string;
  orders: Array<{
    order_id: string;
    order_reference: string;
    status: string;
    priority: string;
    created_at: string | null;
    services: Array<{ service_name: string; status: string }>;
    report: { report_id: string; report_reference: string; current_version: number; status: string; released_at: string | null } | null;
  }>;
}> {
  const res = await fetchWithTimeout(
    "/api/v1/laboratory/patient/summary",
    { headers: { "X-Tracking-Session": trackingSession }, cache: "no-store" },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) throw new Error("Unable to load patient diagnostics.");
  return (await res.json()) as {
    appointment_id: string;
    orders: Array<{
      order_id: string;
      order_reference: string;
      status: string;
      priority: string;
      created_at: string | null;
      services: Array<{ service_name: string; status: string }>;
      report: { report_id: string; report_reference: string; current_version: number; status: string; released_at: string | null } | null;
    }>;
  };
}
