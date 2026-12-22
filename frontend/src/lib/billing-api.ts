import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface BillingInvoiceRecord {
  invoice_id: string;
  invoice_number: string;
  patient_id: string;
  patient_name: string | null;
  patient_mrn: string | null;
  appointment_id: string | null;
  invoice_type: string;
  status: string;
  credit_status: string;
  currency: string;
  subtotal_amount: string;
  discount_amount: string;
  tax_amount: string;
  net_amount: string;
  paid_amount: string;
  credited_amount: string;
  outstanding_amount: string;
  issued_at: string | null;
  record_version: number;
  items: Array<{
    invoice_item_id: string;
    charge_id: string;
    description: string;
    quantity: string;
    unit: string;
    unit_price: string;
    gross_amount: string;
    tax_amount: string;
    net_amount: string;
  }>;
}

export interface BillingDashboardData {
  today_invoiced: string;
  today_collections: string;
  cash_collections: string;
  digital_collections: string;
  outstanding_amount: string;
  pending_payments: number;
  pending_refunds: number;
  pending_price_exceptions: number;
  open_shift: {
    shift_id: string;
    shift_reference: string;
    opening_cash: string;
    expected_closing_cash: string;
  } | null;
  recent_invoices: BillingInvoiceRecord[];
}

export interface PatientBillingSummary {
  patient_id: string;
  account: {
    total_billed: string;
    total_paid: string;
    total_credited: string;
    available_advance: string;
    outstanding_balance: string;
  };
  charges: Array<{
    charge_id: string;
    source_type: string;
    description: string;
    quantity: string;
    unit: string;
    unit_price: string;
    net_amount: string;
    status: string;
    exception_reason: string | null;
  }>;
  invoices: BillingInvoiceRecord[];
  payments: Array<{
    payment_id: string;
    invoice_id: string;
    payment_reference: string;
    receipt_number: string | null;
    payment_method: string;
    status: string;
    amount: string;
    refunded_amount: string;
  }>;
  advances: Array<{
    advance_id: string;
    advance_reference: string;
    amount: string;
    remaining_amount: string;
    status: string;
  }>;
  refunds: Array<{
    refund_id: string;
    refund_reference: string;
    amount: string;
    status: string;
    reason: string;
  }>;
}

async function billFetch<T>(path: string, hospitalId: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("X-Hospital-ID", hospitalId);
  const method = (init?.method ?? "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
    const csrf = readCsrfToken();
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const res = await fetchWithTimeout(
    path,
    { ...init, headers, credentials: "include", cache: "no-store" },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: { message?: string } | string } | null;
    const msg =
      typeof body?.detail === "string"
        ? body.detail
        : body?.detail?.message || `Billing request failed (${res.status})`;
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export function fetchBillingDashboard(hospitalId: string): Promise<BillingDashboardData> {
  return billFetch("/api/v1/billing/dashboard", hospitalId);
}

export function fetchPatientBillingSummary(hospitalId: string, patientId: string): Promise<PatientBillingSummary> {
  return billFetch(`/api/v1/billing/patients/${patientId}/summary`, hospitalId);
}

export function fetchBillingServices(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return billFetch("/api/v1/billing/services", hospitalId);
}

export function createBillingService(
  hospitalId: string,
  payload: { service_code: string; display_name: string; category: string },
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/services", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function setServicePrice(
  hospitalId: string,
  payload: { service_id: string; unit_price: string; department_id?: string | null; doctor_id?: string | null },
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/service-prices", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function setMedicationPrice(
  hospitalId: string,
  payload: { product_id: string; batch_id?: string | null; selling_price: string; mrp_limit?: string | null; dispensing_unit?: string },
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/medication-prices", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createInvoice(
  hospitalId: string,
  payload: { patient_id: string; charge_ids: string[]; invoice_type?: string },
  idempotencyKey: string,
): Promise<BillingInvoiceRecord> {
  return billFetch("/api/v1/billing/invoices", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function requestInvoiceDiscount(
  hospitalId: string,
  invoiceId: string,
  payload: { discount_type: "fixed" | "percentage"; requested_value: string; reason: string },
): Promise<{ discount_id: string; computed_amount: string; status: string }> {
  return billFetch(`/api/v1/billing/invoices/${invoiceId}/discounts`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function reviewDiscount(
  hospitalId: string,
  discountId: string,
  approve: boolean,
): Promise<{ discount_id: string; status: string }> {
  return billFetch(`/api/v1/billing/discounts/${discountId}/review`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approve }),
  });
}

export function collectPayment(
  hospitalId: string,
  payload: { invoice_id: string; payment_method: string; amount: string; shift_id?: string | null; simulate_pending?: boolean },
  idempotencyKey: string,
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/payments", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function confirmPaymentWebhook(
  hospitalId: string,
  payload: { provider_event_id: string; payment_id: string; provider_status: string; amount: string },
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/payments/webhook", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider_name: "fake_local", event_type: "payment.captured", ...payload }),
  });
}

export function fetchShifts(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return billFetch("/api/v1/billing/shifts", hospitalId);
}

export function openCashierShift(hospitalId: string, opening_cash: string): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/shifts/open", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ opening_cash }),
  });
}

export function closeCashierShift(
  hospitalId: string,
  shiftId: string,
  actual_counted_cash: string,
  variance_explanation?: string,
): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/shifts/${shiftId}/close`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ actual_counted_cash, variance_explanation }),
  });
}

export function fetchRefunds(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return billFetch("/api/v1/billing/refunds", hospitalId);
}

export function requestRefund(
  hospitalId: string,
  payload: { payment_id: string; amount: string; reason: string; shift_id?: string | null },
  idempotencyKey: string,
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/refunds", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function reviewRefund(hospitalId: string, refundId: string, approve: boolean): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/refunds/${refundId}/review`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approve }),
  });
}

export function runBillingReconciliation(hospitalId: string): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/reconciliation", hospitalId, { method: "POST" });
}

export function queryStaffBillingVoice(
  hospitalId: string,
  transcript: string,
  language: string = "en-IN",
): Promise<{ response_text: string; read_only: boolean; action_blocked: boolean }> {
  return billFetch("/api/v1/billing/voice-query", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transcript, language }),
  });
}

export async function fetchPatientTrackingBilling(trackingSession: string): Promise<{
  appointment_id: string;
  charges: Array<{ charge_id: string; source_type: string; description: string; quantity: string; unit: string; net_amount: string; status: string }>;
  invoices: BillingInvoiceRecord[];
  payments: Array<{ payment_id: string; payment_reference: string; receipt_number: string | null; payment_method: string; status: string; amount: string }>;
  refunds?: Array<{ refund_id: string; refund_reference: string; amount: string; status: string }>;
}> {
  const res = await fetchWithTimeout(
    "/api/v1/billing/patient/summary",
    { headers: { "X-Tracking-Session": trackingSession }, cache: "no-store" },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) throw new Error("Unable to load patient billing summary.");
  return (await res.json()) as {
    appointment_id: string;
    charges: Array<{ charge_id: string; source_type: string; description: string; quantity: string; unit: string; net_amount: string; status: string }>;
    invoices: BillingInvoiceRecord[];
    payments: Array<{ payment_id: string; payment_reference: string; receipt_number: string | null; payment_method: string; status: string; amount: string }>;
    refunds?: Array<{ refund_id: string; refund_reference: string; amount: string; status: string }>;
  };
}

export function fetchGatewayStatus(hospitalId: string): Promise<{
  payment_provider: string;
  payment_mode: string;
  online_enabled: boolean;
  cash_enabled: boolean;
  test_simulation_allowed: boolean;
}> {
  return billFetch("/api/v1/billing/gateway-status", hospitalId);
}

export function createPaymentOrder(
  hospitalId: string,
  payload: { invoice_id: string; payment_method: string; amount: string },
  idempotencyKey: string,
): Promise<Record<string, unknown>> {
  return billFetch("/api/v1/billing/payments/order", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function confirmRefund(hospitalId: string, refundId: string, shiftId?: string | null): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/refunds/${refundId}/confirm`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ shift_id: shiftId ?? null }),
  });
}

export function failRefund(hospitalId: string, refundId: string, reason: string): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/refunds/${refundId}/fail`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
}

export function recordCashDrawerMovement(
  hospitalId: string,
  shiftId: string,
  payload: { movement_type: "cash_addition" | "cash_removal"; amount: string; notes: string },
): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/shifts/${shiftId}/movements`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function reviewClosedShift(hospitalId: string, shiftId: string): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/shifts/${shiftId}/review`, hospitalId, { method: "POST" });
}

export function fetchReconciliationExceptions(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return billFetch("/api/v1/billing/reconciliation/exceptions", hospitalId);
}

export function resolveReconciliationException(
  hospitalId: string,
  exceptionId: string,
  payload: { status: string; resolution_note: string },
): Promise<Record<string, unknown>> {
  return billFetch(`/api/v1/billing/reconciliation/exceptions/${exceptionId}/resolve`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function createPatientPaymentOrder(
  trackingSession: string,
  payload: { invoice_id: string; payment_method: string; amount: string },
  idempotencyKey: string,
): Promise<Record<string, unknown>> {
  const res = await fetchWithTimeout(
    "/api/v1/billing/patient/payments/order",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Tracking-Session": trackingSession, "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(payload),
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error((err?.detail?.message as string) || "Unable to start online payment.");
  }
  return (await res.json()) as Record<string, unknown>;
}
