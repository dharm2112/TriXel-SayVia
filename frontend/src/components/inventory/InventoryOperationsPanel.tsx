"use client";

import { useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  FileSpreadsheet,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import {
  approveStockAdjustment,
  closeStockCount,
  createStockAdjustment,
  createStockCount,
  createStockTransfer,
  expireOverdueReservations,
  recordQuarantineDisposition,
  rejectStockAdjustment,
  releaseOrderReservation,
  renewOrderReservation,
  updateInventoryConfig,
  type InventoryDashboardData,
  type InventoryLocationRecord,
} from "@/lib/inventory-api";

export interface InventoryOpsPanelProps {
  hospitalId: string;
  mode: "operations" | "reservations";
  dashboard: InventoryDashboardData | null;
  locations: InventoryLocationRecord[];
  counts: Array<Record<string, unknown>>;
  adjustments: Array<Record<string, unknown>>;
  transfers: Array<Record<string, unknown>>;
  recalls: Array<Record<string, unknown>>;
  reservations: Array<Record<string, unknown>>;
  movements: Array<Record<string, unknown>>;
  cutover: {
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
  } | null;
  onRefresh: () => Promise<void>;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function InventoryOperationsPanel({
  hospitalId,
  mode,
  dashboard,
  locations,
  counts,
  adjustments,
  transfers,
  recalls,
  reservations,
  movements,
  cutover,
  onRefresh,
  onError,
  onNotice,
}: InventoryOpsPanelProps) {
  const [busy, setBusy] = useState(false);

  // Stock count state
  const [countScope, setCountScope] = useState("full");
  const [countLocId, setCountLocId] = useState("");
  const [countedMap, setCountedMap] = useState<Record<string, string>>({});

  // Adjustment state
  const [adjProdId, setAdjProdId] = useState("");
  const [adjBatchId, setAdjBatchId] = useState("");
  const [adjLocId, setAdjLocId] = useState("");
  const [adjCat, setAdjCat] = useState("count_discrepancy");
  const [adjQty, setAdjQty] = useState("-1");
  const [adjReason, setAdjReason] = useState("");
  const [rejectReasonMap, setRejectReasonMap] = useState<Record<string, string>>({});

  // Transfer state
  const [trSrcLoc, setTrSrcLoc] = useState("");
  const [trDstLoc, setTrDstLoc] = useState("");
  const [trProdId, setTrProdId] = useState("");
  const [trBatchId, setTrBatchId] = useState("");
  const [trQty, setTrQty] = useState("5");
  const [trNotes, setTrNotes] = useState("");

  // Quarantine disposition state
  const [dispBatchId, setDispBatchId] = useState("");
  const [dispLocId, setDispLocId] = useState("");
  const [dispType, setDispType] = useState<"supplier_return" | "disposal">("supplier_return");
  const [dispQty, setDispQty] = useState("1");
  const [dispReason, setDispReason] = useState("");

  // Movement filter & pagination
  const [movFilterType, setMovFilterType] = useState("");
  const [movPage, setMovPage] = useState(0);
  const pageSize = 10;

  // Reservation release reason map
  const [relReasonMap, setRelReasonMap] = useState<Record<string, string>>({});

  const products = dashboard?.products ?? [];
  const allBatches = products.flatMap((p) =>
    p.batches.map((b) => ({
      ...b,
      product_id: p.product_id,
      product_name: p.product_name,
    })),
  );

  const runAction = async (fn: () => Promise<void>, successMsg: string) => {
    setBusy(true);
    onError(null);
    try {
      await fn();
      await onRefresh();
      onNotice(successMsg);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Operation failed.");
    } finally {
      setBusy(false);
    }
  };

  if (mode === "reservations") {
    return (
      <div className="space-y-6">
        {/* Cutover Readiness Card */}
        {cutover && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[#0E5888]" />
                Production Cutover Readiness &amp; Barcode Policy
              </h2>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runAction(async () => {
                      await updateInventoryConfig(hospitalId, {
                        inventory_enabled: cutover.inventory_enabled,
                        enforce_strict_mapping: true,
                        require_barcode_on_dispense: !cutover.require_barcode_on_dispense,
                      });
                    }, `Barcode verification ${!cutover.require_barcode_on_dispense ? "enabled" : "disabled"}.`)
                  }
                  className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Barcode Scan on Dispense: {cutover.require_barcode_on_dispense ? "STRICT" : "OPTIONAL"}
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="rounded-xl bg-slate-50 p-3">
                <div className="text-slate-500">Readiness</div>
                <div className={`font-bold ${cutover.ready_for_activation ? "text-emerald-700" : "text-amber-700"}`}>
                  {cutover.ready_for_activation ? "READY" : `${cutover.blockers.length} Blocker(s)`}
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <div className="text-slate-500">Active Products</div>
                <div className="font-bold text-slate-900">{cutover.metrics.active_products}</div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <div className="text-slate-500">Verified Mapped</div>
                <div className="font-bold text-slate-900">{cutover.metrics.verified_mapped_products}</div>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <div className="text-slate-500">Active Reservations</div>
                <div className="font-bold text-slate-900">{cutover.metrics.active_reservations}</div>
              </div>
            </div>
            {cutover.blockers.length > 0 && (
              <ul className="list-disc pl-5 text-xs text-amber-800 space-y-0.5">
                {cutover.blockers.map((b, i) => (
                  <li key={i}>{b}</li>
                ))}
              </ul>
            )}
          </section>
        )}

        {/* Reservation Management */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Clock className="h-4 w-4 text-[#0E5888]" />
              Order Stock Reservations &amp; Expiry Lifecycle
            </h2>
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void runAction(async () => {
                  await expireOverdueReservations(hospitalId);
                }, "Checked and expired overdue reservations.")
              }
              className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
            >
              Expire Overdue Now
            </button>
          </div>
          {reservations.length === 0 ? (
            <p className="text-xs text-slate-500">No reservations recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {reservations.map((r) => {
                const resId = String(r.reservation_id);
                const orderId = String(r.pharmacy_order_id);
                const status = String(r.status);
                const expiresAt = String(r.expires_at ?? "");
                const isActive = status === "active" || status === "partially_consumed";
                const items = Array.isArray(r.items) ? (r.items as Array<Record<string, unknown>>) : [];
                return (
                  <div key={resId} className="rounded-xl border border-slate-200 p-3 text-xs space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-mono font-semibold text-slate-900">Order {orderId.slice(0, 8)}</span>
                        <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase">
                          {status}
                        </span>
                        <span className="ml-2 text-slate-500">
                          Expires: {expiresAt ? new Date(expiresAt).toLocaleString() : "N/A"}
                        </span>
                      </div>
                      {isActive && (
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runAction(async () => {
                                await renewOrderReservation(hospitalId, orderId);
                              }, "Reservation renewed.")
                            }
                            className="rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-1 font-semibold text-indigo-900"
                          >
                            Renew
                          </button>
                          <input
                            type="text"
                            placeholder="Release reason (min 5 chars)"
                            value={relReasonMap[orderId] ?? ""}
                            onChange={(e) => setRelReasonMap((p) => ({ ...p, [orderId]: e.target.value }))}
                            className="rounded-lg border border-slate-200 px-2 py-1 text-xs"
                          />
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => {
                              const reason = (relReasonMap[orderId] ?? "").trim();
                              if (reason.length < 5) {
                                onError("Enter a release reason of at least 5 characters.");
                                return;
                              }
                              void runAction(async () => {
                                await releaseOrderReservation(hospitalId, orderId, reason);
                                setRelReasonMap((p) => ({ ...p, [orderId]: "" }));
                              }, "Reservation released.");
                            }}
                            className="rounded-lg border border-rose-300 bg-rose-50 px-2.5 py-1 font-semibold text-rose-900"
                          >
                            Release
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-3 text-[11px] text-slate-600">
                      {items.map((it) => (
                        <span key={String(it.reservation_item_id)}>
                          Reserved: <strong>{String(it.reserved_quantity)}</strong> · Consumed:{" "}
                          <strong>{String(it.consumed_quantity)}</strong> {String(it.unit)} ({String(it.status)})
                        </span>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    );
  }

  const filteredMovements = movements.filter((m) =>
    movFilterType ? String(m.movement_type) === movFilterType : true,
  );
  const pagedMovements = filteredMovements.slice(movPage * pageSize, (movPage + 1) * pageSize);

  return (
    <div className="space-y-6">
      {/* 1. Stock Counts */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <ClipboardCheck className="h-4 w-4 text-[#0E5888]" />
            Physical Stock Counts &amp; Cycle Reconciliation
          </h2>
          <div className="flex flex-wrap gap-2 text-xs">
            <select
              value={countScope}
              onChange={(e) => setCountScope(e.target.value)}
              className="rounded-lg border border-slate-200 px-2 py-1.5"
            >
              <option value="full">Full Hospital Count</option>
              <option value="location">Location Count</option>
            </select>
            {countScope === "location" && (
              <select
                value={countLocId}
                onChange={(e) => setCountLocId(e.target.value)}
                className="rounded-lg border border-slate-200 px-2 py-1.5"
              >
                <option value="">Select Location</option>
                {locations.map((l) => (
                  <option key={l.location_id} value={l.location_id}>
                    {l.code}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void runAction(async () => {
                  await createStockCount(hospitalId, {
                    scope_type: countScope,
                    location_id: countScope === "location" && countLocId ? countLocId : null,
                  });
                }, "Physical stock count started.")
              }
              className="rounded-xl bg-[#0E5888] px-3.5 py-1.5 font-semibold text-white"
            >
              Start Stock Count
            </button>
          </div>
        </div>
        <div className="space-y-3">
          {counts.map((c) => {
            const countId = String(c.count_id);
            const cStatus = String(c.status);
            const items = Array.isArray(c.items) ? (c.items as Array<Record<string, unknown>>) : [];
            return (
              <div key={countId} className="rounded-xl border border-slate-200 p-3 text-xs space-y-2">
                <div className="flex items-center justify-between">
                  <div>
                    <strong className="font-mono">{String(c.count_reference)}</strong> · Scope:{" "}
                    {String(c.scope_type)} · Status:{" "}
                    <span className="uppercase font-semibold">{cStatus}</span>
                  </div>
                  {cStatus !== "closed" && items.length > 0 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void runAction(async () => {
                          await closeStockCount(hospitalId, countId, {
                            items: items.map((it) => ({
                              count_item_id: String(it.count_item_id),
                              counted_quantity:
                                countedMap[String(it.count_item_id)] ?? String(it.expected_quantity),
                            })),
                            auto_adjust_discrepancies: true,
                            reason: "Cycle count discrepancy adjustment",
                          });
                        }, "Stock count finalized.")
                      }
                      className="rounded-lg bg-emerald-700 px-3 py-1 font-semibold text-white"
                    >
                      Submit &amp; Close Count
                    </button>
                  )}
                </div>
                <div className="grid sm:grid-cols-2 gap-2">
                  {items.map((it) => {
                    const cid = String(it.count_item_id);
                    return (
                      <div key={cid} className="flex items-center justify-between rounded-lg bg-slate-50 px-2.5 py-1.5">
                        <span>
                          Expected: <strong>{String(it.expected_quantity)}</strong>
                          {it.discrepancy_quantity !== null && it.discrepancy_quantity !== undefined && (
                            <span className="ml-2 text-amber-700">
                              Var: {String(it.discrepancy_quantity)}
                            </span>
                          )}
                        </span>
                        {cStatus !== "closed" ? (
                          <input
                            type="text"
                            placeholder={String(it.expected_quantity)}
                            value={countedMap[cid] ?? String(it.expected_quantity)}
                            onChange={(e) => setCountedMap((p) => ({ ...p, [cid]: e.target.value }))}
                            className="w-20 rounded border border-slate-300 px-2 py-0.5 text-right font-mono"
                          />
                        ) : (
                          <span>Counted: {String(it.counted_quantity ?? "0")}</span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 2. Stock Adjustments + Approval/Rejection (Separation of Duties) */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <h2 className="text-sm font-bold text-slate-900">Stock Adjustments (Dual-Control Approval)</h2>
        <div className="grid sm:grid-cols-6 gap-2 text-xs">
          <select
            value={adjProdId}
            onChange={(e) => setAdjProdId(e.target.value)}
            className="rounded-lg border border-slate-200 px-2 py-1.5"
          >
            <option value="">Product *</option>
            {products.map((p) => (
              <option key={p.product_id} value={p.product_id}>
                {p.product_name}
              </option>
            ))}
          </select>
          <select
            value={adjBatchId}
            onChange={(e) => setAdjBatchId(e.target.value)}
            className="rounded-lg border border-slate-200 px-2 py-1.5"
          >
            <option value="">Batch *</option>
            {allBatches
              .filter((b) => !adjProdId || b.product_id === adjProdId)
              .map((b) => (
                <option key={b.balance_id} value={b.batch_id}>
                  {b.batch_number} ({b.location_code})
                </option>
              ))}
          </select>
          <select
            value={adjLocId}
            onChange={(e) => setAdjLocId(e.target.value)}
            className="rounded-lg border border-slate-200 px-2 py-1.5"
          >
            <option value="">Location *</option>
            {locations.map((l) => (
              <option key={l.location_id} value={l.location_id}>
                {l.code}
              </option>
            ))}
          </select>
          <select
            value={adjCat}
            onChange={(e) => setAdjCat(e.target.value)}
            className="rounded-lg border border-slate-200 px-2 py-1.5"
          >
            <option value="count_discrepancy">Count Discrepancy</option>
            <option value="damaged_stock">Damaged Stock</option>
            <option value="expired_stock">Expired Stock</option>
            <option value="authorized_write_off">Write-Off</option>
          </select>
          <input
            type="text"
            placeholder="Signed Qty (e.g. -2)"
            value={adjQty}
            onChange={(e) => setAdjQty(e.target.value)}
            className="rounded-lg border border-slate-200 px-2 py-1.5 font-mono"
          />
          <div className="flex gap-1">
            <input
              type="text"
              placeholder="Reason (min 5 chars)"
              value={adjReason}
              onChange={(e) => setAdjReason(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-2 py-1.5"
            />
            <button
              type="button"
              disabled={busy || !adjProdId || !adjBatchId || !adjLocId}
              onClick={() =>
                void runAction(async () => {
                  await createStockAdjustment(hospitalId, {
                    product_id: adjProdId,
                    batch_id: adjBatchId,
                    location_id: adjLocId,
                    category: adjCat,
                    signed_quantity: adjQty,
                    reason: adjReason,
                  });
                  setAdjReason("");
                }, "Stock adjustment requested (pending approval).")
              }
              className="rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white shrink-0"
            >
              Request
            </button>
          </div>
        </div>
        <div className="space-y-2">
          {adjustments.map((a) => {
            const aid = String(a.adjustment_id);
            const status = String(a.status);
            return (
              <div key={aid} className="rounded-xl border border-slate-200 p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <span className="font-mono font-bold mr-2">{String(a.signed_quantity)} {String(a.unit)}</span>
                  <span className="text-slate-600">{String(a.category)} · {String(a.reason)}</span>
                  <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase">
                    {status.replaceAll("_", " ")}
                  </span>
                </div>
                {status === "pending_approval" && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void runAction(async () => {
                          await approveStockAdjustment(hospitalId, aid);
                        }, "Adjustment approved.")
                      }
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-700 px-2.5 py-1 font-semibold text-white"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                    </button>
                    <input
                      type="text"
                      placeholder="Reject reason"
                      value={rejectReasonMap[aid] ?? ""}
                      onChange={(e) => setRejectReasonMap((p) => ({ ...p, [aid]: e.target.value }))}
                      className="rounded-lg border border-slate-200 px-2 py-1 text-xs"
                    />
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        const r = (rejectReasonMap[aid] ?? "").trim();
                        if (r.length < 5) {
                          onError("Enter rejection reason (min 5 chars).");
                          return;
                        }
                        void runAction(async () => {
                          await rejectStockAdjustment(hospitalId, aid, r);
                        }, "Adjustment rejected.");
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-rose-700 px-2.5 py-1 font-semibold text-white"
                    >
                      <XCircle className="h-3.5 w-3.5" /> Reject
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. Stock Transfers & Quarantine Disposition */}
      <div className="grid lg:grid-cols-2 gap-6">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <ArrowRightLeft className="h-4 w-4 text-[#0E5888]" /> Stock Transfers
          </h2>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <select value={trSrcLoc} onChange={(e) => setTrSrcLoc(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Source Location *</option>
              {locations.map((l) => <option key={l.location_id} value={l.location_id}>{l.code}</option>)}
            </select>
            <select value={trDstLoc} onChange={(e) => setTrDstLoc(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Destination Location *</option>
              {locations.map((l) => <option key={l.location_id} value={l.location_id}>{l.code}</option>)}
            </select>
            <select value={trProdId} onChange={(e) => setTrProdId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Product *</option>
              {products.map((p) => <option key={p.product_id} value={p.product_id}>{p.product_name}</option>)}
            </select>
            <select value={trBatchId} onChange={(e) => setTrBatchId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Batch *</option>
              {allBatches.filter((b) => !trProdId || b.product_id === trProdId).map((b) => (
                <option key={b.balance_id} value={b.batch_id}>{b.batch_number}</option>
              ))}
            </select>
            <input type="text" placeholder="Quantity" value={trQty} onChange={(e) => setTrQty(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5" />
            <input type="text" placeholder="Transfer notes" value={trNotes} onChange={(e) => setTrNotes(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5" />
          </div>
          <button
            type="button"
            disabled={busy || !trSrcLoc || !trDstLoc || !trProdId || !trBatchId}
            onClick={() =>
              void runAction(async () => {
                await createStockTransfer(hospitalId, {
                  source_location_id: trSrcLoc,
                  destination_location_id: trDstLoc,
                  product_id: trProdId,
                  batch_id: trBatchId,
                  quantity: trQty,
                  notes: trNotes || undefined,
                });
              }, "Stock transfer completed.")
            }
            className="rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white"
          >
            Execute Transfer
          </button>
          <div className="space-y-1 text-xs">
            {transfers.slice(0, 5).map((t) => (
              <div key={String(t.transfer_id)} className="flex justify-between border-b border-slate-100 py-1">
                <span className="font-mono">{String(t.transfer_reference)}</span>
                <span>{String(t.quantity)} {String(t.unit)} · {String(t.status)}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-600" /> Quarantine Disposition &amp; Recalls
          </h2>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <select value={dispBatchId} onChange={(e) => setDispBatchId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Batch *</option>
              {allBatches.map((b) => <option key={b.balance_id} value={b.batch_id}>{b.batch_number} ({b.batch_status})</option>)}
            </select>
            <select value={dispLocId} onChange={(e) => setDispLocId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="">Location *</option>
              {locations.map((l) => <option key={l.location_id} value={l.location_id}>{l.code}</option>)}
            </select>
            <select value={dispType} onChange={(e) => setDispType(e.target.value as "supplier_return" | "disposal")} className="rounded-lg border border-slate-200 px-2 py-1.5">
              <option value="supplier_return">Return to Supplier</option>
              <option value="disposal">Authorized Disposal</option>
            </select>
            <input type="text" placeholder="Qty" value={dispQty} onChange={(e) => setDispQty(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5" />
            <input type="text" placeholder="Disposition reason (min 5 chars)" value={dispReason} onChange={(e) => setDispReason(e.target.value)} className="col-span-2 rounded-lg border border-slate-200 px-2 py-1.5" />
          </div>
          <button
            type="button"
            disabled={busy || !dispBatchId || !dispLocId}
            onClick={() =>
              void runAction(async () => {
                await recordQuarantineDisposition(hospitalId, dispBatchId, {
                  location_id: dispLocId,
                  disposition_type: dispType,
                  quantity: dispQty,
                  reason: dispReason,
                });
                setDispReason("");
              }, "Quarantine disposition recorded.")
            }
            className="rounded-xl bg-amber-700 px-4 py-2 text-xs font-semibold text-white"
          >
            Record Quarantine Disposition
          </button>
          <div className="space-y-1 text-xs">
            {recalls.slice(0, 5).map((r) => (
              <div key={String(r.recall_id)} className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-rose-900">
                <strong>Recall ({String(r.status)}):</strong> {String(r.reason)}
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* 4. Movement Ledger with Filter & Pagination */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <FileSpreadsheet className="h-4 w-4 text-[#0E5888]" /> Immutable Stock Movement Ledger
          </h2>
          <select
            value={movFilterType}
            onChange={(e) => {
              setMovFilterType(e.target.value);
              setMovPage(0);
            }}
            className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
          >
            <option value="">All Movement Types</option>
            <option value="goods_receipt">Goods Receipt</option>
            <option value="dispensing">Dispensing</option>
            <option value="adjustment_increase">Adjustment (+)</option>
            <option value="adjustment_decrease">Adjustment (-)</option>
            <option value="transfer_out">Transfer Out</option>
            <option value="transfer_in">Transfer In</option>
            <option value="supplier_return">Supplier Return</option>
            <option value="disposal">Disposal</option>
          </select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500">
              <tr>
                <th className="py-2 pr-3">Time</th>
                <th className="py-2 pr-3">Type</th>
                <th className="py-2 pr-3">Qty</th>
                <th className="py-2 pr-3">Reference</th>
                <th className="py-2">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pagedMovements.map((m) => (
                <tr key={String(m.movement_id)}>
                  <td className="py-1.5 pr-3 text-slate-500">{new Date(String(m.created_at)).toLocaleString()}</td>
                  <td className="py-1.5 pr-3 font-medium">{String(m.movement_type)}</td>
                  <td className="py-1.5 pr-3 font-mono font-semibold">{String(m.signed_quantity)} {String(m.base_unit)}</td>
                  <td className="py-1.5 pr-3 font-mono text-[11px]">{String(m.reference_type)}</td>
                  <td className="py-1.5 text-slate-600">{String(m.reason ?? "")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>
            Showing {pagedMovements.length} of {filteredMovements.length} movements
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={movPage === 0}
              onClick={() => setMovPage((p) => Math.max(0, p - 1))}
              className="rounded border border-slate-200 px-2.5 py-1 disabled:opacity-40"
            >
              Prev
            </button>
            <button
              type="button"
              disabled={(movPage + 1) * pageSize >= filteredMovements.length}
              onClick={() => setMovPage((p) => p + 1)}
              className="rounded border border-slate-200 px-2.5 py-1 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
