"use client";

import { useCallback, useContext, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";
import {
  Activity,
  CalendarClock,
  CheckCircle2,
  ClipboardList,
  FileText,
  Megaphone,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  Stethoscope,
} from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  doctorCallNext,
  doctorPauseQueue,
  doctorRecall,
  doctorStartConsultation,
  fetchDoctorDashboard,
  type DoctorDashboardData,
} from "@/lib/doctor-api";
import { connectQueueWebSocket } from "@/lib/queue-api";
import { fetchDoctorClarifications, resolveDoctorClarification } from "@/lib/pharmacy-api";

function DoctorDashboardInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const router = useRouter();
  const [data, setData] = useState<DoctorDashboardData | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [clarifications, setClarifications] = useState<
    Array<{
      clarification_id: string;
      pharmacy_order_id: string;
      prescription_id: string;
      reason_category: string;
      explanation: string;
      status: string;
      created_at: string;
    }>
  >([]);

  const hospitalId = workspace?.hospitalId ?? "";

  const loadDashboard = useCallback(async () => {
    if (!hospitalId) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const [res, clarRes] = await Promise.all([
        fetchDoctorDashboard(hospitalId),
        fetchDoctorClarifications(hospitalId).catch(() => []),
      ]);
      setData(res);
      setClarifications(clarRes);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not load doctor workspace.");
    } finally {
      setLoading(false);
    }
  }, [hospitalId]);

  useEffect(() => {
    void Promise.resolve().then(() => loadDashboard());
  }, [loadDashboard]);

  const doctorId = data?.doctor.doctor_id ?? null;
  useEffect(() => {
    if (!doctorId) return;
    return connectQueueWebSocket(
      () => {
        void loadDashboard();
      },
      { doctorId },
    );
  }, [doctorId, loadDashboard]);

  const handleCallNext = async () => {
    if (!workspace?.hospitalId) return;
    setBusy("call-next");
    setErrorMsg(null);
    try {
      const res = await doctorCallNext(workspace.hospitalId, data?.queue_date);
      setStatusMsg(`Called token ${res.token_number}`);
      await loadDashboard();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not call next patient.");
    } finally {
      setBusy(null);
    }
  };

  const handleRecall = async (entryId: string) => {
    if (!workspace?.hospitalId) return;
    setBusy(entryId);
    setErrorMsg(null);
    try {
      const res = await doctorRecall(workspace.hospitalId, entryId);
      setStatusMsg(`Recalled token ${res.token_number}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not recall patient.");
    } finally {
      setBusy(null);
    }
  };

  const handleTogglePause = async () => {
    if (!workspace?.hospitalId || !data) return;
    setBusy("pause");
    setErrorMsg(null);
    try {
      await doctorPauseQueue(workspace.hospitalId, !data.stats.is_paused, data.queue_date);
      await loadDashboard();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not update queue pause state.");
    } finally {
      setBusy(null);
    }
  };

  const handleStartConsult = async (appointmentId: string) => {
    if (!workspace?.hospitalId) return;
    setBusy(appointmentId);
    setErrorMsg(null);
    try {
      const enc = await doctorStartConsultation(workspace.hospitalId, appointmentId);
      router.push(`/staff/doctor/consultation/${enc.encounter_id}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not start consultation.");
      setBusy(null);
    }
  };

  if (!workspace?.identity) return null;

  const currentPatient = data?.queue.find((q) => q.status === "serving" || q.status === "called") ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4">
        <div>
          <p className="text-xs font-bold uppercase tracking-wider text-[#0E5888]">SayVia · Doctor Workspace</p>
          <h1 className="text-2xl font-bold text-slate-900">
            {data ? data.doctor.display_name : "Doctor Dashboard"}
          </h1>
          {data && (
            <p className="text-sm text-slate-600">
              {data.doctor.department_name} · {data.doctor.hospital_name} · {data.queue_date}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/staff"
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Staff Portal
          </Link>
          <button
            type="button"
            onClick={() => void loadDashboard()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          {data && (
            <button
              type="button"
              onClick={() => void handleTogglePause()}
              disabled={busy === "pause"}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold ${
                data.stats.is_paused
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                  : "border-amber-300 bg-amber-50 text-amber-800"
              }`}
            >
              {data.stats.is_paused ? <PlayCircle className="h-3.5 w-3.5" /> : <PauseCircle className="h-3.5 w-3.5" />}
              {data.stats.is_paused ? "Resume Queue" : "Pause Queue"}
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleCallNext()}
            disabled={busy === "call-next" || !data || data.stats.waiting === 0 || data.stats.is_paused}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E] disabled:opacity-50"
          >
            <Megaphone className="h-3.5 w-3.5" />
            Call Next
          </button>
        </div>
      </div>

      {errorMsg && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {errorMsg}
        </div>
      )}
      {statusMsg && (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {statusMsg}
        </div>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Total Today</p>
              <p className="mt-1 text-2xl font-bold text-slate-900">{data.stats.total_appointments}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Scheduled</p>
              <p className="mt-1 text-2xl font-bold text-slate-600">{data.stats.scheduled}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Waiting</p>
              <p className="mt-1 text-2xl font-bold text-amber-700">{data.stats.waiting}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Completed</p>
              <p className="mt-1 text-2xl font-bold text-emerald-700">{data.stats.completed}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold uppercase text-slate-500">Avg Consult</p>
              <p className="mt-1 text-2xl font-bold text-[#0E5888]">{data.stats.avg_consult_minutes}m</p>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Current Patient Card */}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Stethoscope className="h-4 w-4 text-[#0E5888]" />
                Current Patient
              </div>
              {currentPatient ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-3xl font-extrabold text-[#0E5888]">{currentPatient.token_number}</span>
                    <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-semibold text-blue-800 capitalize">
                      {currentPatient.status}
                    </span>
                  </div>
                  <div>
                    <p className="text-base font-bold text-slate-900">{currentPatient.patient_name}</p>
                    <p className="text-xs text-slate-500">
                      MRN: {currentPatient.medical_record_number ?? "Pending assignment"} ·{" "}
                      <span className="capitalize">{currentPatient.identity_verification_status.replace("_", " ")}</span>
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2 pt-1">
                    {data.active_encounter_id ? (
                      <Link
                        href={`/staff/doctor/consultation/${data.active_encounter_id}`}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
                      >
                        <Activity className="h-3.5 w-3.5" /> Resume Consultation
                      </Link>
                    ) : (
                      currentPatient.appointment_id && (
                        <button
                          type="button"
                          disabled={busy === currentPatient.appointment_id}
                          onClick={() => void handleStartConsult(currentPatient.appointment_id!)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E]"
                        >
                          <Stethoscope className="h-3.5 w-3.5" /> Start Consultation
                        </button>
                      )
                    )}
                    {currentPatient.status === "called" && (
                      <button
                        type="button"
                        onClick={() => void handleRecall(currentPatient.queue_entry_id)}
                        className="rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        Recall
                      </button>
                    )}
                    <Link
                      href={`/staff/doctor/patients/${currentPatient.patient_id}`}
                      className="inline-flex items-center gap-1 rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <FileText className="h-3.5 w-3.5" /> Medical File
                    </Link>
                  </div>
                </div>
              ) : (
                <p className="text-sm text-slate-500">
                  No patient is currently called or in consultation. Click <strong>Call Next</strong> to invite the next waiting patient.
                </p>
              )}
            </section>

            {/* Doctor Queue List */}
            <section className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <ClipboardList className="h-4 w-4 text-[#0E5888]" />
                  Doctor Schedule &amp; Live Queue
                </div>
                {data.stats.is_paused && (
                  <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                    Queue Paused
                  </span>
                )}
              </div>
              {data.queue.length === 0 ? (
                <div className="p-8 text-center text-sm text-slate-500">No appointments scheduled for today.</div>
              ) : (
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs font-semibold uppercase text-slate-500 border-b border-slate-100">
                    <tr>
                      <th className="px-4 py-2.5">Token</th>
                      <th className="px-4 py-2.5">Patient</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.queue.map((q) => (
                      <tr key={q.queue_entry_id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-2.5 font-bold text-[#0E5888]">{q.token_number}</td>
                        <td className="px-4 py-2.5">
                          <div className="font-medium text-slate-900">{q.patient_name}</div>
                          <div className="text-xs text-slate-400">
                            {q.medical_record_number ?? "Unassigned MRN"}
                          </div>
                        </td>
                        <td className="px-4 py-2.5">
                          <span className="inline-flex rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold capitalize text-slate-700">
                            {q.status.replace("_", " ")}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right space-x-1.5">
                          <Link
                            href={`/staff/doctor/patients/${q.patient_id}`}
                            className="inline-flex rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                          >
                            File
                          </Link>
                          {["waiting", "called"].includes(q.status) && q.appointment_id && (
                            <button
                              type="button"
                              disabled={busy === q.appointment_id}
                              onClick={() => void handleStartConsult(q.appointment_id!)}
                              className="inline-flex rounded-lg bg-[#0E5888] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[#0B476E]"
                            >
                              Start
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                Recent Completed Consultations
              </div>
              {data.recent_consultations.length === 0 ? (
                <p className="text-xs text-slate-500">No completed consultations yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {data.recent_consultations.map((c) => (
                    <li key={c.encounter_id} className="py-2 flex items-center justify-between">
                      <div>
                        <p className="font-semibold text-slate-900">{c.patient_name}</p>
                        <p className="text-xs text-slate-500">{c.medical_record_number ?? "—"} · {c.status}</p>
                      </div>
                      <Link
                        href={`/staff/doctor/consultation/${c.encounter_id}`}
                        className="text-xs font-semibold text-[#0E5888] hover:underline"
                      >
                        View
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <CalendarClock className="h-4 w-4 text-[#0E5888]" />
                Upcoming Follow-ups
              </div>
              {data.upcoming_follow_ups.length === 0 ? (
                <p className="text-xs text-slate-500">No pending follow-ups.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {data.upcoming_follow_ups.map((f) => (
                    <li key={f.follow_up_id} className="py-2 flex items-center justify-between">
                      <div>
                        <p className="font-semibold text-slate-900">{f.patient_name}</p>
                        <p className="text-xs text-slate-500">
                          {f.suggested_date ?? f.interval_label ?? "Date TBD"} · {f.reason ?? "Follow-up"}
                        </p>
                      </div>
                      <Link
                        href={`/staff/doctor/patients/${f.patient_id}`}
                        className="text-xs font-semibold text-[#0E5888] hover:underline"
                      >
                        File
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          {clarifications.length > 0 && (
            <section className="rounded-2xl border border-amber-200 bg-amber-50/70 p-5 space-y-3">
              <div className="text-sm font-bold text-amber-950">
                Pharmacy Clarification Requests ({clarifications.length})
              </div>
              <ul className="space-y-2 text-xs">
                {clarifications.map((c) => (
                  <li key={c.clarification_id} className="rounded-xl border border-amber-200 bg-white p-3 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-bold uppercase text-amber-900">{c.reason_category.replaceAll("_", " ")}</span>
                      <p className="text-slate-700 mt-0.5">{c.explanation}</p>
                    </div>
                    <button
                      type="button"
                      onClick={async () => {
                        await resolveDoctorClarification(hospitalId, c.clarification_id, "Reviewed and clarified by prescribing doctor");
                        await loadDashboard();
                      }}
                      className="rounded-lg bg-amber-700 px-3 py-1.5 text-xs font-semibold text-white"
                    >
                      Mark Resolved
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      <SayviaCopilotPanel
        roleContext="doctor"
        hospitalId={hospitalId}
        compact
        title="SAYVIA Clinical Copilot"
        subtitle="Query released lab reports and doctor availability"
      />
    </div>
  );
}

export default function DoctorDashboardPage() {
  return (
    <StaffWorkspace>
      <DoctorDashboardInner />
    </StaffWorkspace>
  );
}
