import { readCsrfToken } from "@/lib/api/client";
import { DEFAULT_FETCH_TIMEOUT_MS, fetchWithTimeout } from "@/lib/fetch-utils";

export interface InventoryLocationRecord {
  location_id: string;
  code: string;
  name: string;
  location_type: string;
  rack_code: string | null;
  shelf_code: string | null;
  is_dispensable: boolean;
  is_active: boolean;
}

export interface InventoryBatchBalance {
  balance_id: string;
  batch_id: string;
  batch_number: string;
  expiry_date: string | null;
  batch_status: string;
  eligible: boolean;
  ineligible_reason: string | null;
  location_id: string;
  location_code: string;
  location_name: string;
  rack_code: string | null;
  shelf_code: string | null;
  physical_quantity: string;
  reserved_quantity: string;
  available_quantity: string;
}

export interface InventoryProductSummary {
  product_id: string;
  medication_catalog_id: string | null;
  sku: string;
  product_name: string;
  generic_name: string | null;
  brand_name: string | null;
  formulation: string;
  strength: string | null;
  strength_unit: string | null;
  manufacturer: string | null;
  barcode: string | null;
  base_unit: string;
  dispensing_unit: string;
  pack_size: string;
  reorder_threshold: string;
  reorder_quantity: string;
  mapping_verified: boolean;
  is_active: boolean;
  stock_status: string;
  physical_quantity: string;
  eligible_physical_quantity: string;
  reserved_quantity: string;
  available_quantity: string;
  quarantined_quantity: string;
  expired_quantity: string;
  recalled_quantity: string;
  damaged_quantity: string;
  in_transit_quantity: string;
  batches: InventoryBatchBalance[];
  forecast?: {
    last_7_days: string;
    last_30_days: string;
    last_90_days: string;
    avg_daily_30d: string;
    median_daily: string;
    available_quantity: string;
    estimated_days_remaining: number | null;
    confidence: string;
  };
}

export interface InventoryDashboardData {
  inventory_enabled: boolean;
  enforce_strict_mapping: boolean;
  stats: {
    active_products: number;
    available_products: number;
    out_of_stock_products: number;
    low_stock_products: number;
    critical_stock_products: number;
    active_batches: number;
    expiring_30d_batches: number;
    quarantined_batches: number;
    recalled_batches: number;
    open_reservations: number;
    open_alerts: number;
  };
  alerts: Array<{
    alert_id: string;
    product_id: string | null;
    batch_id: string | null;
    alert_type: string;
    status: string;
    message: string;
    created_at: string;
  }>;
  products: InventoryProductSummary[];
  recent_movements: Array<{
    movement_id: string;
    product_id: string;
    batch_id: string;
    location_id: string;
    movement_type: string;
    signed_quantity: string;
    base_unit: string;
    reference_type: string;
    created_at: string;
  }>;
}

export interface InventorySupplierRecord {
  supplier_id: string;
  supplier_code: string;
  name: string;
  contact_person: string | null;
  email: string | null;
  phone: string | null;
  lead_time_days: number;
  verification_status: string;
  is_active: boolean;
}

export interface PurchaseOrderRecord {
  po_id: string;
  po_reference: string;
  supplier_id: string;
  supplier_name: string;
  status: string;
  expected_delivery_date: string | null;
  currency: string;
  record_version: number;
  approved_at: string | null;
  created_at: string;
  items: Array<{
    po_item_id: string;
    product_id: string;
    ordered_quantity: string;
    received_quantity: string;
    outstanding_quantity: string;
    purchase_unit: string;
    pack_conversion_factor: string;
    unit_cost: string | null;
  }>;
}

async function invFetch<T>(path: string, hospitalId: string, init?: RequestInit): Promise<T> {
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
        : body?.detail?.message || `Inventory request failed (${res.status})`;
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export function fetchInventoryDashboard(hospitalId: string): Promise<InventoryDashboardData> {
  return invFetch("/api/v1/inventory/dashboard", hospitalId);
}

export function updateInventoryConfig(
  hospitalId: string,
  payload: {
    inventory_enabled: boolean;
    enforce_strict_mapping: boolean;
    require_barcode_on_dispense?: boolean;
    enforce_readiness_check?: boolean;
  },
): Promise<{
  hospital_id: string;
  inventory_enabled: boolean;
  enforce_strict_mapping: boolean;
  require_barcode_on_dispense?: boolean;
}> {
  return invFetch("/api/v1/inventory/config", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchCutoverReadiness(hospitalId: string): Promise<{
  ready_for_activation: boolean;
  safe_for_deactivation: boolean;
  blockers: string[];
  warnings: string[];
  inventory_enabled: boolean;
  require_barcode_on_dispense: boolean;
  metrics: {
    active_products: number;
    verified_mapped_products: number;
    active_dispensable_locations: number;
    active_reservations: number;
    open_pharmacy_orders: number;
    missing_expiry_batches: number;
    ledger_consistent: boolean;
  };
}> {
  return invFetch("/api/v1/inventory/cutover-readiness", hospitalId);
}

export function fetchInventoryLocations(hospitalId: string): Promise<InventoryLocationRecord[]> {
  return invFetch("/api/v1/inventory/locations", hospitalId);
}

export function createInventoryLocation(
  hospitalId: string,
  payload: { code: string; name: string; location_type: string; rack_code?: string; shelf_code?: string },
): Promise<InventoryLocationRecord> {
  return invFetch("/api/v1/inventory/locations", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchInventoryProducts(hospitalId: string, q?: string): Promise<InventoryProductSummary[]> {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return invFetch(`/api/v1/inventory/products${qs}`, hospitalId);
}

export function fetchInventoryProductDetail(hospitalId: string, productId: string): Promise<InventoryProductSummary> {
  return invFetch(`/api/v1/inventory/products/${productId}`, hospitalId);
}

export function createInventoryProduct(
  hospitalId: string,
  payload: Record<string, unknown>,
): Promise<InventoryProductSummary> {
  return invFetch("/api/v1/inventory/products", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function lookupInventoryBarcode(
  hospitalId: string,
  rawBarcode: string,
): Promise<{ product: InventoryProductSummary; matched_batch_number: string | null }> {
  return invFetch(`/api/v1/inventory/barcode/${encodeURIComponent(rawBarcode)}`, hospitalId);
}

export function issueBatchRecall(
  hospitalId: string,
  batchId: string,
  reason: string,
): Promise<{ recall_id: string; batch_id: string; batch_number: string; status: string }> {
  return invFetch(`/api/v1/inventory/batches/${batchId}/recall`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
}

export function fetchInventorySuppliers(hospitalId: string): Promise<InventorySupplierRecord[]> {
  return invFetch("/api/v1/inventory/suppliers", hospitalId);
}

export function createInventorySupplier(
  hospitalId: string,
  payload: Record<string, unknown>,
): Promise<InventorySupplierRecord> {
  return invFetch("/api/v1/inventory/suppliers", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchPurchaseOrders(hospitalId: string): Promise<PurchaseOrderRecord[]> {
  return invFetch("/api/v1/inventory/purchase-orders", hospitalId);
}

export function createPurchaseOrder(
  hospitalId: string,
  payload: Record<string, unknown>,
): Promise<PurchaseOrderRecord> {
  return invFetch("/api/v1/inventory/purchase-orders", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function approvePurchaseOrder(hospitalId: string, poId: string): Promise<PurchaseOrderRecord> {
  return invFetch(`/api/v1/inventory/purchase-orders/${poId}/approve`, hospitalId, { method: "POST" });
}

export function receivePurchaseOrderGoods(
  hospitalId: string,
  poId: string,
  payload: Record<string, unknown>,
  idempotencyKey: string,
): Promise<{ receipt_id: string; receipt_reference: string }> {
  return invFetch(`/api/v1/inventory/purchase-orders/${poId}/receive`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export function reserveOrderInventory(hospitalId: string, orderId: string): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/reservations/orders/${orderId}`, hospitalId, { method: "POST" });
}

export function renewOrderReservation(hospitalId: string, orderId: string): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/reservations/orders/${orderId}/renew`, hospitalId, { method: "POST" });
}

export function releaseOrderReservation(
  hospitalId: string,
  orderId: string,
  reason: string,
): Promise<{ pharmacy_order_id: string; released_count: number }> {
  return invFetch(`/api/v1/inventory/reservations/orders/${orderId}/release`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
}

export function expireOverdueReservations(hospitalId: string): Promise<{ expired_reservations: number; released_items: number }> {
  return invFetch("/api/v1/inventory/reservations/expire-overdue", hospitalId, { method: "POST" });
}

export function fetchReservations(hospitalId: string, status?: string): Promise<Array<Record<string, unknown>>> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return invFetch(`/api/v1/inventory/reservations${qs}`, hospitalId);
}

export function fetchBatches(hospitalId: string, status?: string): Promise<Array<Record<string, unknown>>> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return invFetch(`/api/v1/inventory/batches${qs}`, hospitalId);
}

export function fetchStockCounts(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return invFetch("/api/v1/inventory/counts", hospitalId);
}

export function createStockCount(
  hospitalId: string,
  payload: { scope_type: string; location_id?: string | null; product_id?: string | null },
): Promise<Record<string, unknown>> {
  return invFetch("/api/v1/inventory/counts", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function closeStockCount(
  hospitalId: string,
  countId: string,
  payload: {
    items: Array<{ count_item_id: string; counted_quantity: string }>;
    auto_adjust_discrepancies: boolean;
    reason: string;
  },
): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/counts/${countId}/close`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchAdjustments(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return invFetch("/api/v1/inventory/adjustments", hospitalId);
}

export function createStockAdjustment(
  hospitalId: string,
  payload: {
    product_id: string;
    batch_id: string;
    location_id: string;
    category: string;
    signed_quantity: string;
    reason: string;
  },
): Promise<Record<string, unknown>> {
  return invFetch("/api/v1/inventory/adjustments", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function approveStockAdjustment(hospitalId: string, adjustmentId: string): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/adjustments/${adjustmentId}/approve`, hospitalId, { method: "POST" });
}

export function rejectStockAdjustment(
  hospitalId: string,
  adjustmentId: string,
  reason: string,
): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/adjustments/${adjustmentId}/reject`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
}

export function fetchTransfers(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return invFetch("/api/v1/inventory/transfers", hospitalId);
}

export function createStockTransfer(
  hospitalId: string,
  payload: {
    source_location_id: string;
    destination_location_id: string;
    product_id: string;
    batch_id: string;
    quantity: string;
    notes?: string;
  },
): Promise<Record<string, unknown>> {
  return invFetch("/api/v1/inventory/transfers", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchRecalls(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return invFetch("/api/v1/inventory/recalls", hospitalId);
}

export function recordQuarantineDisposition(
  hospitalId: string,
  batchId: string,
  payload: { location_id: string; disposition_type: "supplier_return" | "disposal"; quantity: string; reason: string },
): Promise<Record<string, unknown>> {
  return invFetch(`/api/v1/inventory/batches/${batchId}/quarantine-disposition`, hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function fetchMovements(
  hospitalId: string,
  productId?: string,
  limit: number = 50,
): Promise<Array<Record<string, unknown>>> {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (productId) qs.set("product_id", productId);
  return invFetch(`/api/v1/inventory/movements?${qs.toString()}`, hospitalId);
}

export function fetchAlerts(hospitalId: string): Promise<Array<Record<string, unknown>>> {
  return invFetch("/api/v1/inventory/alerts", hospitalId);
}

export function fetchLedgerReconciliation(
  hospitalId: string,
): Promise<{ balances_checked: number; consistent: boolean; discrepancies: Array<Record<string, unknown>> }> {
  return invFetch("/api/v1/inventory/reconciliation", hospitalId);
}

export function queryInventoryVoice(
  hospitalId: string,
  transcript: string,
  language: string = "en-IN",
): Promise<{ response_text: string; read_only: boolean; action_blocked: boolean }> {
  return invFetch("/api/v1/inventory/voice-query", hospitalId, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ transcript, language }),
  });
}
