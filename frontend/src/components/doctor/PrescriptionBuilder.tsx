"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, FileDown, Plus, Search, ShieldAlert, Trash2, XCircle } from "lucide-react";

import {
  amendPrescription,
  approvePrescription,
  cancelPrescription,
  confirmPrescriptionItemReview,
  fetchPrescriptionPdfBlob,
  listEncounterPrescriptions,
  savePrescriptionDraft,
  searchMedicationCatalog,
  type MedicationCatalogItem,
  type PrescriptionItemInput,
  type PrescriptionRecord,
} from "@/lib/doctor-api";

interface PrescriptionBuilderProps {
  hospitalId: string;
  encounterId: string;
  refreshSignal?: number;
}

const EMPTY_ITEM = (): PrescriptionItemInput => ({
  medication_name: "",
  formulation: "tablet",
  strength: "",
  strength_unit: "mg",
  dose: "1",
  dose_unit: "tablet",
  route: "oral",
  frequency: "BD",
  timing: "after food",
  duration: "5",
  duration_unit: "days",
  as_needed: false,
  patient_instructions: "",
  clinician_confirmed: true,
});

export function PrescriptionBuilder({ hospitalId, encounterId, refreshSignal = 0 }: PrescriptionBuilderProps) {
  const [prescriptions, setPrescriptions] = useState<PrescriptionRecord[]>([]);
  const [activeRx, setActiveRx] = useState<PrescriptionRecord | null>(null);
  const [items, setItems] = useState<PrescriptionItemInput[]>([EMPTY_ITEM()]);
  const [catalogQuery, setCatalogQuery] = useState("");
  const [catalogResults, setCatalogResults] = useState<MedicationCatalogItem[]>([]);
  const [saving, setSaving] = useState(false);
  const [approving, setApproving] = useState(false);
  const [showPreview, setShowPreview] = useState(false);
  const [ackWarnings, setAckWarnings] = useState(false);
  const [amendReason, setAmendReason] = useState("");
  const [showAmendBox, setShowAmendBox] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [showCancelBox, setShowCancelBox] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadPrescriptions = async () => {
    try {
      const list = await listEncounterPrescriptions(hospitalId, encounterId);
      setPrescriptions(list);
      const current = list[0] ?? null;
      setActiveRx(current);
      if (current && current.items.length > 0) {
        setItems(
          current.items.map((it) => ({
            medication_catalog_id: it.medication_catalog_id,
            medication_name: it.medication_name,
            generic_name: it.generic_name,
            formulation: it.formulation,
            strength: it.strength,
            strength_unit: it.strength_unit,
            dose: it.dose,
            dose_unit: it.dose_unit,
            route: it.route,
            frequency: it.frequency,
            timing: it.timing,
            duration: it.duration,
            duration_unit: it.duration_unit,
            quantity: it.quantity,
            quantity_unit: it.quantity_unit,
            as_needed: it.as_needed,
            max_limit: it.max_limit,
            patient_instructions: it.patient_instructions,
            additional_notes: it.additional_notes,
            original_dictated_text: it.original_dictated_text,
            source_provenance: it.source_provenance,
            uncertain_flags: it.uncertain_flags,
            clinician_confirmed: it.clinician_confirmed,
          })),
        );
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load prescriptions.");
    }
  };

  useEffect(() => {
    let cancelled = false;
    void listEncounterPrescriptions(hospitalId, encounterId)
      .then((list) => {
        if (cancelled) return;
        setPrescriptions(list);
        const current = list[0] ?? null;
        setActiveRx(current);
        if (current && current.items.length > 0) {
          setItems(
            current.items.map((it) => ({
              medication_catalog_id: it.medication_catalog_id,
              medication_name: it.medication_name,
              generic_name: it.generic_name,
              formulation: it.formulation,
              strength: it.strength,
              strength_unit: it.strength_unit,
              dose: it.dose,
              dose_unit: it.dose_unit,
              route: it.route,
              frequency: it.frequency,
              timing: it.timing,
              duration: it.duration,
              duration_unit: it.duration_unit,
              quantity: it.quantity,
              quantity_unit: it.quantity_unit,
              as_needed: it.as_needed,
              max_limit: it.max_limit,
              patient_instructions: it.patient_instructions,
              additional_notes: it.additional_notes,
              original_dictated_text: it.original_dictated_text,
              source_provenance: it.source_provenance,
              uncertain_flags: it.uncertain_flags,
              clinician_confirmed: it.clinician_confirmed,
            })),
          );
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Could not load prescriptions.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, encounterId, refreshSignal]);

  const handleCatalogSearch = async (q: string) => {
    setCatalogQuery(q);
    if (!q.trim()) {
      setCatalogResults([]);
      return;
    }
    try {
      const res = await searchMedicationCatalog(hospitalId, q);
      setCatalogResults(res);
    } catch {
      setCatalogResults([]);
    }
  };

  const addFromCatalog = (cat: MedicationCatalogItem) => {
    setItems((prev) => [
      ...prev.filter((i) => i.medication_name.trim() !== ""),
      {
        ...EMPTY_ITEM(),
        medication_catalog_id: cat.catalog_id,
        medication_name: cat.generic_name,
        generic_name: cat.generic_name,
        formulation: cat.available_formulations[0] ?? "tablet",
        strength: cat.available_strengths[0] ?? "",
        strength_unit: cat.default_unit || "mg",
      },
    ]);
    setCatalogQuery("");
    setCatalogResults([]);
  };

  const updateItem = (idx: number, patch: Partial<PrescriptionItemInput>) => {
    setItems((prev) => prev.map((it, i) => (i === idx ? { ...it, ...patch } : it)));
  };

  const handleSaveDraft = async () => {
    const nonEmpty = items.filter((i) => i.medication_name.trim() !== "");
    if (nonEmpty.length === 0) {
      setErrorMsg("Add at least one medication before saving draft.");
      return;
    }
    setSaving(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const saved = await savePrescriptionDraft(hospitalId, encounterId, {
        prescription_id: activeRx && (activeRx.status === "draft" || activeRx.status === "awaiting_review") ? activeRx.prescription_id : null,
        expected_record_version: activeRx && (activeRx.status === "draft" || activeRx.status === "awaiting_review") ? activeRx.record_version : null,
        items: nonEmpty,
      });
      setActiveRx(saved);
      setNotice(`Saved draft ${saved.prescription_reference}.`);
      await loadPrescriptions();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save prescription draft.");
    } finally {
      setSaving(false);
    }
  };

  const handleApprove = async () => {
    if (!activeRx) return;
    setApproving(true);
    setErrorMsg(null);
    try {
      const approved = await approvePrescription(hospitalId, activeRx.prescription_id, {
        expected_record_version: activeRx.record_version,
        confirm: true,
        acknowledge_warnings: ackWarnings,
      });
      setActiveRx(approved);
      setShowPreview(false);
      setNotice(`Approved prescription ${approved.prescription_reference} (v${approved.current_version}).`);
      await loadPrescriptions();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setApproving(false);
    }
  };

  const handleAmend = async () => {
    if (!activeRx || amendReason.trim().length < 5) {
      setErrorMsg("Provide an amendment reason (at least 5 characters).");
      return;
    }
    setApproving(true);
    setErrorMsg(null);
    try {
      const amended = await amendPrescription(hospitalId, activeRx.prescription_id, {
        expected_record_version: activeRx.record_version,
        amendment_reason: amendReason.trim(),
        items: items.filter((i) => i.medication_name.trim() !== ""),
        acknowledge_warnings: true,
      });
      setActiveRx(amended);
      setShowAmendBox(false);
      setAmendReason("");
      setNotice(`Amended to v${amended.current_version}.`);
      await loadPrescriptions();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Amendment failed.");
    } finally {
      setApproving(false);
    }
  };

  const handleCancelRx = async () => {
    if (!activeRx || cancelReason.trim().length < 3) {
      setErrorMsg("Provide a cancellation reason.");
      return;
    }
    setErrorMsg(null);
    try {
      const cancelled = await cancelPrescription(hospitalId, activeRx.prescription_id, cancelReason.trim());
      setActiveRx(cancelled);
      setShowCancelBox(false);
      setCancelReason("");
      setNotice(`Cancelled ${cancelled.prescription_reference}.`);
      await loadPrescriptions();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Cancellation failed.");
    }
  };

  const handleDownloadPdf = async (version?: number) => {
    if (!activeRx) return;
    try {
      const blob = await fetchPrescriptionPdfBlob(hospitalId, activeRx.prescription_id, version);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${activeRx.prescription_reference}${version ? `-v${version}` : ""}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "PDF download failed.");
    }
  };

  const isLocked = activeRx?.status === "approved" || activeRx?.status === "cancelled";

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-bold text-slate-900">Digital Prescription Builder</h2>
          <p className="text-xs text-slate-500">
            {activeRx
              ? `Ref: ${activeRx.prescription_reference} · v${activeRx.current_version} · Status: ${activeRx.status.toUpperCase()}`
              : "Create a structured prescription manually or from reviewed dictation."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {activeRx && (
            <button
              type="button"
              onClick={() => handleDownloadPdf()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <FileDown className="h-3.5 w-3.5" />
              Download A4 PDF
            </button>
          )}
          {activeRx?.status === "approved" && (
            <>
              <button
                type="button"
                onClick={() => setShowAmendBox((v) => !v)}
                className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900"
              >
                Amend Prescription
              </button>
              <button
                type="button"
                onClick={() => setShowCancelBox((v) => !v)}
                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700"
              >
                Cancel Rx
              </button>
            </>
          )}
        </div>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {errorMsg}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          {notice}
        </div>
      )}

      {activeRx && activeRx.validation.blocking_errors.length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 space-y-1">
          <div className="font-semibold flex items-center gap-1">
            <XCircle className="h-3.5 w-3.5" /> Blocking validation issues:
          </div>
          <ul className="list-disc pl-4">
            {activeRx.validation.blocking_errors.map((e, idx) => (
              <li key={idx}>{e}</li>
            ))}
          </ul>
        </div>
      )}

      {activeRx && activeRx.validation.warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 space-y-1">
          <div className="font-semibold flex items-center gap-1">
            <ShieldAlert className="h-3.5 w-3.5" /> Clinical &amp; Dictation Warnings:
          </div>
          <ul className="list-disc pl-4">
            {activeRx.validation.warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {(!isLocked || showAmendBox) && (
        <div className="relative">
          <div className="flex items-center gap-2">
            <Search className="h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={catalogQuery}
              onChange={(e) => handleCatalogSearch(e.target.value)}
              placeholder="Search hospital medication catalog…"
              className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs focus:border-[#0E5888] focus:outline-none"
            />
          </div>
          {catalogResults.length > 0 && (
            <ul className="absolute z-10 mt-1 w-full rounded-xl border border-slate-200 bg-white shadow-lg max-h-44 overflow-auto">
              {catalogResults.map((c) => (
                <li key={c.catalog_id}>
                  <button
                    type="button"
                    onClick={() => addFromCatalog(c)}
                    className="w-full text-left px-3 py-2 text-xs hover:bg-slate-50 flex justify-between"
                  >
                    <span className="font-semibold text-slate-900">{c.generic_name}</span>
                    <span className="text-slate-500">{c.available_strengths.join(", ")}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="space-y-3">
        {items.map((item, idx) => (
          <div key={idx} className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-slate-700">#{idx + 1}</span>
                {item.uncertain_flags && item.uncertain_flags.length > 0 && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                    <AlertTriangle className="h-3 w-3" /> Check: {item.uncertain_flags.join(", ")}
                  </span>
                )}
              </div>
              {(!isLocked || showAmendBox) && items.length > 1 && (
                <button
                  type="button"
                  onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
                  className="text-xs text-slate-400 hover:text-rose-600"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-xs">
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.medication_name}
                onChange={(e) =>
                  updateItem(idx, {
                    medication_name: e.target.value,
                    clinician_confirmed: item.uncertain_flags?.length ? false : item.clinician_confirmed,
                  })
                }
                placeholder="Medication name *"
                className="col-span-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.strength ?? ""}
                onChange={(e) =>
                  updateItem(idx, {
                    strength: e.target.value,
                    clinician_confirmed: item.uncertain_flags?.length ? false : item.clinician_confirmed,
                  })
                }
                placeholder="Strength (e.g. 500)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.strength_unit ?? ""}
                onChange={(e) =>
                  updateItem(idx, {
                    strength_unit: e.target.value,
                    clinician_confirmed: item.uncertain_flags?.length ? false : item.clinician_confirmed,
                  })
                }
                placeholder="Unit (mg)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.frequency ?? ""}
                onChange={(e) => updateItem(idx, { frequency: e.target.value })}
                placeholder="Frequency (OD/BD)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.duration ?? ""}
                onChange={(e) => updateItem(idx, { duration: e.target.value })}
                placeholder="Duration (5)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-6 gap-2 text-xs">
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.quantity ?? ""}
                onChange={(e) => updateItem(idx, { quantity: e.target.value })}
                placeholder="Supply Qty (e.g. 10)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.quantity_unit ?? ""}
                onChange={(e) => updateItem(idx, { quantity_unit: e.target.value })}
                placeholder="Qty Unit (tablets)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.timing ?? ""}
                onChange={(e) => updateItem(idx, { timing: e.target.value })}
                placeholder="Timing (after food)"
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <input
                type="text"
                disabled={isLocked && !showAmendBox}
                value={item.patient_instructions ?? ""}
                onChange={(e) => updateItem(idx, { patient_instructions: e.target.value })}
                placeholder="Patient instructions"
                className="md:col-span-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
              />
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 px-1">
                <input
                  type="checkbox"
                  disabled={isLocked && !showAmendBox}
                  checked={item.as_needed}
                  onChange={(e) => updateItem(idx, { as_needed: e.target.checked })}
                />
                As needed (PRN)
              </label>
            </div>
            {item.uncertain_flags && item.uncertain_flags.length > 0 && (
              <label className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-900 px-1">
                <input
                  type="checkbox"
                  disabled={isLocked && !showAmendBox}
                  checked={Boolean(item.clinician_confirmed)}
                  onChange={async (e) => {
                    const checked = e.target.checked;
                    if (!checked) {
                      updateItem(idx, { clinician_confirmed: false });
                      return;
                    }
                    if (!activeRx || !item.item_id) {
                      setErrorMsg("Save draft first before confirming reviewed uncertain fields.");
                      return;
                    }
                    setErrorMsg(null);
                    try {
                      const updated = await confirmPrescriptionItemReview(
                        hospitalId,
                        activeRx.prescription_id,
                        item.item_id,
                        {
                          expected_record_version: activeRx.record_version,
                          reviewed_fields: item.uncertain_flags ?? [],
                        },
                      );
                      setActiveRx(updated);
                      setNotice("Server-authorized field review recorded.");
                    } catch (err) {
                      setErrorMsg(
                        err instanceof Error ? err.message : "Could not record field review.",
                      );
                    }
                  }}
                />
                Confirm reviewed uncertain fields ({item.uncertain_flags.join(", ")})
              </label>
            )}
          </div>
        ))}
      </div>

      {(!isLocked || showAmendBox) && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            onClick={() => setItems((prev) => [...prev, EMPTY_ITEM()])}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Plus className="h-3.5 w-3.5" /> Add Medication
          </button>

          {!showAmendBox && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={saving}
                onClick={handleSaveDraft}
                className="rounded-lg border border-slate-300 px-3.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                {saving ? "Saving…" : "Save Rx Draft"}
              </button>
              {activeRx && (activeRx.status === "draft" || activeRx.status === "awaiting_review") && (
                <button
                  type="button"
                  disabled={!activeRx.validation.valid}
                  onClick={() => setShowPreview(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0E5888] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#0B476E] disabled:opacity-50"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" /> Review &amp; Approve Rx
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {showAmendBox && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 space-y-2">
          <input
            type="text"
            value={amendReason}
            onChange={(e) => setAmendReason(e.target.value)}
            placeholder="Required amendment reason (min 5 characters)…"
            className="w-full rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-xs"
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowAmendBox(false)} className="text-xs text-slate-600 px-2 py-1">
              Cancel
            </button>
            <button
              type="button"
              disabled={approving}
              onClick={handleAmend}
              className="rounded-lg bg-amber-700 px-3 py-1.5 text-xs font-semibold text-white"
            >
              Confirm Amendment
            </button>
          </div>
        </div>
      )}

      {showCancelBox && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 space-y-2">
          <input
            type="text"
            value={cancelReason}
            onChange={(e) => setCancelReason(e.target.value)}
            placeholder="Required cancellation reason…"
            className="w-full rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs"
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowCancelBox(false)} className="text-xs text-slate-600 px-2 py-1">
              Back
            </button>
            <button
              type="button"
              onClick={handleCancelRx}
              className="rounded-lg bg-rose-700 px-3 py-1.5 text-xs font-semibold text-white"
            >
              Confirm Cancellation
            </button>
          </div>
        </div>
      )}

      {showPreview && activeRx && (
        <div className="rounded-xl border-2 border-[#0E5888] bg-sky-50/40 p-4 space-y-3">
          <h3 className="text-xs font-bold text-slate-900">Confirm &amp; Issue Prescription ({activeRx.prescription_reference})</h3>
          <ul className="space-y-1 text-xs text-slate-700">
            {activeRx.items.map((it, idx) => (
              <li key={idx}>
                {idx + 1}. <b>{it.medication_name}</b> {it.strength ?? ""}{it.strength_unit ?? ""} — {it.as_needed ? "As needed (PRN)" : it.frequency} for {it.duration ?? "-"} {it.duration_unit ?? ""} ({it.timing ?? ""})
              </li>
            ))}
          </ul>
          {activeRx.validation.warnings.length > 0 && (
            <label className="flex items-center gap-2 text-xs text-amber-900 font-medium">
              <input type="checkbox" checked={ackWarnings} onChange={(e) => setAckWarnings(e.target.checked)} />
              I have reviewed and acknowledge the clinical warnings above.
            </label>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowPreview(false)}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700"
            >
              Back to Edit
            </button>
            <button
              type="button"
              disabled={approving || (activeRx.validation.warnings.length > 0 && !ackWarnings)}
              onClick={handleApprove}
              className="rounded-lg bg-emerald-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              {approving ? "Approving…" : "Approve & Issue Prescription"}
            </button>
          </div>
        </div>
      )}

      {prescriptions.length > 0 && activeRx && activeRx.versions.length > 0 && (
        <div className="border-t border-slate-200 pt-3">
          <div className="text-xs font-bold text-slate-700 mb-1.5">Immutable Version History</div>
          <div className="flex flex-wrap gap-2">
            {activeRx.versions.map((v) => (
              <button
                key={v.version_id}
                type="button"
                onClick={() => handleDownloadPdf(v.version_number)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
              >
                <FileDown className="h-3 w-3" /> v{v.version_number} ({v.status_at_version})
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
