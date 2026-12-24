"use client";

import { use, useCallback, useContext, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  HeartPulse,
  History,
  Save,
  ShieldAlert,
} from "lucide-react";

import { DoctorDictationPanel } from "@/components/doctor/DoctorDictationPanel";
import { DiagnosticsOrderPanel } from "@/components/doctor/DiagnosticsOrderPanel";
import { PrescriptionBuilder } from "@/components/doctor/PrescriptionBuilder";
import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  addPatientAllergy,
  amendEncounter,
  fetchEncounterDetail,
  fetchPatientMedicalFile,
  finalizeEncounter,
  recordEncounterVitals,
  saveEncounterDraft,
  type EncounterDetail,
  type PatientMedicalFile,
} from "@/lib/doctor-api";

interface DraftFields {
  chief_complaint: string;
  presenting_history: string;
  past_medical_history: string;
  examination_findings: string;
  assessment: string;
  diagnosis: string;
  management_plan: string;
  patient_instructions: string;
}

const EMPTY_DRAFT: DraftFields = {
  chief_complaint: "",
  presenting_history: "",
  past_medical_history: "",
  examination_findings: "",
  assessment: "",
  diagnosis: "",
  management_plan: "",
  patient_instructions: "",
};

function ConsultationWorkspaceInner({ encounterId }: { encounterId: string }) {
  const workspace = useContext(StaffWorkspaceContext);
  const [encounter, setEncounter] = useState<EncounterDetail | null>(null);
  const [medicalFile, setMedicalFile] = useState<PatientMedicalFile | null>(null);
  const [draft, setDraft] = useState<DraftFields>(EMPTY_DRAFT);
  const [recordVersion, setRecordVersion] = useState<number>(1);
  const [dirty, setDirty] = useState(false);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error" | "conflict">("idle");
  const [lastSavedAt, setLastSavedAt] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [showReviewModal, setShowReviewModal] = useState(false);
  const [followUpRecommended, setFollowUpRecommended] = useState(false);
  const [followUpDate, setFollowUpDate] = useState("");
  const [followUpInterval, setFollowUpInterval] = useState("");
  const [followUpReason, setFollowUpReason] = useState("");
  const [followUpInstructions, setFollowUpInstructions] = useState("");
  const [finalizing, setFinalizing] = useState(false);

  const [amendReason, setAmendReason] = useState("");
  const [amending, setAmending] = useState(false);
  const [rxRefreshSignal, setRxRefreshSignal] = useState(0);

  // Vitals form
  const [bpSys, setBpSys] = useState("");
  const [bpDia, setBpDia] = useState("");
  const [hr, setHr] = useState("");
  const [tempC, setTempC] = useState("");
  const [spo2, setSpo2] = useState("");
  const [heightCm, setHeightCm] = useState("");
  const [weightKg, setWeightKg] = useState("");

  // Quick allergy add
  const [allergySub, setAllergySub] = useState("");
  const [allergyStatus, setAllergyStatus] = useState("clinician_confirmed");

  const hospitalId = workspace?.hospitalId ?? "";
  const abortRef = useRef<AbortController | null>(null);
  const localRevisionRef = useRef<number>(0);

  const loadAll = useCallback(async () => {
    if (!hospitalId) return;
    try {
      const enc = await fetchEncounterDetail(hospitalId, encounterId);
      setEncounter(enc);
      setRecordVersion(enc.record_version);
      setDraft({
        chief_complaint: enc.note.chief_complaint ?? "",
        presenting_history: enc.note.presenting_history ?? "",
        past_medical_history: enc.note.past_medical_history ?? "",
        examination_findings: enc.note.examination_findings ?? "",
        assessment: enc.note.assessment ?? "",
        diagnosis: enc.note.diagnosis ?? "",
        management_plan: enc.note.management_plan ?? "",
        patient_instructions: enc.note.patient_instructions ?? "",
      });
      setDirty(false);
      setLastSavedAt(enc.note.updated_at);
      const mf = await fetchPatientMedicalFile(hospitalId, enc.patient_id);
      setMedicalFile(mf);
      setErrorMsg(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load consultation.");
    }
  }, [hospitalId, encounterId]);

  useEffect(() => {
    abortRef.current?.abort();
    void Promise.resolve().then(() => loadAll());
    return () => abortRef.current?.abort();
  }, [loadAll]);

  // Warn before leaving with unsaved changes
  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const performSave = useCallback(
    async (fieldsToSave: DraftFields, expectedVer: number) => {
      if (!hospitalId || !encounter || encounter.note.is_finalized) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const saveRev = localRevisionRef.current;
      const targetEncounterId = encounter.encounter_id;
      setSaveState("saving");
      try {
        const res = await saveEncounterDraft(
          hospitalId,
          targetEncounterId,
          { expected_version: expectedVer, ...fieldsToSave },
          ctrl.signal,
        );
        if (targetEncounterId !== encounterId) return;
        setRecordVersion(res.record_version);
        const stillHasNewerEdits = localRevisionRef.current !== saveRev;
        setDirty(stillHasNewerEdits);
        setSaveState(stillHasNewerEdits ? "idle" : "saved");
        setLastSavedAt(res.updated_at);
        setErrorMsg(null);
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        const typed = err as Error & { code?: string };
        if (typed.code === "VERSION_CONFLICT") {
          setSaveState("conflict");
        } else {
          setSaveState("error");
        }
        setErrorMsg(typed.message || "Could not save draft.");
      }
    },
    [hospitalId, encounter, encounterId],
  );

  // Debounced autosave (1.5s)
  useEffect(() => {
    if (!dirty || !encounter || encounter.note.is_finalized) return;
    const timer = setTimeout(() => {
      void performSave(draft, recordVersion);
    }, 1500);
    return () => clearTimeout(timer);
  }, [dirty, draft, recordVersion, encounter, performSave]);

  const updateField = (key: keyof DraftFields, value: string) => {
    localRevisionRef.current += 1;
    setDraft((prev) => ({ ...prev, [key]: value }));
    setDirty(true);
    setSaveState("idle");
  };

  const handleSaveVitals = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workspace?.hospitalId || !encounter) return;
    setErrorMsg(null);
    try {
      await recordEncounterVitals(workspace.hospitalId, encounter.encounter_id, {
        systolic_bp_mmhg: bpSys ? Number(bpSys) : null,
        diastolic_bp_mmhg: bpDia ? Number(bpDia) : null,
        heart_rate_bpm: hr ? Number(hr) : null,
        temperature_c: tempC ? Number(tempC) : null,
        spo2_percent: spo2 ? Number(spo2) : null,
        height_cm: heightCm ? Number(heightCm) : null,
        weight_kg: weightKg ? Number(weightKg) : null,
      });
      setBpSys("");
      setBpDia("");
      setHr("");
      setTempC("");
      setSpo2("");
      setHeightCm("");
      setWeightKg("");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not record vitals.");
    }
  };

  const handleAddAllergy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workspace?.hospitalId || !encounter || !allergySub.trim()) return;
    setErrorMsg(null);
    try {
      await addPatientAllergy(workspace.hospitalId, encounter.patient_id, {
        encounter_id: encounter.encounter_id,
        substance: allergySub.trim(),
        verification_status: allergyStatus,
      });
      setAllergySub("");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not record allergy.");
    }
  };

  const handleFinalize = async () => {
    if (!workspace?.hospitalId || !encounter) return;
    setFinalizing(true);
    setErrorMsg(null);
    try {
      let ver = recordVersion;
      if (dirty) {
        const saved = await saveEncounterDraft(workspace.hospitalId, encounter.encounter_id, {
          expected_version: ver,
          ...draft,
        });
        ver = saved.record_version;
        setRecordVersion(ver);
        setDirty(false);
      }
      await finalizeEncounter(workspace.hospitalId, encounter.encounter_id, {
        expected_version: ver,
        confirm: true,
        follow_up: followUpRecommended
          ? {
              recommended: true,
              suggested_date: followUpDate || null,
              interval_label: followUpInterval || null,
              reason: followUpReason || null,
              patient_instructions: followUpInstructions || null,
            }
          : null,
      });
      setShowReviewModal(false);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not complete consultation.");
    } finally {
      setFinalizing(false);
    }
  };

  const handleAmend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!workspace?.hospitalId || !encounter) return;
    setAmending(true);
    setErrorMsg(null);
    try {
      await amendEncounter(workspace.hospitalId, encounter.encounter_id, {
        amendment_reason: amendReason,
        ...draft,
      });
      setAmendReason("");
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not amend consultation.");
    } finally {
      setAmending(false);
    }
  };

  if (!workspace?.identity) return null;

  const isFinalized = Boolean(encounter?.note.is_finalized);
  const p = medicalFile?.patient;

  return (
    <div className="space-y-6">
      {/* Sticky Patient Identity Header */}
      <header className="sticky top-0 z-10 rounded-2xl border border-slate-200 bg-white/95 backdrop-blur p-4 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/staff/doctor" className="text-xs font-semibold text-[#0E5888] hover:underline">
              ← Doctor Workspace
            </Link>
            {encounter?.token_number && (
              <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-bold text-[#0E5888]">
                Token {encounter.token_number}
              </span>
            )}
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold capitalize text-slate-700">
              {encounter?.status.replace("_", " ") ?? "Loading"}
            </span>
            {p && (
              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                {p.is_returning_patient ? `Returning (${p.prior_completed_visits} prior)` : "New Patient"}
              </span>
            )}
          </div>
          <h1 className="text-lg font-bold text-slate-900">
            {p?.full_name ?? "Loading patient…"} ·{" "}
            <span className="font-mono text-sm text-slate-600">{p?.medical_record_number ?? "No MRN"}</span>
          </h1>
          {p && (
            <p className="text-xs text-slate-500">
              {p.date_of_birth ? `DOB: ${p.date_of_birth}` : p.reported_age_years ? `Approx. Age: ${p.reported_age_years}y` : "Age unknown"} ·{" "}
              Identity: {p.identity_verification_status.replace("_", " ")}
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <span className="text-xs font-medium text-slate-500">
            {saveState === "saving"
              ? "Saving…"
              : saveState === "saved" && lastSavedAt
                ? `Saved · ${new Date(lastSavedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
                : dirty
                  ? "Unsaved changes"
                  : `v${recordVersion}`}
          </span>
          {!isFinalized && (
            <>
              <button
                type="button"
                onClick={() => void performSave(draft, recordVersion)}
                disabled={saveState === "saving"}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Save className="h-3.5 w-3.5" /> Save Draft
              </button>
              <button
                type="button"
                onClick={() => setShowReviewModal(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
              >
                <ClipboardCheck className="h-3.5 w-3.5" /> Review &amp; Complete
              </button>
            </>
          )}
        </div>
      </header>

      {errorMsg && (
        <div role="alert" className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
          {saveState === "conflict" && (
            <button
              type="button"
              onClick={() => void loadAll()}
              className="ml-auto rounded-lg bg-rose-700 px-3 py-1 text-xs font-semibold text-white"
            >
              Reload Latest
            </button>
          )}
        </div>
      )}

      {/* Split-View Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Patient Medical History, Allergies & Vitals */}
        <aside className="lg:col-span-5 space-y-5">
          {/* Allergies */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <ShieldAlert className="h-4 w-4 text-rose-600" />
              Allergies
            </div>
            {medicalFile?.allergies.length ? (
              <ul className="space-y-1.5 text-xs">
                {medicalFile.allergies.map((a) => (
                  <li key={a.allergy_id} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2">
                    <span className="font-semibold text-slate-900">{a.substance}</span>
                    <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 border border-slate-200">
                      {a.verification_status.replace("_", " ")}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-slate-500">Allergy status: Not yet assessed (do not assume no known allergies).</p>
            )}
            <form onSubmit={handleAddAllergy} className="flex gap-2 pt-1">
              <input
                type="text"
                placeholder="Substance or 'No known allergies'"
                value={allergySub}
                onChange={(e) => setAllergySub(e.target.value)}
                className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
              />
              <select
                value={allergyStatus}
                onChange={(e) => setAllergyStatus(e.target.value)}
                className="rounded-lg border border-slate-300 px-2 py-1.5 text-xs"
              >
                <option value="clinician_confirmed">Confirmed</option>
                <option value="patient_reported">Patient reported</option>
                <option value="explicit_negative">Explicit negative</option>
                <option value="unknown">Unknown</option>
              </select>
              <button type="submit" className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white">
                Add
              </button>
            </form>
          </section>

          {/* Vitals */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <HeartPulse className="h-4 w-4 text-[#0E5888]" />
              Vitals
            </div>
            {encounter?.vitals.length ? (
              <ul className="space-y-1.5 text-xs">
                {encounter.vitals.map((v) => (
                  <li key={v.vital_id} className="rounded-lg bg-slate-50 p-2.5 text-slate-700">
                    BP: {v.systolic_bp_mmhg ?? "—"}/{v.diastolic_bp_mmhg ?? "—"} mmHg · HR: {v.heart_rate_bpm ?? "—"} bpm · Temp:{" "}
                    {v.temperature_c ?? "—"} °C · SpO2: {v.spo2_percent ?? "—"}%
                    {v.bmi_kg_m2 ? ` · BMI: ${v.bmi_kg_m2}` : ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-slate-500">No vitals recorded for this encounter yet.</p>
            )}
            <form onSubmit={handleSaveVitals} className="grid grid-cols-3 gap-2 text-xs pt-1">
              <input type="number" placeholder="Sys BP" value={bpSys} onChange={(e) => setBpSys(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" placeholder="Dia BP" value={bpDia} onChange={(e) => setBpDia(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" placeholder="HR bpm" value={hr} onChange={(e) => setHr(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" step="0.1" placeholder="Temp °C" value={tempC} onChange={(e) => setTempC(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" placeholder="SpO2 %" value={spo2} onChange={(e) => setSpo2(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" step="0.1" placeholder="Wt kg" value={weightKg} onChange={(e) => setWeightKg(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <input type="number" step="0.1" placeholder="Ht cm" value={heightCm} onChange={(e) => setHeightCm(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
              <button type="submit" className="col-span-2 rounded-lg bg-[#0E5888] px-3 py-1.5 font-semibold text-white">
                Record Vitals
              </button>
            </form>
          </section>

          {/* Prior Visits Timeline */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <History className="h-4 w-4 text-[#0E5888]" />
                Previous Visits
              </div>
              {p && (
                <Link href={`/staff/doctor/patients/${p.patient_id}`} className="text-xs font-semibold text-[#0E5888] hover:underline">
                  Full File
                </Link>
              )}
            </div>
            {medicalFile?.encounters.filter((e) => e.encounter_id !== encounterId).length ? (
              <ul className="space-y-2.5 text-xs">
                {medicalFile.encounters
                  .filter((e) => e.encounter_id !== encounterId)
                  .map((prev) => (
                    <li key={prev.encounter_id} className="rounded-xl border border-slate-100 bg-slate-50 p-3 space-y-1">
                      <div className="flex justify-between font-semibold text-slate-900">
                        <span>{new Date(prev.started_at).toLocaleDateString()} · {prev.doctor_name}</span>
                        <span className="capitalize text-slate-500">{prev.status}</span>
                      </div>
                      <p className="text-slate-600">{prev.note?.assessment ?? prev.note?.chief_complaint ?? "No summary recorded."}</p>
                    </li>
                  ))}
              </ul>
            ) : (
              <p className="text-xs text-slate-500">No prior visits recorded.</p>
            )}
          </section>
        </aside>

        {/* Right: Structured Clinical Documentation */}
        <section className="lg:col-span-7 space-y-6">
          <DoctorDictationPanel
            hospitalId={workspace.hospitalId}
            encounterId={encounterId}
            disabled={isFinalized}
            onApplied={async () => {
              await loadAll();
              setRxRefreshSignal((n) => n + 1);
            }}
          />
          <div className="rounded-2xl border border-slate-200 bg-white p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Activity className="h-4 w-4 text-[#0E5888]" />
              Clinical Documentation
            </div>
            {isFinalized && (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-0.5 text-xs font-semibold text-emerald-800">
                <FileCheck2 className="h-3.5 w-3.5" /> Finalized (Immutable)
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 text-sm">
            {(
              [
                ["chief_complaint", "Chief Complaint"],
                ["presenting_history", "Presenting History"],
                ["past_medical_history", "Relevant Past Medical History"],
                ["examination_findings", "Examination Findings"],
                ["assessment", "Clinician Assessment"],
                ["diagnosis", "Clinician-Entered Diagnosis"],
                ["management_plan", "Management Plan"],
                ["patient_instructions", "Patient Instructions"],
              ] as Array<[keyof DraftFields, string]>
            ).map(([field, label]) => (
              <div key={field}>
                <label htmlFor={`field-${field}`} className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
                  {label}
                </label>
                <textarea
                  id={`field-${field}`}
                  rows={field === "chief_complaint" || field === "diagnosis" ? 2 : 3}
                  value={draft[field]}
                  onChange={(e) => updateField(field, e.target.value)}
                  disabled={isFinalized && !amendReason}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-[#0E5888] focus:outline-none disabled:bg-slate-50"
                />
              </div>
            ))}
          </div>

          {isFinalized && (
            <form onSubmit={handleAmend} className="rounded-xl border border-amber-200 bg-amber-50 p-4 space-y-3">
              <p className="text-xs font-bold text-amber-900">Create Audited Amendment (Original version preserved)</p>
              <input
                type="text"
                required
                placeholder="Amendment reason (required)"
                value={amendReason}
                onChange={(e) => setAmendReason(e.target.value)}
                className="w-full rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs"
              />
              <button
                type="submit"
                disabled={amending || amendReason.trim().length < 3}
                className="rounded-lg bg-amber-800 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
              >
                {amending ? "Recording Amendment…" : "Save Amendment Version"}
              </button>
            </form>
          )}
          </div>
          <PrescriptionBuilder
            hospitalId={workspace.hospitalId}
            encounterId={encounterId}
            refreshSignal={rxRefreshSignal}
          />
          {p?.patient_id && (
            <DiagnosticsOrderPanel
              hospitalId={workspace.hospitalId}
              patientId={p.patient_id}
              appointmentId={encounter?.appointment_id ?? null}
              encounterId={encounterId}
              doctorId={encounter?.doctor_id ?? null}
            />
          )}
        </section>
      </div>

      {/* Review & Complete Consultation Modal */}
      {showReviewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl space-y-4">
            <h2 className="text-lg font-bold text-slate-900">Review &amp; Complete Consultation</h2>
            <div className="rounded-xl bg-slate-50 p-3.5 text-xs space-y-1 text-slate-700 border border-slate-200">
              <p><strong>Patient:</strong> {p?.full_name} ({p?.medical_record_number ?? "—"})</p>
              <p><strong>Chief Complaint:</strong> {draft.chief_complaint || "Not entered"}</p>
              <p><strong>Assessment:</strong> {draft.assessment || "Not entered"}</p>
              <p><strong>Diagnosis:</strong> {draft.diagnosis || "Not entered"}</p>
            </div>

            <div className="space-y-2.5 text-xs">
              <label className="flex items-center gap-2 font-semibold text-slate-800">
                <input
                  type="checkbox"
                  checked={followUpRecommended}
                  onChange={(e) => setFollowUpRecommended(e.target.checked)}
                />
                Recommend Follow-up Visit
              </label>
              {followUpRecommended && (
                <div className="grid grid-cols-2 gap-2">
                  <input type="date" value={followUpDate} onChange={(e) => setFollowUpDate(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5" />
                  <input type="text" placeholder="Interval (e.g. 2 weeks)" value={followUpInterval} onChange={(e) => setFollowUpInterval(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5" />
                  <input type="text" placeholder="Follow-up reason" value={followUpReason} onChange={(e) => setFollowUpReason(e.target.value)} className="col-span-2 rounded-lg border border-slate-300 px-2.5 py-1.5" />
                  <input type="text" placeholder="Patient instructions" value={followUpInstructions} onChange={(e) => setFollowUpInstructions(e.target.value)} className="col-span-2 rounded-lg border border-slate-300 px-2.5 py-1.5" />
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowReviewModal(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700"
              >
                Back to Edit
              </button>
              <button
                type="button"
                disabled={finalizing}
                onClick={() => void handleFinalize()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                {finalizing ? "Finalizing…" : "Confirm & Complete Consultation"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ConsultationPage({ params }: { params: Promise<{ encounterId: string }> }) {
  const { encounterId } = use(params);
  return (
    <StaffWorkspace>
      <ConsultationWorkspaceInner encounterId={encounterId} />
    </StaffWorkspace>
  );
}
