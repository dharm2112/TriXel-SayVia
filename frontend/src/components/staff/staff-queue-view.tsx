"use client";

import { useCallback, useContext, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Check,
  Clock,
  KeyRound,
  Megaphone,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  SkipForward,
  UserCheck,
  UserX,
  XCircle,
} from "lucide-react";

import { StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { readCsrfToken } from "@/lib/api/client";
import {
  connectQueueWebSocket,
  type StaffQueueEntry,
  type StaffQueueListResponse,
} from "@/lib/queue-api";

interface DirectoryDepartment {
  department_id: string;
  name: string;
}

interface DirectoryDoctor {
  doctor_id: string;
  department_id: string;
  department_name: string;
  display_name: string;
  specialty: string;
}

export function StaffQueueView() {
  const workspace = useContext(StaffWorkspaceContext);
  const [entries, setEntries] = useState<StaffQueueEntry[]>([]);
  const [currentServing, setCurrentServing] = useState<string | null>(null);
  const [waitingCount, setWaitingCount] = useState<number>(0);
  const [isPaused, setIsPaused] = useState<boolean>(false);
  const [delayMinutes, setDelayMinutes] = useState<number>(0);

  const [departments, setDepartments] = useState<DirectoryDepartment[]>([]);
  const [doctors, setDoctors] = useState<DirectoryDoctor[]>([]);
  const [selectedDepartmentId, setSelectedDepartmentId] = useState<string>("");
  const [selectedDoctorId, setSelectedDoctorId] = useState<string>("");
  const [queueDate, setQueueDate] = useState<string>(
    () => new Date().toISOString().slice(0, 10),
  );

  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [reissuedCred, setReissuedCred] = useState<{ ref: string; secret: string } | null>(null);
  const [confirmCancelEntry, setConfirmCancelEntry] = useState<StaffQueueEntry | null>(null);
  const [rescheduleEntry, setRescheduleEntry] = useState<StaffQueueEntry | null>(null);
  const [rescheduleDoctorId, setRescheduleDoctorId] = useState<string>("");
  const [rescheduleSlots, setRescheduleSlots] = useState<Array<{ slot_id: string; starts_at: string; doctor_name: string }>>([]);
  const [rescheduleSlotId, setRescheduleSlotId] = useState<string>("");

  // Load real directory options so doctor/department filters work even when queue is empty
  useEffect(() => {
    if (!workspace?.hospitalId) return;
    let cancelled = false;
    void fetch("/api/v1/staff/appointment-options", {
      credentials: "include",
      cache: "no-store",
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: { departments?: DirectoryDepartment[]; doctors?: DirectoryDoctor[] } | null) => {
        if (cancelled || !data) return;
        setDepartments(data.departments ?? []);
        setDoctors(data.doctors ?? []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [workspace?.hospitalId]);

  const loadQueue = useCallback(async () => {
    if (!workspace?.hospitalId) return;
    setLoading(true);
    setErrorMessage(null);
    try {
      const qs = new URLSearchParams({ date: queueDate });
      if (selectedDepartmentId) qs.set("department_id", selectedDepartmentId);
      if (selectedDoctorId) qs.set("doctor_id", selectedDoctorId);
      const res = await fetch(`/api/v1/staff/queue?${qs.toString()}`, {
        credentials: "include",
        cache: "no-store",
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
        throw new Error(body?.detail?.message || `Failed to load queue (${res.status})`);
      }
      const data = (await res.json()) as StaffQueueListResponse;
      setEntries(data.entries);
      setCurrentServing(data.current_serving_token);
      setWaitingCount(data.waiting_count);
      setIsPaused(Boolean(data.is_paused));
      setDelayMinutes(Number(data.delay_minutes ?? 0));
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not load queue.");
    } finally {
      setLoading(false);
    }
  }, [workspace?.hospitalId, queueDate, selectedDepartmentId, selectedDoctorId]);

  useEffect(() => {
    void Promise.resolve().then(() => loadQueue());
  }, [loadQueue]);

  useEffect(() => {
    if (!workspace?.hospitalId) return;
    return connectQueueWebSocket(() => {
      void loadQueue();
    });
  }, [workspace?.hospitalId, loadQueue]);

  const filteredDoctors = useMemo(() => {
    if (!selectedDepartmentId) return doctors;
    return doctors.filter((d) => d.department_id === selectedDepartmentId);
  }, [doctors, selectedDepartmentId]);

  const handleCallNext = async () => {
    if (!workspace) return;
    setBusyId("call-next");
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await fetch("/api/v1/staff/queue/call-next", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({
          queue_date: queueDate,
          doctor_id: selectedDoctorId || null,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
        throw new Error(body?.detail?.message || "No waiting patients to call.");
      }
      const called = (await res.json()) as { token_number: string };
      setStatusMessage(`Called token ${called.token_number}`);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not call next patient.");
    } finally {
      setBusyId(null);
    }
  };

  const handleTogglePause = async () => {
    if (!workspace || !selectedDoctorId) {
      setErrorMessage("Select a specific doctor to pause or resume their queue.");
      return;
    }
    setBusyId("pause-toggle");
    setErrorMessage(null);
    try {
      const endpoint = isPaused ? "/api/v1/staff/queue/resume" : "/api/v1/staff/queue/pause";
      const res = await fetch(endpoint, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({
          doctor_id: selectedDoctorId,
          queue_date: queueDate,
          pause_reason: isPaused ? null : "Doctor break",
        }),
      });
      if (!res.ok) throw new Error("Could not update queue pause state.");
      setStatusMessage(isPaused ? "Doctor queue resumed." : "Doctor queue paused.");
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Pause toggle failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleRecordDelay = async (mins: number) => {
    if (!workspace || !selectedDoctorId) {
      setErrorMessage("Select a specific doctor to record a queue delay.");
      return;
    }
    setBusyId("delay");
    setErrorMessage(null);
    try {
      const res = await fetch("/api/v1/staff/queue/delay", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({
          doctor_id: selectedDoctorId,
          queue_date: queueDate,
          delay_minutes: mins,
        }),
      });
      if (!res.ok) throw new Error("Could not update delay.");
      setStatusMessage(mins > 0 ? `Recorded ${mins} min delay.` : "Cleared queue delay.");
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Delay update failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleCheckIn = async (entry: StaffQueueEntry, allowOverride = false) => {
    if (!workspace || !entry.appointment_id) return;
    setBusyId(entry.queue_entry_id);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/staff/queue/check-in/${entry.appointment_id}`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({
          allow_override: allowOverride,
          override_reason: allowOverride ? "Receptionist walk-in / early override" : null,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { code?: string; message?: string } } | null;
        if (
          !allowOverride &&
          body?.detail?.code &&
          ["CHECKIN_TOO_EARLY", "CHECKIN_TOO_LATE", "CHECKIN_FUTURE_DATE"].includes(body.detail.code)
        ) {
          throw new Error(`${body.detail.message} Use Override Check-In if authorized.`);
        }
        throw new Error(body?.detail?.message || "Could not check in patient.");
      }
      setStatusMessage(`Token ${entry.token_number} checked in.`);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Check-in failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleStatusUpdate = async (entry: StaffQueueEntry, newStatus: string) => {
    if (!workspace) return;
    setBusyId(entry.queue_entry_id);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/staff/queue/${entry.queue_entry_id}`, {
        method: "PATCH",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({ status: newStatus }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
        throw new Error(body?.detail?.message || "Could not update queue status.");
      }
      setStatusMessage(`Token ${entry.token_number} → ${newStatus}`);
      setConfirmCancelEntry(null);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleRecall = async (entry: StaffQueueEntry) => {
    if (!workspace) return;
    setBusyId(entry.queue_entry_id);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/staff/queue/recall/${entry.queue_entry_id}`, {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": readCsrfToken() ?? "" },
      });
      if (!res.ok) throw new Error("Could not recall patient.");
      setStatusMessage(`Recalled token ${entry.token_number}`);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Recall failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleReissueTracking = async (entry: StaffQueueEntry) => {
    if (!workspace || !entry.appointment_id) return;
    setBusyId(entry.queue_entry_id);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/staff/appointments/${entry.appointment_id}/reissue-tracking`, {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": readCsrfToken() ?? "" },
      });
      if (!res.ok) throw new Error("Could not reissue tracking credential.");
      const data = (await res.json()) as { tracking_reference: string; tracking_secret: string };
      setReissuedCred({ ref: data.tracking_reference, secret: data.tracking_secret });
      setStatusMessage(`Issued fresh tracking credential for ${entry.token_number}`);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Reissue failed.");
    } finally {
      setBusyId(null);
    }
  };

  const loadSlotsForReschedule = async (doctorId: string) => {
    try {
      const qs = new URLSearchParams({ date: queueDate, doctor_id: doctorId });
      const res = await fetch(`/api/v1/staff/appointment-slots?${qs.toString()}`, {
        credentials: "include",
        cache: "no-store",
      });
      if (!res.ok) return;
      const list = (await res.json()) as Array<{ slot_id: string; starts_at: string; doctor_name: string }>;
      setRescheduleSlots(list);
      setRescheduleSlotId(list[0]?.slot_id ?? "");
    } catch {
      // Ignore slot load errors
    }
  };

  const openRescheduleModal = (entry: StaffQueueEntry) => {
    setRescheduleEntry(entry);
    setRescheduleDoctorId(entry.doctor_id);
    setRescheduleSlots([]);
    setRescheduleSlotId("");
    void loadSlotsForReschedule(entry.doctor_id);
  };

  const handleConfirmReschedule = async () => {
    if (!workspace || !rescheduleEntry?.appointment_id || !rescheduleSlotId) return;
    setBusyId(rescheduleEntry.queue_entry_id);
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/staff/appointments/${rescheduleEntry.appointment_id}/reschedule`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": readCsrfToken() ?? "",
        },
        body: JSON.stringify({
          slot_id: rescheduleSlotId,
          doctor_id: rescheduleDoctorId || null,
        }),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: { message?: string } } | null;
        throw new Error(body?.detail?.message || "Could not reschedule appointment.");
      }
      setStatusMessage(`Rescheduled token ${rescheduleEntry.token_number}`);
      setRescheduleEntry(null);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Reschedule failed.");
    } finally {
      setBusyId(null);
    }
  };

  const completedCount = entries.filter((e) => e.status === "completed").length;
  const noShowCount = entries.filter((e) => e.status === "no_show").length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-[#0F172A]">Live Queue &amp; Check-in Control</h1>
          <p className="text-sm text-[#475569]">
            Doctor-scoped real-time queue for {queueDate}
            {delayMinutes > 0 ? ` · +${delayMinutes}m delay` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <input
            type="date"
            aria-label="Queue date"
            value={queueDate}
            onChange={(e) => setQueueDate(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          />
          <select
            aria-label="Filter by department"
            value={selectedDepartmentId}
            onChange={(e) => {
              setSelectedDepartmentId(e.target.value);
              setSelectedDoctorId("");
            }}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            <option value="">All Departments</option>
            {departments.map((dep) => (
              <option key={dep.department_id} value={dep.department_id}>
                {dep.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by doctor"
            value={selectedDoctorId}
            onChange={(e) => setSelectedDoctorId(e.target.value)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            <option value="">All Doctors</option>
            {filteredDoctors.map((doc) => (
              <option key={doc.doctor_id} value={doc.doctor_id}>
                {doc.display_name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadQueue()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          {selectedDoctorId && (
            <>
              <button
                type="button"
                onClick={() => void handleTogglePause()}
                disabled={busyId === "pause-toggle"}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-semibold ${
                  isPaused
                    ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                    : "border-amber-300 bg-amber-50 text-amber-800"
                }`}
              >
                {isPaused ? <PlayCircle className="h-3.5 w-3.5" /> : <PauseCircle className="h-3.5 w-3.5" />}
                {isPaused ? "Resume Queue" : "Pause Queue"}
              </button>
              <button
                type="button"
                onClick={() => void handleRecordDelay(delayMinutes > 0 ? 0 : 15)}
                disabled={busyId === "delay"}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Clock className="h-3.5 w-3.5" />
                {delayMinutes > 0 ? "Clear Delay" : "+15m Delay"}
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => void handleCallNext()}
            disabled={busyId === "call-next" || waitingCount === 0 || isPaused}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#0E5888] px-4 py-2 text-xs font-semibold text-white hover:bg-[#0B476E] disabled:opacity-50"
          >
            <Megaphone className="h-3.5 w-3.5" />
            Call Next
          </button>
        </div>
      </div>

      {/* Live summary strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <Activity className="h-3.5 w-3.5 text-[#0E5888]" />
            Currently Serving
          </div>
          <p className="mt-1.5 text-2xl font-bold text-[#0E5888]">{currentServing ?? "—"}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <Clock className="h-3.5 w-3.5 text-amber-600" />
            Waiting
          </div>
          <p className="mt-1.5 text-2xl font-bold text-slate-900">{waitingCount}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Completed</div>
          <p className="mt-1.5 text-2xl font-bold text-emerald-700">{completedCount}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">No-Show</div>
          <p className="mt-1.5 text-2xl font-bold text-slate-600">{noShowCount}</p>
        </div>
      </div>

      {statusMessage && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
          {statusMessage}
        </div>
      )}
      {errorMessage && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">
          {errorMessage}
        </div>
      )}
      {reissuedCred && (
        <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 text-xs text-blue-900 flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong>New Private Tracking Credential:</strong> Ref{" "}
            <code className="font-mono font-bold">{reissuedCred.ref}</code> · Secret{" "}
            <code className="font-mono">{reissuedCred.secret}</code>
          </div>
          <button
            type="button"
            onClick={() => setReissuedCred(null)}
            className="rounded-lg border border-blue-300 bg-white px-2.5 py-1 font-semibold"
          >
            Dismiss
          </button>
        </div>
      )}
      {confirmCancelEntry && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 flex flex-wrap items-center justify-between gap-2 text-xs text-rose-900">
          <span>
            Confirm cancellation for token <strong>{confirmCancelEntry.token_number}</strong> ({confirmCancelEntry.patient_name})?
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void handleStatusUpdate(confirmCancelEntry, "cancelled")}
              className="rounded-lg bg-rose-600 px-3 py-1 font-semibold text-white"
            >
              Confirm Cancel
            </button>
            <button
              type="button"
              onClick={() => setConfirmCancelEntry(null)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold text-slate-700"
            >
              Keep
            </button>
          </div>
        </div>
      )}
      {rescheduleEntry && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-bold text-slate-900">
              Reschedule / Reassign Doctor — {rescheduleEntry.token_number} ({rescheduleEntry.patient_name})
            </span>
            <button
              type="button"
              onClick={() => setRescheduleEntry(null)}
              className="text-slate-500 hover:text-slate-800 font-semibold"
            >
              Close
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <select
              aria-label="Reassign doctor"
              value={rescheduleDoctorId}
              onChange={(e) => {
                setRescheduleDoctorId(e.target.value);
                void loadSlotsForReschedule(e.target.value);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2"
            >
              {doctors.map((d) => (
                <option key={d.doctor_id} value={d.doctor_id}>
                  {d.display_name} ({d.department_name})
                </option>
              ))}
            </select>
            <select
              aria-label="Select replacement slot"
              value={rescheduleSlotId}
              onChange={(e) => setRescheduleSlotId(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2"
            >
              {rescheduleSlots.length === 0 ? (
                <option value="">No available slots on {queueDate}</option>
              ) : (
                rescheduleSlots.map((s) => (
                  <option key={s.slot_id} value={s.slot_id}>
                    {new Date(s.starts_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} — {s.doctor_name}
                  </option>
                ))
              )}
            </select>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!rescheduleSlotId || busyId === rescheduleEntry.queue_entry_id}
              onClick={() => void handleConfirmReschedule()}
              className="rounded-lg bg-[#0E5888] px-3.5 py-1.5 font-semibold text-white disabled:opacity-50"
            >
              Confirm Reschedule
            </button>
          </div>
        </div>
      )}

      {/* Queue list */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
        {entries.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No queue tokens found for {queueDate}. Book an appointment to allocate a token.
          </div>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-4 py-3">Token</th>
                <th className="px-4 py-3">Patient</th>
                <th className="px-4 py-3">Doctor / Dept</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {entries.map((entry) => (
                <tr key={entry.queue_entry_id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-3 font-bold text-[#0E5888]">{entry.token_number}</td>
                  <td className="px-4 py-3 font-medium text-slate-900">{entry.patient_name}</td>
                  <td className="px-4 py-3 text-slate-600">
                    <div>{entry.doctor_name}</div>
                    <div className="text-xs text-slate-400">{entry.department_name}</div>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${
                        entry.status === "called" || entry.status === "serving"
                          ? "bg-blue-100 text-blue-800"
                          : entry.status === "waiting" || entry.status === "checked_in"
                            ? "bg-amber-100 text-amber-800"
                            : entry.status === "completed"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {entry.status.replace("_", " ")}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex flex-wrap justify-end gap-1.5">
                      {entry.status === "scheduled" && entry.appointment_id && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleCheckIn(entry, false)}
                            className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-700"
                          >
                            <UserCheck className="h-3 w-3" /> Check In
                          </button>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleCheckIn(entry, true)}
                            className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2 py-1 text-xs font-semibold text-amber-800"
                          >
                            Override
                          </button>
                        </>
                      )}
                      {entry.status === "waiting" && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleStatusUpdate(entry, "serving")}
                            className="inline-flex items-center gap-1 rounded-lg bg-[#0E5888] px-2.5 py-1 text-xs font-semibold text-white"
                          >
                            Start
                          </button>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleStatusUpdate(entry, "skipped")}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-700"
                          >
                            <SkipForward className="h-3 w-3" /> Skip
                          </button>
                        </>
                      )}
                      {entry.status === "called" && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleRecall(entry)}
                            className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2 py-1 text-xs font-semibold text-blue-800"
                          >
                            Recall
                          </button>
                          <button
                            type="button"
                            disabled={busyId === entry.queue_entry_id}
                            onClick={() => void handleStatusUpdate(entry, "serving")}
                            className="inline-flex items-center gap-1 rounded-lg bg-[#0E5888] px-2.5 py-1 text-xs font-semibold text-white"
                          >
                            Start Consult
                          </button>
                        </>
                      )}
                      {(entry.status === "called" || entry.status === "serving") && (
                        <button
                          type="button"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => void handleStatusUpdate(entry, "completed")}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-700"
                        >
                          <Check className="h-3 w-3" /> Complete
                        </button>
                      )}
                      {(entry.status === "skipped" || entry.status === "no_show") && (
                        <button
                          type="button"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => void handleStatusUpdate(entry, "waiting")}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800"
                        >
                          <RotateCcw className="h-3 w-3" /> Rejoin
                        </button>
                      )}
                      {(entry.status === "waiting" || entry.status === "called") && (
                        <button
                          type="button"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => void handleStatusUpdate(entry, "no_show")}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-100"
                        >
                          <UserX className="h-3 w-3" /> No-Show
                        </button>
                      )}
                      {["scheduled", "checked_in", "waiting"].includes(entry.status) && entry.appointment_id && (
                        <button
                          type="button"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => openRescheduleModal(entry)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                        >
                          Reschedule
                        </button>
                      )}
                      {["scheduled", "checked_in", "waiting"].includes(entry.status) && (
                        <button
                          type="button"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => setConfirmCancelEntry(entry)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          <XCircle className="h-3 w-3" /> Cancel
                        </button>
                      )}
                      {entry.appointment_id && !["cancelled", "completed"].includes(entry.status) && (
                        <button
                          type="button"
                          title="Reissue private tracking credential"
                          disabled={busyId === entry.queue_entry_id}
                          onClick={() => void handleReissueTracking(entry)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                        >
                          <KeyRound className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
