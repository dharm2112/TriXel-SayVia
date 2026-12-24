"use client";

import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

async function adminFetch<T>(path: string, hospitalId: string, init: RequestInit = {}): Promise<T> {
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
    const msg = body?.detail?.message || body?.detail || `Admin request failed (${res.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return (await res.json()) as T;
}

export interface AdminOverviewResponse {
  freshness_timestamp: string;
  metric_definitions: Record<string, { name: string; definition: string; source_tables: string; permission: string }>;
  open_admin_alerts: number;
  operations?: {
    range: { key: string; timezone: string; start_date: string; end_date: string };
    patients: { total_registered: number; unique_patients: number; new_patients: number; returning_patients: number };
    appointments: {
      total_scheduled: number;
      booked_in_period: number;
      completed: number;
      cancelled: number;
      no_show: number;
      waiting: number;
      checked_in: number;
      in_progress: number;
      completion_rate_pct: number | null;
      cancellation_rate_pct: number | null;
      no_show_rate_pct: number | null;
      utilization_pct: number | null;
      scheduled_growth_pct: number | null;
    };
    queue_and_wait: { avg_wait_minutes: number | null; median_wait_minutes: number | null; p90_wait_minutes: number | null; avg_consultation_minutes: number | null };
    workforce: { active_doctors: number; scheduled_shifts_today: number; pending_leave_requests: number; approved_leave_today: number };
    department_workload: Array<{ department_name: string; scheduled: number; completed: number; cancelled: number }>;
    hourly_arrivals: Array<{ hour: number; count: number }>;
  };
  finance?: {
    gross_invoiced: string;
    approved_discounts_and_credits: string;
    net_invoiced: string;
    external_collections: string;
    cash_collections: string;
    digital_collections: string;
    advances_received: string;
    advance_applied: string;
    confirmed_refunds: string;
    net_retained_collections: string;
    outstanding_receivables: string;
    collections_growth_pct: number | null;
    charges_by_category: Record<string, string>;
    receivable_aging: Record<string, string>;
    operational: { open_cashier_shifts: number; pending_payments: number; pending_refunds: number; latest_reconciliation_status: string };
  };
  pharmacy_inventory?: {
    pharmacy: { pending_orders: number; ready_for_collection: number; partially_dispensed: number; completed_dispensed: number; open_clarifications: number };
    inventory: { active_products: number; low_stock_products: number; out_of_stock_products: number; expiring_batches_30d: number; recalled_batches: number; active_reservations: number; pending_purchase_orders: number };
  };
  laboratory?: {
    orders_total: number;
    investigations_total: number;
    awaiting_registration: number;
    in_progress: number;
    pending_review: number;
    released_reports: number;
    amendments_pending: number;
    recollection_requests: number;
    unacknowledged_alerts: number;
    scheduled_diagnostic_appointments: number;
    active_diagnostic_resources: number;
    avg_turnaround_minutes: number | null;
  };
}

export function fetchAdminOverview(
  hospitalId: string,
  params?: { date_range?: string; department_id?: string },
): Promise<AdminOverviewResponse> {
  const sp = new URLSearchParams();
  if (params?.date_range) sp.set("date_range", params.date_range);
  if (params?.department_id) sp.set("department_id", params.department_id);
  const qs = sp.toString() ? `?${sp.toString()}` : "";
  return adminFetch(`/api/v1/admin/overview${qs}`, hospitalId);
}

export function fetchHospitalSettings(hospitalId: string): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/settings", hospitalId);
}

export function previewHospitalSettings(hospitalId: string, payload: Record<string, unknown>): Promise<{ changes: Record<string, unknown>; future_appointments_count: number; warnings: string[] }> {
  return adminFetch("/api/v1/admin/settings/preview", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function updateHospitalSettings(hospitalId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/settings", hospitalId, { method: "PATCH", body: JSON.stringify(payload) });
}

export function rollbackHospitalSettings(hospitalId: string, versionNumber: number): Promise<Record<string, unknown>> {
  return adminFetch(`/api/v1/admin/settings/rollback/${versionNumber}`, hospitalId, { method: "POST", body: "{}" });
}

export function fetchAdminDepartments(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/departments", hospitalId);
}

export function upsertAdminDepartment(hospitalId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/departments", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchAdminDoctors(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/doctors", hospitalId);
}

export function upsertAdminDoctor(hospitalId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/doctors", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchAdminStaff(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/staff", hospitalId);
}

export function onboardAdminStaff(hospitalId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/staff", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function patchAdminStaff(hospitalId: string, membershipId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch(`/api/v1/admin/staff/${membershipId}`, hospitalId, { method: "PATCH", body: JSON.stringify(payload) });
}

export function fetchRolesMatrix(hospitalId: string): Promise<Array<{ role: string; permissions: string[] }>> {
  return adminFetch("/api/v1/admin/roles", hospitalId);
}

export function fetchStaffShifts(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/shifts", hospitalId);
}

export function createStaffShift(hospitalId: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/shifts", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchLeaveRequests(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/leaves", hospitalId);
}

export function submitLeaveRequest(hospitalId: string, payload: { start_date: string; end_date: string; reason: string }): Promise<Record<string, unknown>> {
  return adminFetch("/api/v1/admin/leaves", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function reviewLeaveRequest(hospitalId: string, leaveId: string, payload: { status: string; review_note?: string }): Promise<Record<string, unknown>> {
  return adminFetch(`/api/v1/admin/leaves/${leaveId}/review`, hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchAdminAlerts(hospitalId: string, sync = false): Promise<Array<Record<string, unknown>>> {
  return adminFetch(`/api/v1/admin/alerts${sync ? "?sync=true" : ""}`, hospitalId);
}

export function actionAdminAlert(hospitalId: string, alertId: string, payload: { action: string; resolution_note?: string }): Promise<Record<string, unknown>> {
  return adminFetch(`/api/v1/admin/alerts/${alertId}`, hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function fetchAuditHistory(hospitalId: string, action?: string): Promise<Array<Record<string, unknown>>> {
  const qs = action ? `?action=${encodeURIComponent(action)}` : "";
  return adminFetch(`/api/v1/admin/audit${qs}`, hospitalId);
}

export function fetchAdminNotifications(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/notifications", hospitalId);
}

export function retryAdminNotification(hospitalId: string, outboxId: string): Promise<Record<string, unknown>> {
  return adminFetch(`/api/v1/admin/notifications/${outboxId}/retry`, hospitalId, { method: "POST", body: "{}" });
}

export function fetchExportJobs(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return adminFetch("/api/v1/admin/exports", hospitalId);
}

export function createExportJob(
  hospitalId: string,
  payload: { report_type: string; export_format: string; date_range?: string },
): Promise<{ job_id: string; status: string; row_count: number }> {
  return adminFetch("/api/v1/admin/exports", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}

export function queryAdminAiAssistant(
  hospitalId: string,
  payload: { transcript: string; language?: string },
): Promise<{ intent: Record<string, unknown>; response_text: string; data: unknown }> {
  return adminFetch("/api/v1/admin/ai-assistant", hospitalId, { method: "POST", body: JSON.stringify(payload) });
}
