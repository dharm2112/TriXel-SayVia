"use client";

import { use, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { FileText, History } from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { DiagnosticsOrderPanel } from "@/components/doctor/DiagnosticsOrderPanel";
import { fetchPatientMedicalFile, type PatientMedicalFile } from "@/lib/doctor-api";

function DoctorPatientFileInner({ patientId }: { patientId: string }) {
  const workspace = useContext(StaffWorkspaceContext);
  const [file, setFile] = useState<PatientMedicalFile | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!workspace?.hospitalId) return;
    let cancelled = false;
    void fetchPatientMedicalFile(workspace.hospitalId, patientId)
      .then((res) => {
        if (!cancelled) setFile(res);
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : "Could not load medical file.");
      });
    return () => {
      cancelled = true;
    };
  }, [workspace?.hospitalId, patientId]);

  if (!workspace?.identity) return null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between border-b border-slate-200 pb-4">
        <div>
          <Link href="/staff/doctor" className="text-xs font-semibold text-[#0E5888] hover:underline">
            ← Back to Doctor Workspace
          </Link>
          <h1 className="mt-1 text-2xl font-bold text-slate-900">
            {file ? file.patient.full_name : "Patient Medical File"}
          </h1>
          {file && (
            <p className="text-xs text-slate-500 font-mono">
              MRN: {file.patient.medical_record_number ?? "Unassigned"} ·{" "}
              {file.patient.is_returning_patient ? `${file.patient.prior_completed_visits} completed visits` : "New patient"}
            </p>
          )}
        </div>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {errorMsg}
        </div>
      )}

      {file && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="space-y-4">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2">
              <h2 className="text-sm font-bold text-slate-900">Allergies</h2>
              {file.allergies.length === 0 ? (
                <p className="text-xs text-slate-500">Not assessed.</p>
              ) : (
                <ul className="space-y-1 text-xs">
                  {file.allergies.map((a) => (
                    <li key={a.allergy_id} className="flex justify-between">
                      <span className="font-medium">{a.substance}</span>
                      <span className="text-slate-500">{a.verification_status}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2">
              <h2 className="text-sm font-bold text-slate-900">Conditions &amp; Medications</h2>
              <p className="text-xs text-slate-600">Conditions: {file.conditions.map((c) => c.name).join(", ") || "None recorded"}</p>
              <p className="text-xs text-slate-600">Medications: {file.medications.map((m) => m.medication_name).join(", ") || "None recorded"}</p>
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2">
              <h2 className="text-sm font-bold text-slate-900">Prescription History</h2>
              {!file.prescriptions || file.prescriptions.length === 0 ? (
                <p className="text-xs text-slate-500">No prescriptions recorded yet.</p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {file.prescriptions.map((rx) => (
                    <li key={rx.prescription_id} className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
                      <div className="flex items-center justify-between font-semibold text-slate-900">
                        <span>{rx.prescription_reference} (v{rx.current_version})</span>
                        <span className="uppercase text-[10px] text-slate-600">{rx.status}</span>
                      </div>
                      <div className="text-slate-600 mt-1">
                        {rx.items.map((it) => `${it.medication_name} ${it.strength ?? ""}${it.strength_unit ?? ""}`).join(", ") || "No items"}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2">
              <h2 className="text-sm font-bold text-slate-900">Pharmacy Supply History</h2>
              {!file.dispense_history || file.dispense_history.length === 0 ? (
                <p className="text-xs text-slate-500">No pharmacy handovers recorded yet.</p>
              ) : (
                <ul className="space-y-2 text-xs">
                  {file.dispense_history.map((dh) => (
                    <li key={dh.dispense_id} className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
                      <div className="flex items-center justify-between font-semibold text-slate-900">
                        <span>{dh.receipt_reference}</span>
                        <span className="uppercase text-[10px] text-slate-600">{dh.status.replaceAll("_", " ")}</span>
                      </div>
                      <div className="text-slate-600 mt-1">
                        {dh.items.map((it) => `${it.medication_name}: ${it.supplied_quantity} ${it.quantity_unit}`).join(", ")}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <History className="h-4 w-4 text-[#0E5888]" />
              Longitudinal Consultation Timeline
            </div>
            {file.encounters.length === 0 ? (
              <p className="text-sm text-slate-500">No consultations recorded yet.</p>
            ) : (
              <ul className="space-y-3">
                {file.encounters.map((enc) => (
                  <li key={enc.encounter_id} className="rounded-xl border border-slate-200 p-4 space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-bold text-slate-900">
                        {new Date(enc.started_at).toLocaleDateString()} · {enc.doctor_name} ({enc.department_name})
                      </span>
                      <Link
                        href={`/staff/doctor/consultation/${enc.encounter_id}`}
                        className="inline-flex items-center gap-1 font-semibold text-[#0E5888] hover:underline"
                      >
                        <FileText className="h-3.5 w-3.5" /> Open
                      </Link>
                    </div>
                    <p className="text-xs text-slate-700">
                      <strong>Assessment:</strong> {enc.note?.assessment ?? "—"}
                    </p>
                    <p className="text-xs text-slate-700">
                      <strong>Diagnosis:</strong> {enc.note?.diagnosis ?? "—"}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <DiagnosticsOrderPanel hospitalId={workspace.hospitalId} patientId={patientId} />
        </div>
      )}
    </div>
  );
}

export default function DoctorPatientFilePage({ params }: { params: Promise<{ patientId: string }> }) {
  const { patientId } = use(params);
  return (
    <StaffWorkspace>
      <DoctorPatientFileInner patientId={patientId} />
    </StaffWorkspace>
  );
}
