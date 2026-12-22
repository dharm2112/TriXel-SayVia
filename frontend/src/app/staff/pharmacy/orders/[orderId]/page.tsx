"use client";

import { use, useCallback, useContext, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, ClipboardCheck, PackageCheck, ShieldCheck } from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  dispensePharmacyOrder,
  fetchPharmacyOrder,
  preparePharmacyOrder,
  requestPharmacyClarification,
  verifyPharmacyPatient,
  type PharmacyOrderDetail,
} from "@/lib/pharmacy-api";
import { reserveOrderInventory } from "@/lib/inventory-api";

function PharmacyOrderDetailInner({ orderId }: { orderId: string }) {
  const workspace = useContext(StaffWorkspaceContext);
  const [order, setOrder] = useState<PharmacyOrderDetail | null>(null);
  const [verifyMethod, setVerifyMethod] = useState("mrn_and_dob");
  const [prepQtys, setPrepQtys] = useState<Record<string, string>>({});
  const [prepVerified, setPrepVerified] = useState<Record<string, boolean>>({});
  const [supplyQtys, setSupplyQtys] = useState<Record<string, string>>({});
  const [scannedBarcodes, setScannedBarcodes] = useState<Record<string, string>>({});
  const handoverKeyRef = useRef<string>("");
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  const [showClarModal, setShowClarModal] = useState(false);
  const [clarReason, setClarReason] = useState("missing_quantity");
  const [clarNote, setClarNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const hospitalId = workspace?.hospitalId ?? "";

  const loadOrder = useCallback(async () => {
    if (!hospitalId) return;
    setErrorMsg(null);
    try {
      const res = await fetchPharmacyOrder(hospitalId, orderId);
      setOrder(res);
      const initPrep: Record<string, string> = {};
      const initVer: Record<string, boolean> = {};
      const initSup: Record<string, string> = {};
      for (const it of res.items) {
        initPrep[it.pharmacy_order_item_id] = it.preparing_quantity !== "0.0000" ? it.preparing_quantity : (it.remaining_quantity ?? "0");
        initVer[it.pharmacy_order_item_id] = Boolean(it.preparation_verified);
        initSup[it.pharmacy_order_item_id] = it.remaining_quantity ?? "0";
      }
      setPrepQtys(initPrep);
      setPrepVerified(initVer);
      setSupplyQtys(initSup);
      handoverKeyRef.current = `disp-${res.pharmacy_order_id}-v${res.record_version}-${crypto.randomUUID()}`;
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load pharmacy order.");
    }
  }, [hospitalId, orderId]);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void fetchPharmacyOrder(hospitalId, orderId)
      .then((res) => {
        if (cancelled) return;
        setOrder(res);
        const initPrep: Record<string, string> = {};
        const initVer: Record<string, boolean> = {};
        const initSup: Record<string, string> = {};
        for (const it of res.items) {
          initPrep[it.pharmacy_order_item_id] = it.preparing_quantity !== "0.0000" ? it.preparing_quantity : (it.remaining_quantity ?? "0");
          initVer[it.pharmacy_order_item_id] = Boolean(it.preparation_verified);
          initSup[it.pharmacy_order_item_id] = it.remaining_quantity ?? "0";
        }
        setPrepQtys(initPrep);
        setPrepVerified(initVer);
        setSupplyQtys(initSup);
        handoverKeyRef.current = `disp-${res.pharmacy_order_id}-v${res.record_version}-${crypto.randomUUID()}`;
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load pharmacy order.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, orderId]);

  if (!workspace?.identity) return null;

  const handleVerifyPatient = async () => {
    if (!workspace.hospitalId || !order) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const updated = await verifyPharmacyPatient(workspace.hospitalId, order.pharmacy_order_id, {
        verification_method: verifyMethod,
      });
      setOrder(updated);
      setNotice("Patient identity verified for medication handover.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Verification failed.");
    } finally {
      setBusy(false);
    }
  };

  const handlePrepare = async (markReady: boolean) => {
    if (!workspace.hospitalId || !order) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const updated = await preparePharmacyOrder(workspace.hospitalId, order.pharmacy_order_id, {
        items: order.items.map((it) => ({
          pharmacy_order_item_id: it.pharmacy_order_item_id,
          preparing_quantity: prepQtys[it.pharmacy_order_item_id] ?? "0",
          preparation_verified: Boolean(prepVerified[it.pharmacy_order_item_id]),
        })),
        mark_ready: markReady,
      });
      setOrder(updated);
      setNotice(markReady ? "Order marked ready for collection." : "Preparation quantities saved.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Preparation failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleDispenseConfirm = async () => {
    if (!workspace.hospitalId || !order) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const itemsToSupply = order.items
        .filter((it) => Number(supplyQtys[it.pharmacy_order_item_id] ?? 0) > 0 && it.quantity_unit)
        .map((it) => ({
          pharmacy_order_item_id: it.pharmacy_order_item_id,
          supplied_quantity: supplyQtys[it.pharmacy_order_item_id],
          quantity_unit: it.quantity_unit as string,
          medication_identity_reference: it.medication_name,
          ...(scannedBarcodes[it.pharmacy_order_item_id]?.trim()
            ? { scanned_barcode: scannedBarcodes[it.pharmacy_order_item_id].trim() }
            : {}),
        }));
      const idempKey = handoverKeyRef.current || `disp-${order.pharmacy_order_id}-v${order.record_version}`;
      const updated = await dispensePharmacyOrder(workspace.hospitalId, order.pharmacy_order_id, idempKey, {
        expected_record_version: order.record_version,
        confirm_handover: true,
        verification_method: order.verification_method ?? verifyMethod,
        items: itemsToSupply,
      });
      setOrder(updated);
      setShowConfirmModal(false);
      setNotice(`Handover recorded. Order status: ${updated.fulfillment_status.toUpperCase()}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Dispensing failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleClarificationSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workspace.hospitalId || !order) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await requestPharmacyClarification(workspace.hospitalId, order.pharmacy_order_id, {
        reason_category: clarReason,
        explanation: clarNote,
      });
      setShowClarModal(false);
      setClarNote("");
      await loadOrder();
      setNotice("Clarification request sent to prescribing doctor.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not send clarification.");
    } finally {
      setBusy(false);
    }
  };

  const handleReserveStock = async () => {
    if (!workspace.hospitalId || !order) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await reserveOrderInventory(workspace.hospitalId, order.pharmacy_order_id);
      await loadOrder();
      setNotice("FEFO inventory stock reserved for this order.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not reserve stock.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4">
        <div>
          <Link href="/staff/pharmacy" className="text-xs font-semibold text-[#0E5888] hover:underline">
            ← Back to Pharmacy Worklist
          </Link>
          <h1 className="mt-1 text-xl font-bold text-slate-900">
            {order ? `${order.pharmacy_reference} · Rx ${order.prescription_reference} (v${order.approved_version})` : "Loading order…"}
          </h1>
          {order && (
            <p className="text-xs text-slate-500">
              Prescriber: {order.doctor.display_name} ({order.doctor.department_name}) · Status:{" "}
              <strong className="uppercase text-slate-800">{order.fulfillment_status.replaceAll("_", " ")}</strong>
            </p>
          )}
        </div>
        {order && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setShowClarModal(true)}
              className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-900"
            >
              Request Clarification
            </button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {order && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Patient Verification Card */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <ShieldCheck className="h-4 w-4 text-[#0E5888]" />
              Patient Handover Verification
            </div>
            <div className="rounded-xl bg-slate-50 p-3 text-xs space-y-1">
              <div><strong>Name:</strong> {order.patient.full_name}</div>
              <div><strong>MRN:</strong> {order.patient.medical_record_number ?? "Pending"}</div>
              <div><strong>DOB / Age:</strong> {order.patient.date_of_birth ?? (order.patient.reported_age_years ? `${order.patient.reported_age_years}y` : "Not recorded")}</div>
              <div><strong>Identity Status:</strong> {order.patient.identity_verification_status}</div>
            </div>
            {order.patient_verified ? (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                Verified via {order.verification_method}
              </div>
            ) : (
              <div className="space-y-2">
                <select
                  aria-label="Verification method"
                  value={verifyMethod}
                  onChange={(e) => setVerifyMethod(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
                >
                  <option value="mrn_and_dob">MRN + Date of Birth</option>
                  <option value="photo_id">Government Photo ID</option>
                  <option value="authorized_caregiver">Authorized Caregiver</option>
                </select>
                <button
                  type="button"
                  disabled={busy}
                  onClick={handleVerifyPatient}
                  className="w-full rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
                >
                  Confirm Patient Identity
                </button>
              </div>
            )}

            {order.dispenses.length > 0 && (
              <div className="border-t border-slate-200 pt-3 space-y-2">
                <h3 className="text-xs font-bold text-slate-700">Dispense Receipts</h3>
                <ul className="space-y-1.5 text-xs">
                  {order.dispenses.map((d) => (
                    <li key={d.dispense_id} className="rounded-lg bg-slate-50 p-2 border border-slate-100">
                      <div className="font-mono font-semibold">{d.receipt_reference}</div>
                      <div className="text-[11px] text-slate-500">
                        {d.items.map((di) => `${di.supplied_quantity} ${di.quantity_unit}`).join(", ")}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* Medications & Dispensing */}
          <section className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <PackageCheck className="h-4 w-4 text-[#0E5888]" />
              Approved Medications &amp; Quantity Accounting
            </div>

            <div className="space-y-3">
              {order.items.map((it) => (
                <div key={it.pharmacy_order_item_id} className="rounded-xl border border-slate-200 p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="text-sm font-bold text-slate-900">{it.medication_name}</span>{" "}
                      <span className="text-xs text-slate-600">
                        {it.formulation ?? ""} {it.strength ?? ""}{it.strength_unit ?? ""}
                      </span>
                    </div>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                      {it.fulfillment_status.replaceAll("_", " ")}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600">
                    {it.frequency ?? ""} {it.timing ? `(${it.timing})` : ""} · {it.duration ?? ""} {it.duration_unit ?? ""} ·{" "}
                    {it.patient_instructions ?? "Follow clinician instructions"}
                  </p>

                  {it.prescribed_quantity === null || !it.quantity_unit ? (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900 flex items-center gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      Missing clinician-authorized supply quantity/unit. Request clarification before dispensing.
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs pt-1 items-end">
                      <div>
                        <div className="text-[11px] text-slate-500">Prescribed</div>
                        <div className="font-semibold">{it.prescribed_quantity} {it.quantity_unit}</div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Supplied</div>
                        <div className="font-semibold">{it.supplied_quantity} {it.quantity_unit}</div>
                      </div>
                      <div>
                        <div className="text-[11px] text-slate-500">Remaining</div>
                        <div className="font-bold text-[#0E5888]">{it.remaining_quantity} {it.quantity_unit}</div>
                      </div>
                      <label className="block">
                        <span className="text-[11px] text-slate-500">Preparing</span>
                        <input
                          type="text"
                          value={prepQtys[it.pharmacy_order_item_id] ?? "0"}
                          onChange={(e) => setPrepQtys((p) => ({ ...p, [it.pharmacy_order_item_id]: e.target.value }))}
                          className="mt-0.5 w-full rounded-lg border border-slate-200 px-2 py-1 text-xs"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[11px] text-slate-500">Handover Now</span>
                        <input
                          type="text"
                          value={supplyQtys[it.pharmacy_order_item_id] ?? "0"}
                          onChange={(e) => {
                            setSupplyQtys((p) => ({ ...p, [it.pharmacy_order_item_id]: e.target.value }));
                            handoverKeyRef.current = `disp-${order.pharmacy_order_id}-v${order.record_version}-${crypto.randomUUID()}`;
                          }}
                          className="mt-0.5 w-full rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold"
                        />
                      </label>
                      <label className="col-span-2 sm:col-span-3 inline-flex items-center gap-2 pt-1 text-xs font-medium text-slate-700">
                        <input
                          type="checkbox"
                          checked={Boolean(prepVerified[it.pharmacy_order_item_id])}
                          onChange={(e) => setPrepVerified((p) => ({ ...p, [it.pharmacy_order_item_id]: e.target.checked }))}
                        />
                        Prepared &amp; verified ({it.medication_name} {it.strength ?? ""}{it.strength_unit ?? ""})
                      </label>
                      <label className="col-span-2 block">
                        <span className="text-[11px] text-slate-500">Scan Barcode (optional verify)</span>
                        <input
                          type="text"
                          placeholder={it.inventory?.barcode ?? "Product / GS1 barcode"}
                          value={scannedBarcodes[it.pharmacy_order_item_id] ?? ""}
                          onChange={(e) => setScannedBarcodes((p) => ({ ...p, [it.pharmacy_order_item_id]: e.target.value }))}
                          className="mt-0.5 w-full rounded-lg border border-slate-200 px-2 py-1 text-xs font-mono"
                        />
                      </label>
                      {it.inventory?.mapped && (
                        <div className="col-span-2 sm:col-span-5 rounded-lg border border-sky-100 bg-sky-50/70 px-3 py-2 text-[11px] text-slate-700 flex flex-wrap items-center gap-x-4 gap-y-1">
                          <span>
                            <strong>SKU:</strong> {it.inventory.sku}
                          </span>
                          <span>
                            <strong>Physical:</strong> {it.inventory.physical_quantity}
                          </span>
                          <span>
                            <strong>Reserved (Order):</strong> {it.inventory.order_reserved_quantity ?? "0"}
                          </span>
                          <span>
                            <strong>Available:</strong> {it.inventory.available_quantity}
                          </span>
                          {it.inventory.suggested_batch_number && (
                            <span>
                              <strong>FEFO Batch:</strong> {it.inventory.suggested_batch_number} (Exp:{" "}
                              {it.inventory.suggested_expiry_date ?? "N/A"} · {it.inventory.suggested_location ?? ""})
                            </span>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>

            {order.fulfillment_status !== "dispensed" &&
              order.fulfillment_status !== "cancelled" &&
              order.fulfillment_status !== "superseded" && (
                <div className="flex flex-wrap justify-end gap-2 pt-2 border-t border-slate-200">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleReserveStock()}
                    className="rounded-xl border border-cyan-300 bg-cyan-50 px-3.5 py-2 text-xs font-semibold text-cyan-900 hover:bg-cyan-100"
                  >
                    Reserve FEFO Stock
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handlePrepare(false)}
                    className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Save Preparation
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handlePrepare(true)}
                    className="rounded-xl border border-[#0E5888] bg-sky-50 px-3.5 py-2 text-xs font-semibold text-[#0E5888]"
                  >
                    Mark Ready for Collection
                  </button>
                  <button
                    type="button"
                    disabled={busy || !order.patient_verified}
                    onClick={() => setShowConfirmModal(true)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
                  >
                    <ClipboardCheck className="h-3.5 w-3.5" /> Confirm &amp; Dispense
                  </button>
                </div>
              )}
          </section>
        </div>
      )}

      {showConfirmModal && order && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-slate-900">Final Medication Handover Confirmation</h2>
            <p className="text-xs text-slate-600">
              Patient: <strong>{order.patient.full_name}</strong> ({order.patient.medical_record_number ?? "—"}) · Verified via{" "}
              {order.verification_method}
            </p>
            <ul className="space-y-1 text-xs text-slate-700">
              {order.items.map((it) => (
                <li key={it.pharmacy_order_item_id}>
                  <b>{it.medication_name}</b>: Supply{" "}
                  <strong>
                    {supplyQtys[it.pharmacy_order_item_id] ?? "0"} {it.quantity_unit ?? ""}
                  </strong>
                </li>
              ))}
            </ul>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowConfirmModal(false)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={handleDispenseConfirm}
                className="rounded-lg bg-emerald-700 px-4 py-1.5 text-xs font-semibold text-white"
              >
                {busy ? "Recording…" : "Confirm Handover"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showClarModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleClarificationSubmit} className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl space-y-4">
            <h2 className="text-base font-bold text-slate-900">Request Doctor Clarification</h2>
            <select
              value={clarReason}
              onChange={(e) => setClarReason(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs"
            >
              <option value="missing_quantity">Missing authorized quantity/unit</option>
              <option value="unclear_identity">Unclear medication identity</option>
              <option value="conflicting_instructions">Conflicting dosage instructions</option>
              <option value="unavailable_product">Prescribed product unavailable</option>
            </select>
            <textarea
              required
              rows={3}
              value={clarNote}
              onChange={(e) => setClarNote(e.target.value)}
              placeholder="Describe clarification needed for prescribing doctor…"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowClarModal(false)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs">
                Cancel
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-amber-700 px-4 py-1.5 text-xs font-semibold text-white">
                Send Clarification
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

export default function PharmacyOrderDetailPage({ params }: { params: Promise<{ orderId: string }> }) {
  const { orderId } = use(params);
  return (
    <StaffWorkspace>
      <PharmacyOrderDetailInner orderId={orderId} />
    </StaffWorkspace>
  );
}
