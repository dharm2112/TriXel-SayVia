import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface PharmacyOrderSummary {
  pharmacy_order_id: string;
  pharmacy_reference: string;
  prescription_reference: string;
  patient_name: string;
  patient_mrn: string | null;
  doctor_name: string;
  fulfillment_status: string;
  patient_verified: boolean;
  created_at: string;
}

export interface PharmacyDashboardData {
  metrics: {
    pending: number;
    under_review: number;
    preparing: number;
    ready_for_collection: number;
    partially_dispensed: number;
    dispensed: number;
    clarification_required: number;
  };
  orders: PharmacyOrderSummary[];
}

export interface PharmacyOrderItemDetail {
  pharmacy_order_item_id: string;
  prescription_version_item_id: string;
  medication_catalog_id: string | null;
  medication_name: string;
  generic_name: string | null;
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
  patient_instructions: string | null;
  prescribed_quantity: string | null;
  quantity_unit: string | null;
  supplied_quantity: string;
  remaining_quantity: string | null;
  preparing_quantity: string;
  preparation_verified: boolean;
  partial_dispense_allowed: boolean;
  fulfillment_status: string;
  record_version: number;
  inventory?: {
    inventory_enabled: boolean;
    mapped: boolean;
    product_id?: string;
    sku?: string;
    barcode?: string | null;
    physical_quantity?: string;
    reserved_quantity?: string;
    available_quantity?: string;
    order_reserved_quantity?: string;
    suggested_batch_number?: string | null;
    suggested_expiry_date?: string | null;
    suggested_location?: string | null;
    suggested_rack?: string | null;
    reserved_batches?: Array<{
      reservation_item_id: string;
      batch_id: string;
      batch_number: string | null;
      expiry_date: string | null;
      reserved_quantity: string;
      consumed_quantity: string;
      remaining_quantity: string;
      unit: string;
    }>;
  };
}

export interface PharmacyOrderDetail {
  pharmacy_order_id: string;
  pharmacy_reference: string;
  prescription_id: string;
  prescription_reference: string;
  prescription_status: string;
  approved_version: number;
  approved_at: string | null;
  fulfillment_status: string;
  pharmacy_choice: string;
  record_version: number;
  patient: {
    patient_id: string;
    full_name: string;
    medical_record_number: string | null;
    identity_verification_status: string;
    date_of_birth: string | null;
    reported_age_years: number | null;
  };
  patient_verified: boolean;
  verification_method: string | null;
  verified_at: string | null;
  doctor: {
    doctor_id: string;
    display_name: string;
    department_name: string;
  };
  items: PharmacyOrderItemDetail[];
  clarifications: Array<{
    clarification_id: string;
    pharmacy_order_item_id: string | null;
    reason_category: string;
    explanation: string;
    status: string;
    resolution_note: string | null;
    created_at: string;
    resolved_at: string | null;
  }>;
  dispenses: Array<{
    dispense_id: string;
    receipt_reference: string;
    verification_method: string;
    handover_timestamp: string;
    status: string;
    items: Array<{
      dispense_item_id: string;
      pharmacy_order_item_id: string;
      supplied_quantity: string;
      quantity_unit: string;
      medication_identity_reference: string | null;
      batch_reference: string | null;
    }>;
  }>;
  events: Array<{
    event_id: string;
    from_status: string | null;
    to_status: string;
    note: string | null;
    created_at: string;
  }>;
}

async function pharmacyFetch<T>(path: string, hospitalId: string, init?: RequestInit): Promise<T> {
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

export function fetchPharmacyDashboard(hospitalId: string, status?: string, q?: string): Promise<PharmacyDashboardData> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (q) params.set("q", q);
  const qs = params.toString() ? `?${params.toString()}` : "";
  return pharmacyFetch(`/api/v1/pharmacy/dashboard${qs}`, hospitalId);
}

export function scanPharmacyQr(hospitalId: string, qrPayload: string): Promise<PharmacyOrderDetail> {
  return pharmacyFetch(`/api/v1/pharmacy/scan`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ qr_payload: qrPayload }),
  });
}

export function fetchPharmacyOrder(hospitalId: string, orderId: string): Promise<PharmacyOrderDetail> {
  return pharmacyFetch(`/api/v1/pharmacy/orders/${orderId}`, hospitalId);
}

export function verifyPharmacyPatient(
  hospitalId: string,
  orderId: string,
  payload: { verification_method: string; verification_note?: string },
): Promise<PharmacyOrderDetail> {
  return pharmacyFetch(`/api/v1/pharmacy/orders/${orderId}/verify-patient`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function preparePharmacyOrder(
  hospitalId: string,
  orderId: string,
  payload: {
    items: Array<{ pharmacy_order_item_id: string; preparing_quantity: string; preparation_verified: boolean }>;
    mark_ready: boolean;
  },
): Promise<PharmacyOrderDetail> {
  return pharmacyFetch(`/api/v1/pharmacy/orders/${orderId}/prepare`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function dispensePharmacyOrder(
  hospitalId: string,
  orderId: string,
  idempotencyKey: string,
  payload: {
    expected_record_version: number;
    confirm_handover: boolean;
    verification_method: string;
    items: Array<{
      pharmacy_order_item_id: string;
      supplied_quantity: string;
      quantity_unit: string;
      medication_identity_reference?: string;
      batch_reference?: string;
      scanned_barcode?: string;
      scanned_batch_number?: string;
      barcode_override_reason?: string;
      batch_scans?: Array<{ batch_number: string; scanned_barcode: string }>;
    }>;
  },
): Promise<PharmacyOrderDetail> {
  return pharmacyFetch(`/api/v1/pharmacy/orders/${orderId}/dispense`, hospitalId, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export function requestPharmacyClarification(
  hospitalId: string,
  orderId: string,
  payload: { pharmacy_order_item_id?: string | null; reason_category: string; explanation: string },
): Promise<{ clarification_id: string; status: string }> {
  return pharmacyFetch(`/api/v1/pharmacy/orders/${orderId}/clarifications`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchDoctorClarifications(hospitalId: string): Promise<
  Array<{
    clarification_id: string;
    pharmacy_order_id: string;
    prescription_id: string;
    reason_category: string;
    explanation: string;
    status: string;
    created_at: string;
  }>
> {
  return pharmacyFetch(`/api/v1/doctor/clarifications`, hospitalId);
}

export function resolveDoctorClarification(
  hospitalId: string,
  clarificationId: string,
  resolutionNote: string,
): Promise<{ clarification_id: string; status: string }> {
  return pharmacyFetch(`/api/v1/doctor/clarifications/${clarificationId}/resolve`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resolution_note: resolutionNote }),
  });
}
