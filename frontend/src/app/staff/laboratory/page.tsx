"use client";

import { useCallback, useContext, useEffect, useState } from "react";
import { AlertTriangle, Calendar, CheckCircle2, ClipboardCheck, FlaskConical, RefreshCw, ShieldCheck, TestTube2 } from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import {
  acknowledgeLabAlertApi,
  cancelDiagnosticAppointment,
  createLabCatalogService,
  createLabResource,
  fetchDiagnosticAppointments,
  fetchLabAlerts,
  fetchLabCatalog,
  fetchLabDashboard,
  fetchLabOrders,
  fetchLabResources,
  registerLabSpecimen,
  rejectLabSpecimen,
  releaseLabReport,
  requestReportAmendment,
  rescheduleDiagnosticAppointment,
  reviewLabResult,
  reviewReportAmendment,
  saveLabResultDraft,
  scheduleDiagnosticAppointment,
  submitLabResult,
  updateLabResource,
  type DiagnosticAppointmentRecord,
  type DiagnosticResourceRecord,
  type DiagnosticServiceRecord,
  type LabOrderRecord,
} from "@/lib/laboratory-api";

type TabKey = "worklist" | "review" | "resources" | "alerts" | "catalog";

function LaboratoryPortalInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId || "";
  const [tab, setTab] = useState<TabKey>("worklist");
  const [dashboard, setDashboard] = useState<Record<string, number>>({});
  const [orders, setOrders] = useState<LabOrderRecord[]>([]);
  const [catalog, setCatalog] = useState<DiagnosticServiceRecord[]>([]);
  const [alerts, setAlerts] = useState<Array<Record<string, unknown>>>([]);
  const [resources, setResources] = useState<DiagnosticResourceRecord[]>([]);
  const [diagAppointments, setDiagAppointments] = useState<DiagnosticAppointmentRecord[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Result entry state per order_item_id
  const [compInputs, setCompInputs] = useState<Record<string, { code: string; name: string; value: string; unit: string; summary: string; abnormal: boolean }>>({});
  const [reviewComments, setReviewComments] = useState<Record<string, string>>({});
  const [amendDrafts, setAmendDrafts] = useState<Record<string, { itemId: string; summary: string; numericValue: string; reason: string }>>({});
  const [amendReviewComments, setAmendReviewComments] = useState<Record<string, string>>({});

  // Resource & scheduling form state
  const [resCode, setResCode] = useState("");
  const [resName, setResName] = useState("");
  const [resType, setResType] = useState("room");
  const [resCapacity, setResCapacity] = useState(1);
  const [resStartHr, setResStartHr] = useState(8);
  const [resEndHr, setResEndHr] = useState(20);
  const [schedOrderId, setSchedOrderId] = useState("");
  const [schedResourceId, setSchedResourceId] = useState("");
  const [schedStart, setSchedStart] = useState("");
  const [schedEnd, setSchedEnd] = useState("");
  const [calFilterResourceId, setCalFilterResourceId] = useState("");

  // Catalog form
  const [catCode, setCatCode] = useState("");
  const [catName, setCatName] = useState("");
  const [catCategory, setCatCategory] = useState("hematology");
  const [catReqSpc, setCatReqSpc] = useState(true);

  const loadAll = useCallback(async () => {
    if (!hospitalId) return;
    try {
      const [dash, ords, cat, alts, ress, appts] = await Promise.all([
        fetchLabDashboard(hospitalId),
        fetchLabOrders(hospitalId, { status: statusFilter || undefined, q: search || undefined }),
        fetchLabCatalog(hospitalId),
        fetchLabAlerts(hospitalId).catch(() => []),
        fetchLabResources(hospitalId, true).catch(() => []),
        fetchDiagnosticAppointments(hospitalId, calFilterResourceId || undefined).catch(() => []),
      ]);
      setDashboard(dash);
      setOrders(ords);
      setCatalog(cat);
      setAlerts(alts);
      setResources(ress);
      setDiagAppointments(appts);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load laboratory data.");
    }
  }, [hospitalId, statusFilter, search, calFilterResourceId]);

  useEffect(() => {
    if (!hospitalId) return;
    let cancelled = false;
    void Promise.all([
      fetchLabDashboard(hospitalId),
      fetchLabOrders(hospitalId, { status: statusFilter || undefined, q: search || undefined }),
      fetchLabCatalog(hospitalId),
      fetchLabAlerts(hospitalId).catch(() => []),
      fetchLabResources(hospitalId, true).catch(() => []),
      fetchDiagnosticAppointments(hospitalId, calFilterResourceId || undefined).catch(() => []),
    ])
      .then(([dash, ords, cat, alts, ress, appts]) => {
        if (cancelled) return;
        setDashboard(dash);
        setOrders(ords);
        setCatalog(cat);
        setAlerts(alts);
        setResources(ress);
        setDiagAppointments(appts);
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : "Failed to load laboratory data.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, statusFilter, search, calFilterResourceId]);

  const runAction = async (fn: () => Promise<void>, okText: string) => {
    setBusy(true);
    setErr(null);
    setBanner(null);
    try {
      await fn();
      setBanner(okText);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  if (!workspace?.identity) return null;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
            <FlaskConical className="h-5 w-5 text-[#0E5888]" />
            Laboratory &amp; Diagnostics Portal
          </h1>
          <p className="text-xs text-slate-500">Order worklist, specimen custody, structured results, reviewer verification, amendments &amp; alerts</p>
        </div>
        <button type="button" onClick={() => void loadAll()} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </header>

      <section className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        {[
          ["Total Orders", dashboard.orders_total ?? 0],
          ["Awaiting Reg", dashboard.awaiting_registration ?? 0],
          ["In Progress", dashboard.in_progress ?? 0],
          ["Pending Review", dashboard.pending_review ?? 0],
          ["Released", dashboard.released_reports ?? 0],
          ["Recollections", dashboard.recollection_requests ?? 0],
          ["Open Alerts", dashboard.unacknowledged_alerts ?? 0],
        ].map(([label, val]) => (
          <div key={String(label)} className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm">
            <div className="text-[11px] font-medium text-slate-500">{label}</div>
            <div className="mt-1 text-lg font-bold text-[#0E5888]">{val}</div>
          </div>
        ))}
      </section>

      {banner && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">{banner}</div>}
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">{err}</div>}

      <nav className="flex flex-wrap gap-2">
        {(
          [
            ["worklist", "Worklist & Results"],
            ["review", "Reviewer Queue & Reports"],
            ["resources", `Resources & Calendar (${resources.length})`],
            ["alerts", `Alerts (${alerts.filter((a) => String(a.status) !== "resolved").length})`],
            ["catalog", "Diagnostic Catalog"],
          ] as Array<[TabKey, string]>
        ).map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            onClick={() => setTab(k)}
            className={`rounded-xl px-4 py-2 text-xs font-semibold ${tab === k ? "bg-[#0E5888] text-white" : "border border-slate-200 bg-white text-slate-700"}`}
          >
            {lbl}
          </button>
        ))}
      </nav>

      {tab === "worklist" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2 text-xs">
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search order ref (SV-LAB-...)" className="rounded-xl border border-slate-200 px-3 py-2 w-64" />
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rounded-xl border border-slate-200 px-3 py-2">
              <option value="">All Statuses</option>
              <option value="ordered">Ordered</option>
              <option value="awaiting_registration">Awaiting Registration</option>
              <option value="registered">Registered</option>
              <option value="in_progress">In Progress</option>
              <option value="pending_review">Pending Review</option>
              <option value="verified">Verified</option>
              <option value="released">Released</option>
            </select>
          </div>

          {orders.map((o) => (
            <section key={o.order_id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono text-sm font-bold text-[#0E5888]">{o.order_reference}</span>
                  <span className="ml-2 text-xs text-slate-600">{o.patient_name || "Patient"} ({o.patient_mrn || "N/A"})</span>
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-bold uppercase text-slate-700">{o.status.replace("_", " ")}</span>
              </div>

              {o.items.map((it) => {
                const draft = compInputs[it.order_item_id] || {
                  code: String((it.reference_schema?.[0] as Record<string, unknown> | undefined)?.code || "VAL"),
                  name: String((it.reference_schema?.[0] as Record<string, unknown> | undefined)?.name || it.service_name),
                  value: it.result?.components?.[0]?.numeric_value || "",
                  unit: String((it.reference_schema?.[0] as Record<string, unknown> | undefined)?.unit || ""),
                  summary: it.result?.summary_text || "",
                  abnormal: it.result?.is_flagged_abnormal || false,
                };
                const itemSpcs = o.specimens.filter((s) => s.order_item_id === it.order_item_id);
                const activeSpc = itemSpcs.find((s) => !["rejected", "cancelled", "recollection_requested"].includes(s.status));
                const rejectedSpc = itemSpcs.find((s) => s.status === "recollection_requested");

                return (
                  <div key={it.order_item_id} className="rounded-xl border border-slate-200 p-3 space-y-2 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong>{it.service_name} ({it.service_code})</strong>
                      <span className="font-mono text-slate-600">Item: {it.status}</span>
                    </div>

                    {it.requires_specimen && (
                      <div className="flex flex-wrap items-center gap-2 bg-slate-50 p-2 rounded-lg">
                        <TestTube2 className="h-3.5 w-3.5 text-[#0E5888]" />
                        {activeSpc ? (
                          <>
                            <span>Specimen <strong>{activeSpc.specimen_reference}</strong> ({activeSpc.status})</span>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => void runAction(() => rejectLabSpecimen(hospitalId, activeSpc.specimen_id, "Sample hemolyzed / insufficient").then(() => undefined), "Specimen rejected & recollection requested.")}
                              className="rounded-lg border border-rose-300 px-2 py-1 text-rose-700 font-semibold"
                            >
                              Reject Specimen
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void runAction(() => registerLabSpecimen(hospitalId, { order_item_id: it.order_item_id, replacement_for_specimen_id: rejectedSpc?.specimen_id ?? null }).then(() => undefined), "Specimen registered.")}
                            className="rounded-lg bg-[#0E5888] px-2.5 py-1 text-white font-semibold"
                          >
                            {rejectedSpc ? "Register Replacement Specimen" : "Register Specimen"}
                          </button>
                        )}
                      </div>
                    )}

                    {it.result?.reviewer_comment && (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-amber-900">
                        Reviewer Comment: <strong>{it.result.reviewer_comment}</strong>
                      </div>
                    )}

                    {!["verified", "released", "cancelled"].includes(it.status) && (
                      <div className="grid sm:grid-cols-4 gap-2 pt-1">
                        <input
                          placeholder="Numeric Value"
                          value={draft.value}
                          onChange={(e) => setCompInputs((p) => ({ ...p, [it.order_item_id]: { ...draft, value: e.target.value } }))}
                          className="rounded-lg border border-slate-200 px-2 py-1.5"
                        />
                        <input
                          placeholder="Unit"
                          value={draft.unit}
                          onChange={(e) => setCompInputs((p) => ({ ...p, [it.order_item_id]: { ...draft, unit: e.target.value } }))}
                          className="rounded-lg border border-slate-200 px-2 py-1.5"
                        />
                        <input
                          placeholder="Summary / Findings"
                          value={draft.summary}
                          onChange={(e) => setCompInputs((p) => ({ ...p, [it.order_item_id]: { ...draft, summary: e.target.value } }))}
                          className="rounded-lg border border-slate-200 px-2 py-1.5"
                        />
                        <div className="flex items-center gap-2">
                          <label className="flex items-center gap-1">
                            <input
                              type="checkbox"
                              checked={draft.abnormal}
                              onChange={(e) => setCompInputs((p) => ({ ...p, [it.order_item_id]: { ...draft, abnormal: e.target.checked } }))}
                            />
                            Abnormal
                          </label>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() =>
                              void runAction(async () => {
                                await saveLabResultDraft(hospitalId, it.order_item_id, {
                                  components: draft.value
                                    ? [{ component_code: draft.code, component_name: draft.name, value_type: "numeric", numeric_value: draft.value, unit: draft.unit || undefined }]
                                    : [],
                                  summary_text: draft.summary || "Within normal clinical parameters",
                                  is_flagged_abnormal: draft.abnormal,
                                  expected_version: it.result?.record_version,
                                });
                              }, "Draft result saved.")
                            }
                            className="rounded-lg border border-[#0E5888] px-2.5 py-1.5 font-semibold text-[#0E5888]"
                          >
                            Save Draft
                          </button>
                          {it.result && it.result.status !== "submitted" && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => void runAction(() => submitLabResult(hospitalId, it.result!.result_id, it.result!.record_version).then(() => undefined), "Result submitted for review.")}
                              className="rounded-lg bg-emerald-700 px-2.5 py-1.5 font-semibold text-white"
                            >
                              Submit
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </section>
          ))}
        </div>
      )}

      {tab === "review" && (
        <div className="space-y-4">
          {orders.map((o) => (
            <section key={o.order_id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="font-mono text-sm text-[#0E5888]">{o.order_reference} · {o.patient_name}</strong>
                <div className="flex items-center gap-2">
                  {o.status === "verified" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void runAction(() => releaseLabReport(hospitalId, o.order_id).then(() => undefined), "Report released.")}
                      className="inline-flex items-center gap-1 rounded-xl bg-emerald-700 px-3 py-1.5 font-semibold text-white"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Release Report
                    </button>
                  )}
                  {o.report && (
                    <a href={`/api/v1/laboratory/reports/${o.report.report_id}/pdf`} target="_blank" rel="noreferrer" className="rounded-xl bg-slate-900 px-3 py-1.5 font-semibold text-white">
                      PDF ({o.report.report_reference} v{o.report.current_version})
                    </a>
                  )}
                </div>
              </div>

              {o.items
                .filter((i) => i.result?.status === "submitted")
                .map((it) => (
                  <div key={it.order_item_id} className="rounded-xl border border-slate-200 p-3 space-y-2">
                    <div>
                      <strong>{it.service_name}</strong>: {it.result?.components.map((c) => `${c.component_name}=${c.numeric_value ?? c.text_value} ${c.unit || ""}`).join(", ") || it.result?.summary_text}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        placeholder="Reviewer comment (required for correction)"
                        value={reviewComments[it.result!.result_id] || ""}
                        onChange={(e) => setReviewComments((p) => ({ ...p, [it.result!.result_id]: e.target.value }))}
                        className="flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runAction(() => reviewLabResult(hospitalId, it.result!.result_id, { approve: false, comment: reviewComments[it.result!.result_id] || "Please recheck", expected_version: it.result!.record_version }).then(() => undefined), "Correction requested.")}
                        className="rounded-lg border border-amber-500 px-3 py-1.5 font-semibold text-amber-800"
                      >
                        Request Correction
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runAction(() => reviewLabResult(hospitalId, it.result!.result_id, { approve: true, comment: reviewComments[it.result!.result_id] || "Verified", expected_version: it.result!.record_version }).then(() => undefined), "Result verified.")}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" /> Verify &amp; Approve
                      </button>
                    </div>
                  </div>
                ))}

              {o.report && (() => {
                const rpt = o.report!;
                const activeItems = o.items.filter((it) => it.status !== "cancelled");
                const draftState = amendDrafts[rpt.report_id] || {
                  itemId: activeItems[0]?.order_item_id || "",
                  summary: activeItems[0]?.result?.summary_text || "",
                  numericValue: activeItems[0]?.result?.components?.[0]?.numeric_value || "",
                  reason: "",
                };
                const selectedItem = activeItems.find((it) => it.order_item_id === draftState.itemId) || activeItems[0];
                const pendingVersions = (rpt.versions || []).filter((v) => v.status === "draft" || v.status === "correction_requested");

                return (
                  <div className="space-y-3 pt-2 border-t border-slate-100">
                    {pendingVersions.map((pv) => (
                      <div key={pv.report_version_id} className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <strong className="text-amber-900">Pending Amendment v{pv.version_number} ({pv.status})</strong>
                          <span className="text-amber-800">Reason: {pv.amendment_reason}</span>
                        </div>
                        {pv.diff?.items && pv.diff.items.length > 0 && (
                          <div className="rounded-lg bg-white p-2 border border-amber-100 space-y-1">
                            {pv.diff.items.map((d, idx) => (
                              <div key={idx} className="text-[11px] text-slate-700">
                                <strong>{String(d.service_name || d.order_item_id)}</strong>: {JSON.stringify(d)}
                              </div>
                            ))}
                          </div>
                        )}
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            placeholder="Reviewer comment"
                            value={amendReviewComments[pv.report_version_id] || ""}
                            onChange={(e) => setAmendReviewComments((p) => ({ ...p, [pv.report_version_id]: e.target.value }))}
                            className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                          />
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void runAction(() => reviewReportAmendment(hospitalId, rpt.report_id, pv.version_number, { approve: false, comment: amendReviewComments[pv.report_version_id] || "Needs correction" }).then(() => undefined), "Amendment correction requested.")}
                            className="rounded-lg border border-amber-500 bg-white px-3 py-1.5 font-semibold text-amber-800"
                          >
                            Request Correction
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void runAction(() => reviewReportAmendment(hospitalId, rpt.report_id, pv.version_number, { approve: true, comment: amendReviewComments[pv.report_version_id] || "Approved" }).then(() => undefined), "Amendment approved & released.")}
                            className="rounded-lg bg-emerald-700 px-3 py-1.5 font-semibold text-white"
                          >
                            Approve &amp; Release v{pv.version_number}
                          </button>
                        </div>
                      </div>
                    ))}

                    {pendingVersions.length === 0 && selectedItem && (
                      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                        <div className="font-semibold text-slate-800">Propose Two-Step Report Amendment (Requires Independent Reviewer Approval)</div>
                        <div className="grid sm:grid-cols-4 gap-2">
                          <select
                            value={draftState.itemId}
                            onChange={(e) => {
                              const nextIt = activeItems.find((i) => i.order_item_id === e.target.value);
                              setAmendDrafts((p) => ({
                                ...p,
                                [rpt.report_id]: {
                                  ...draftState,
                                  itemId: e.target.value,
                                  summary: nextIt?.result?.summary_text || "",
                                  numericValue: nextIt?.result?.components?.[0]?.numeric_value || "",
                                },
                              }));
                            }}
                            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                          >
                            {activeItems.map((it) => (
                              <option key={it.order_item_id} value={it.order_item_id}>{it.service_name}</option>
                            ))}
                          </select>
                          {selectedItem.result?.components?.[0] && (
                            <input
                              placeholder={`New ${selectedItem.result.components[0].component_name} (was ${selectedItem.result.components[0].numeric_value ?? selectedItem.result.components[0].text_value ?? "-"})`}
                              value={draftState.numericValue}
                              onChange={(e) => setAmendDrafts((p) => ({ ...p, [rpt.report_id]: { ...draftState, numericValue: e.target.value } }))}
                              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                            />
                          )}
                          <input
                            placeholder="Updated summary / findings"
                            value={draftState.summary}
                            onChange={(e) => setAmendDrafts((p) => ({ ...p, [rpt.report_id]: { ...draftState, summary: e.target.value } }))}
                            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                          />
                          <input
                            placeholder="Mandatory amendment reason (min 5 chars)"
                            value={draftState.reason}
                            onChange={(e) => setAmendDrafts((p) => ({ ...p, [rpt.report_id]: { ...draftState, reason: e.target.value } }))}
                            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
                          />
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                          <span>Before: {selectedItem.result?.summary_text || "N/A"} → After: {draftState.summary || "N/A"}</span>
                          <button
                            type="button"
                            disabled={busy || draftState.reason.trim().length < 5}
                            onClick={() =>
                              void runAction(async () => {
                                const origComp = selectedItem.result?.components?.[0];
                                await requestReportAmendment(hospitalId, rpt.report_id, {
                                  reason: draftState.reason,
                                  expected_report_version: rpt.record_version,
                                  updated_item_results: [
                                    {
                                      order_item_id: selectedItem.order_item_id,
                                      summary_text: draftState.summary,
                                      components: origComp
                                        ? [
                                            {
                                              component_code: origComp.component_code,
                                              component_name: origComp.component_name,
                                              value_type: origComp.value_type,
                                              numeric_value: draftState.numericValue || origComp.numeric_value,
                                              unit: origComp.unit,
                                            },
                                          ]
                                        : undefined,
                                    },
                                  ],
                                });
                              }, "Amendment draft submitted for independent review.")
                            }
                            className="rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white disabled:opacity-50"
                          >
                            Submit Amendment Draft
                          </button>
                        </div>
                      </div>
                    )}

                    {rpt.versions && rpt.versions.length > 0 && (
                      <div className="flex flex-wrap gap-2 text-[11px] text-slate-500">
                        <span>Version History:</span>
                        {rpt.versions.map((v) => (
                          <span key={v.report_version_id} className="rounded-md border border-slate-200 bg-white px-2 py-0.5">
                            v{v.version_number} · {v.status}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })()}
            </section>
          ))}
        </div>
      )}

      {tab === "resources" && (
        <div className="grid lg:grid-cols-2 gap-6 text-xs">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><Calendar className="h-4 w-4 text-[#0E5888]" /> Diagnostic Resources &amp; Capacity</h2>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              <input placeholder="Code * (e.g. XRAY-1)" value={resCode} onChange={(e) => setResCode(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2 font-mono" />
              <input placeholder="Resource Name *" value={resName} onChange={(e) => setResName(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              <select value={resType} onChange={(e) => setResType(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                <option value="room">Imaging Room</option>
                <option value="machine">Diagnostic Machine</option>
                <option value="phlebotomy">Phlebotomy Bay</option>
              </select>
              <input type="number" min={1} placeholder="Capacity" value={resCapacity} onChange={(e) => setResCapacity(Number(e.target.value) || 1)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              <input type="number" min={0} max={23} placeholder="Start Hr" value={resStartHr} onChange={(e) => setResStartHr(Number(e.target.value) || 0)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              <input type="number" min={1} max={24} placeholder="End Hr" value={resEndHr} onChange={(e) => setResEndHr(Number(e.target.value) || 24)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
            </div>
            <button
              type="button"
              disabled={busy || !resCode || !resName}
              onClick={() =>
                void runAction(async () => {
                  await createLabResource(hospitalId, {
                    code: resCode,
                    name: resName,
                    resource_type: resType,
                    capacity: resCapacity,
                    working_start_hour: resStartHr,
                    working_end_hour: resEndHr,
                  });
                  setResCode("");
                  setResName("");
                }, "Diagnostic resource created.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
            >
              Add Resource
            </button>
            <div className="space-y-2 pt-2">
              {resources.map((r) => (
                <div key={r.resource_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 px-3 py-2">
                  <div>
                    <strong>{r.name}</strong> <span className="font-mono text-slate-500">({r.code})</span>
                    <div className="text-slate-500">{r.resource_type} · Cap: {r.capacity} · {r.working_start_hour}:00–{r.working_end_hour}:00 · {r.is_active ? "Active" : "Inactive"}</div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void runAction(() => updateLabResource(hospitalId, r.resource_id, { is_active: !r.is_active }).then(() => undefined), "Resource status updated.")}
                    className="rounded-lg border border-slate-300 px-2.5 py-1 font-semibold text-slate-700"
                  >
                    {r.is_active ? "Deactivate" : "Activate"}
                  </button>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900">Diagnostic Schedule &amp; Calendar</h2>
            <div className="grid grid-cols-2 gap-2">
              <select value={schedOrderId} onChange={(e) => setSchedOrderId(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                <option value="">Select Lab Order…</option>
                {orders.filter((o) => o.status !== "cancelled").map((o) => (
                  <option key={o.order_id} value={o.order_id}>{o.order_reference} ({o.patient_name || "Patient"})</option>
                ))}
              </select>
              <select value={schedResourceId} onChange={(e) => setSchedResourceId(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                <option value="">Select Resource…</option>
                {resources.filter((r) => r.is_active).map((r) => (
                  <option key={r.resource_id} value={r.resource_id}>{r.name} (Cap {r.capacity})</option>
                ))}
              </select>
              <input type="datetime-local" value={schedStart} onChange={(e) => setSchedStart(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              <input type="datetime-local" value={schedEnd} onChange={(e) => setSchedEnd(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
            </div>
            <button
              type="button"
              disabled={busy || !schedOrderId || !schedStart || !schedEnd}
              onClick={() =>
                void runAction(async () => {
                  await scheduleDiagnosticAppointment(
                    hospitalId,
                    schedOrderId,
                    {
                      scheduled_start: new Date(schedStart).toISOString(),
                      scheduled_end: new Date(schedEnd).toISOString(),
                      resource_id: schedResourceId || null,
                    },
                    `diag-${schedOrderId}-${Date.now()}`,
                  );
                }, "Diagnostic appointment scheduled.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white disabled:opacity-50"
            >
              Schedule Diagnostic Slot
            </button>

            <div className="pt-2 space-y-2">
              <div className="flex items-center justify-between">
                <strong className="text-slate-800">Scheduled Slots ({diagAppointments.length})</strong>
                <select value={calFilterResourceId} onChange={(e) => setCalFilterResourceId(e.target.value)} className="rounded-lg border border-slate-200 px-2 py-1">
                  <option value="">All Resources</option>
                  {resources.map((r) => (
                    <option key={r.resource_id} value={r.resource_id}>{r.name}</option>
                  ))}
                </select>
              </div>
              {diagAppointments.map((a) => (
                <div key={a.diagnostic_appointment_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-2.5">
                  <div>
                    <strong className="font-mono">{a.order_reference || a.order_id}</strong> · {a.patient_name || "Patient"}
                    <div className="text-slate-500">{new Date(a.scheduled_start).toLocaleString()} – {new Date(a.scheduled_end).toLocaleTimeString()} · {a.attendance_status}</div>
                  </div>
                  {a.attendance_status === "scheduled" && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void runAction(
                            () =>
                              rescheduleDiagnosticAppointment(hospitalId, a.diagnostic_appointment_id, {
                                scheduled_start: new Date(new Date(a.scheduled_start).getTime() + 3600_000).toISOString(),
                                scheduled_end: new Date(new Date(a.scheduled_end).getTime() + 3600_000).toISOString(),
                                resource_id: a.resource_id,
                              }).then(() => undefined),
                            "Appointment rescheduled +1h.",
                          )
                        }
                        className="rounded-lg border border-slate-300 px-2 py-1 font-semibold text-slate-700"
                      >
                        +1h
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runAction(() => cancelDiagnosticAppointment(hospitalId, a.diagnostic_appointment_id).then(() => undefined), "Appointment cancelled.")}
                        className="rounded-lg border border-rose-300 px-2 py-1 font-semibold text-rose-700"
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {tab === "alerts" && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
          <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><AlertTriangle className="h-4 w-4 text-amber-600" /> Diagnostic Clinical Alerts</h2>
          {alerts.length === 0 ? <div className="text-slate-500">No laboratory alerts recorded.</div> : null}
          {alerts.map((a) => (
            <div key={String(a.alert_id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3">
              <div>
                <strong className="uppercase">{String(a.severity)}</strong> · {String(a.message)}
                <div className="text-slate-500">Status: {String(a.status)}</div>
              </div>
              {String(a.status) !== "resolved" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void runAction(() => acknowledgeLabAlertApi(hospitalId, String(a.alert_id), "Acknowledged by lab reviewer").then(() => undefined), "Alert acknowledged.")}
                  className="rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white"
                >
                  Acknowledge
                </button>
              )}
            </div>
          ))}
        </section>
      )}

      {tab === "catalog" && (
        <div className="grid lg:grid-cols-2 gap-6 text-xs">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><ClipboardCheck className="h-4 w-4 text-[#0E5888]" /> Add Diagnostic Service</h2>
            <div className="grid grid-cols-2 gap-2">
              <input placeholder="Code * (e.g. CBC)" value={catCode} onChange={(e) => setCatCode(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2 font-mono" />
              <input placeholder="Display Name *" value={catName} onChange={(e) => setCatName(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
              <select value={catCategory} onChange={(e) => setCatCategory(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                <option value="hematology">Hematology</option>
                <option value="biochemistry">Biochemistry</option>
                <option value="general_pathology">General Pathology</option>
                <option value="diagnostic_imaging">Diagnostic Imaging</option>
                <option value="cardiology_diagnostics">Cardiology Diagnostics</option>
              </select>
              <label className="flex items-center gap-2 px-2">
                <input type="checkbox" checked={catReqSpc} onChange={(e) => setCatReqSpc(e.target.checked)} />
                Requires Specimen
              </label>
            </div>
            <button
              type="button"
              disabled={busy || !catCode || !catName}
              onClick={() =>
                void runAction(async () => {
                  await createLabCatalogService(hospitalId, {
                    code: catCode,
                    display_name: catName,
                    category: catCategory,
                    requires_specimen: catReqSpc,
                    requires_appointment: !catReqSpc,
                    turnaround_minutes: 120,
                    result_format: catReqSpc ? "structured" : "narrative",
                  });
                  setCatCode("");
                  setCatName("");
                }, "Diagnostic service added.")
              }
              className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
            >
              Add Service
            </button>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2">
            <h2 className="text-sm font-bold text-slate-900">Active Diagnostic Catalog ({catalog.length})</h2>
            {catalog.map((s) => (
              <div key={s.service_id} className="flex items-center justify-between rounded-xl border border-slate-200 px-3 py-2">
                <div>
                  <strong>{s.display_name}</strong> <span className="font-mono text-slate-500">({s.code})</span>
                  <div className="text-slate-500">{s.category} · v{s.catalog_version} · {s.requires_specimen ? "Specimen" : "Imaging/Appt"}</div>
                </div>
              </div>
            ))}
          </section>
        </div>
      )}
      <SayviaCopilotPanel
        roleContext="laboratory"
        hospitalId={hospitalId}
        compact
        title="SAYVIA Laboratory Copilot"
        subtitle="Query diagnostic orders, pending reviews, and catalog services"
      />
    </div>
  );
}

export default function LaboratoryPage() {
  return (
    <StaffWorkspace>
      <LaboratoryPortalInner />
    </StaffWorkspace>
  );
}
