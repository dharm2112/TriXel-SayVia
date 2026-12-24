"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, FlaskConical, Mic, Plus, RefreshCw } from "lucide-react";

import {
  acknowledgeLabAlertApi,
  createLabOrder,
  fetchLabAlerts,
  fetchLabCatalog,
  fetchLabOrders,
  queryStaffLabVoice,
  type DiagnosticServiceRecord,
  type LabOrderRecord,
} from "@/lib/laboratory-api";

export function DiagnosticsOrderPanel({
  hospitalId,
  patientId,
  appointmentId,
  encounterId,
  doctorId,
}: {
  hospitalId: string;
  patientId: string;
  appointmentId?: string | null;
  encounterId?: string | null;
  doctorId?: string | null;
}) {
  const [catalog, setCatalog] = useState<DiagnosticServiceRecord[]>([]);
  const [orders, setOrders] = useState<LabOrderRecord[]>([]);
  const [alerts, setAlerts] = useState<Array<Record<string, unknown>>>([]);
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [priority, setPriority] = useState("routine");
  const [clinicalContext, setClinicalContext] = useState("");
  const [voiceInput, setVoiceInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const [cat, ords, alts] = await Promise.all([
        fetchLabCatalog(hospitalId, search || undefined),
        fetchLabOrders(hospitalId, { patient_id: patientId }),
        fetchLabAlerts(hospitalId).catch(() => []),
      ]);
      setCatalog(cat);
      setOrders(ords);
      setAlerts(alts.filter((a) => String(a.patient_id) === patientId));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load diagnostics.");
    }
  }, [hospitalId, patientId, search]);

  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      fetchLabCatalog(hospitalId, search || undefined),
      fetchLabOrders(hospitalId, { patient_id: patientId }),
      fetchLabAlerts(hospitalId).catch(() => []),
    ])
      .then(([cat, ords, alts]) => {
        if (cancelled) return;
        setCatalog(cat);
        setOrders(ords);
        setAlerts(alts.filter((a) => String(a.patient_id) === patientId));
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : "Failed to load diagnostics.");
      });
    return () => {
      cancelled = true;
    };
  }, [hospitalId, patientId, search]);

  const toggleSvc = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleSubmitOrder = async () => {
    if (!selectedIds.length) return;
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const created = await createLabOrder(
        hospitalId,
        {
          patient_id: patientId,
          service_ids: selectedIds,
          appointment_id: appointmentId ?? null,
          encounter_id: encounterId ?? null,
          ordering_doctor_id: doctorId ?? null,
          priority,
          clinical_context: clinicalContext,
          submit: true,
        },
        `doc-lab-${encounterId || patientId}-${crypto.randomUUID()}`,
      );
      setSelectedIds([]);
      setClinicalContext("");
      setMsg(`Diagnostic order ${created.order_reference} submitted.`);
      await loadData();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Order submission failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleVoiceDraft = async () => {
    if (!voiceInput.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await queryStaffLabVoice(hospitalId, { transcript: voiceInput, language: "en-IN", patient_id: patientId });
      if (res.draft_services?.length) {
        setSelectedIds((prev) => Array.from(new Set([...prev, ...res.draft_services!.map((s) => s.service_id)])));
      }
      setMsg(res.response_text);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Voice draft failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
          <FlaskConical className="h-4 w-4 text-[#0E5888]" />
          Diagnostics &amp; Laboratory Investigations
        </h2>
        <button type="button" onClick={() => void loadData()} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {msg && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{msg}</div>}
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">{err}</div>}

      {alerts.filter((a) => String(a.status) !== "resolved").length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 space-y-2">
          <div className="text-xs font-bold text-amber-900 flex items-center gap-1.5">
            <AlertTriangle className="h-4 w-4" /> Clinical Diagnostic Alerts
          </div>
          {alerts.map((a) => (
            <div key={String(a.alert_id)} className="flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
              <span>{String(a.message)} ({String(a.status)})</span>
              {String(a.status) === "created" && (
                <button
                  type="button"
                  onClick={() => void acknowledgeLabAlertApi(hospitalId, String(a.alert_id), "Reviewed by ordering doctor").then(loadData)}
                  className="rounded-lg bg-amber-700 px-2.5 py-1 text-white font-semibold"
                >
                  Acknowledge Alert
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-2 text-xs">
        <input
          value={voiceInput}
          onChange={(e) => setVoiceInput(e.target.value)}
          placeholder="Voice/Text draft: e.g. Add CBC and Thyroid Panel"
          className="flex-1 min-w-[220px] rounded-xl border border-slate-200 px-3 py-2"
        />
        <button type="button" disabled={busy} onClick={() => void handleVoiceDraft()} className="inline-flex items-center gap-1 rounded-xl border border-[#0E5888] px-3 py-2 font-semibold text-[#0E5888]">
          <Mic className="h-3.5 w-3.5" /> Prepare Draft
        </button>
      </div>

      <div className="space-y-2">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search diagnostic services or panels..."
          className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
        />
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-2 max-h-44 overflow-y-auto pr-1">
          {catalog.map((s) => {
            const checked = selectedIds.includes(s.service_id);
            return (
              <label key={s.service_id} className={`flex items-center justify-between gap-2 rounded-xl border p-2 text-xs cursor-pointer ${checked ? "border-[#0E5888] bg-[#0E5888]/5" : "border-slate-200"}`}>
                <span className="flex items-center gap-2">
                  <input type="checkbox" checked={checked} onChange={() => toggleSvc(s.service_id)} />
                  <span>
                    <strong className="text-slate-800">{s.display_name}</strong>
                    <span className="block text-[11px] text-slate-500">{s.code} · {s.category.replace("_", " ")}</span>
                  </span>
                </span>
              </label>
            );
          })}
        </div>
      </div>

      <div className="grid sm:grid-cols-3 gap-2 text-xs">
        <select value={priority} onChange={(e) => setPriority(e.target.value)} className="rounded-xl border border-slate-200 px-3 py-2">
          <option value="routine">Priority: Routine</option>
          <option value="urgent">Priority: Urgent</option>
          <option value="stat">Priority: STAT</option>
        </select>
        <input
          value={clinicalContext}
          onChange={(e) => setClinicalContext(e.target.value)}
          placeholder="Clinical context / indication"
          className="sm:col-span-2 rounded-xl border border-slate-200 px-3 py-2"
        />
      </div>

      <button
        type="button"
        disabled={busy || selectedIds.length === 0}
        onClick={() => void handleSubmitOrder()}
        className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
      >
        <Plus className="h-3.5 w-3.5" /> Confirm &amp; Submit Diagnostic Order ({selectedIds.length})
      </button>

      {orders.length > 0 && (
        <div className="space-y-2 pt-2 border-t border-slate-100">
          <div className="text-xs font-bold text-slate-700">Patient Diagnostic Orders &amp; Reports ({orders.length})</div>
          {orders.map((o) => (
            <div key={o.order_id} className="rounded-xl border border-slate-200 p-3 text-xs space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong className="font-mono text-[#0E5888]">{o.order_reference}</strong>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold uppercase">{o.status.replace("_", " ")}</span>
              </div>
              <div className="text-slate-600">{o.items.map((i) => `${i.service_name} (${i.status})`).join(" · ")}</div>
              {o.report && (
                <div className="pt-1 flex items-center justify-between">
                  <span className="text-emerald-700 font-semibold">Report {o.report.report_reference} v{o.report.current_version} ({o.report.status})</span>
                  <a
                    href={`/api/v1/laboratory/reports/${o.report.report_id}/pdf`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white"
                  >
                    Download Report PDF
                  </a>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
