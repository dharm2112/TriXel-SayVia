"use client";

import { useCallback, useContext, useEffect, useState } from "react";
import { Activity, Check, Clock, Megaphone, RefreshCw, UserX } from "lucide-react";

import { StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  connectQueueWebSocket,
  type StaffQueueEntry,
  type StaffQueueListResponse,
} from "@/lib/queue-api";

export function StaffQueueView() {
  const workspace = useContext(StaffWorkspaceContext);
  const [entries, setEntries] = useState<StaffQueueEntry[]>([]);
  const [currentServing, setCurrentServing] = useState<string | null>(null);
  const [waitingCount, setWaitingCount] = useState<number>(0);
  const [queueDate, setQueueDate] = useState<string>(
    () => new Date().toISOString().slice(0, 10),
  );
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    if (!workspace?.hospitalId) return;
    setLoading(true);
    setErrorMessage(null);
    try {
      const data = await workspace.request<StaffQueueListResponse>(
        `/api/v1/staff/queue?date=${encodeURIComponent(queueDate)}`,
        { method: "GET" },
      );
      setEntries(data.entries);
      setCurrentServing(data.current_serving_token);
      setWaitingCount(data.waiting_count);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not load live queue.");
    } finally {
      setLoading(false);
    }
  }, [workspace, queueDate]);

  useEffect(() => {
    if (!workspace?.hospitalId) return;
    let active = true;
    workspace
      .request<StaffQueueListResponse>(
        `/api/v1/staff/queue?date=${encodeURIComponent(queueDate)}`,
        { method: "GET" },
      )
      .then((data) => {
        if (!active) return;
        setEntries(data.entries);
        setCurrentServing(data.current_serving_token);
        setWaitingCount(data.waiting_count);
      })
      .catch((err) => {
        if (!active) return;
        setErrorMessage(err instanceof Error ? err.message : "Could not load live queue.");
      });
    return () => {
      active = false;
    };
  }, [workspace, queueDate]);

  useEffect(() => {
    const disconnect = connectQueueWebSocket(() => {
      void loadQueue();
    });
    return disconnect;
  }, [loadQueue]);

  const handleCallNext = async () => {
    if (!workspace) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await workspace.request<{ token_number: string }>(
        "/api/v1/staff/queue/call-next",
        {
          method: "POST",
          body: JSON.stringify({ queue_date: queueDate }),
        },
      );
      setStatusMessage(`Called next patient: ${res.token_number}`);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "No waiting patients in queue.");
    }
  };

  const handleUpdateStatus = async (
    entryId: string,
    status: "called" | "serving" | "completed" | "no_show" | "cancelled",
  ) => {
    if (!workspace) return;
    setBusyId(entryId);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = await workspace.request<{ token_number: string; status: string }>(
        `/api/v1/staff/queue/${entryId}`,
        {
          method: "PATCH",
          body: JSON.stringify({ status }),
        },
      );
      setStatusMessage(`Token ${res.token_number} updated to ${res.status}.`);
      await loadQueue();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Could not update queue status.");
    } finally {
      setBusyId(null);
    }
  };

  const waitingEntries = entries.filter((e) => e.status === "waiting");
  const activeEntries = entries.filter((e) => e.status === "called" || e.status === "serving");
  const completedEntries = entries.filter(
    (e) => e.status === "completed" || e.status === "no_show" || e.status === "cancelled",
  );

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">
            Live Queue &amp; Check-in Control
          </h1>
          <p className="text-sm text-slate-500">
            Real-time patient queue synchronized with voice &amp; staff bookings
          </p>
          <div className="mt-2 inline-flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800">
            <Activity className="w-3.5 h-3.5 text-emerald-600" />
            <span>
              Now Serving: <strong className="font-mono">{currentServing || "—"}</strong> ·{" "}
              {waitingCount} waiting
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            aria-label="Queue date"
            value={queueDate}
            onChange={(e) => setQueueDate(e.target.value)}
            className="rounded-xl border border-slate-300 px-3 py-2.5 text-sm font-medium text-slate-800"
          />
          <button
            type="button"
            onClick={() => void loadQueue()}
            disabled={loading}
            className="px-4 py-2.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-semibold text-sm flex items-center gap-1.5"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
          <button
            type="button"
            onClick={() => void handleCallNext()}
            disabled={waitingEntries.length === 0}
            className="vc-pressable px-5 py-2.5 rounded-[12px] bg-[#0b4f4a] hover:bg-[#093e3a] disabled:opacity-50 text-white font-bold text-sm flex items-center gap-2 min-h-[44px]"
          >
            <Megaphone className="w-4 h-4" />
            <span>Call Next Patient</span>
          </button>
        </div>
      </div>

      {statusMessage && (
        <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-900">
          {statusMessage}
        </div>
      )}
      {errorMessage && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-900">
          {errorMessage}
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-6">
        <div className="rounded-2xl bg-white border border-slate-200/90 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-black text-slate-900 flex items-center gap-2">
              <Clock className="w-4 h-4 text-amber-600" />
              <span>Waiting Queue ({waitingEntries.length})</span>
            </h2>
          </div>

          {waitingEntries.length === 0 ? (
            <p className="text-sm text-slate-500 py-6 text-center">
              No patients currently waiting for {queueDate}.
            </p>
          ) : (
            <ul className="space-y-3">
              {waitingEntries.map((entry) => (
                <li
                  key={entry.queue_entry_id}
                  className="p-4 rounded-xl border border-slate-200 flex items-center justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-black text-base text-teal-800 bg-teal-50 px-2.5 py-0.5 rounded-lg border border-teal-200">
                        {entry.token_number}
                      </span>
                      <span className="font-bold text-slate-900 text-sm">{entry.patient_name}</span>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      {entry.department_name} · {entry.doctor_name}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={busyId === entry.queue_entry_id}
                    onClick={() => void handleUpdateStatus(entry.queue_entry_id, "called")}
                    className="px-3 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold"
                  >
                    Call
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="rounded-2xl bg-white border border-slate-200/90 p-5 space-y-4">
          <h2 className="text-base font-black text-slate-900 flex items-center gap-2">
            <Megaphone className="w-4 h-4 text-teal-700" />
            <span>Called / Currently Serving ({activeEntries.length})</span>
          </h2>

          {activeEntries.length === 0 ? (
            <p className="text-sm text-slate-500 py-6 text-center">
              No patient is currently called or serving.
            </p>
          ) : (
            <ul className="space-y-3">
              {activeEntries.map((entry) => (
                <li
                  key={entry.queue_entry_id}
                  className="p-4 rounded-xl border border-teal-200 bg-teal-50/40 flex flex-wrap items-center justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-black text-base text-teal-900 bg-white px-2.5 py-0.5 rounded-lg border border-teal-300">
                        {entry.token_number}
                      </span>
                      <span className="font-bold text-slate-900 text-sm">{entry.patient_name}</span>
                      <span className="text-[11px] font-bold uppercase px-2 py-0.5 rounded bg-teal-100 text-teal-800">
                        {entry.status}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 mt-1">
                      {entry.department_name} · {entry.doctor_name}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {entry.status === "called" && (
                      <button
                        type="button"
                        disabled={busyId === entry.queue_entry_id}
                        onClick={() => void handleUpdateStatus(entry.queue_entry_id, "serving")}
                        className="px-3 py-1.5 rounded-lg bg-sky-700 hover:bg-sky-800 text-white text-xs font-bold"
                      >
                        Serve
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busyId === entry.queue_entry_id}
                      onClick={() => void handleUpdateStatus(entry.queue_entry_id, "completed")}
                      className="px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold flex items-center gap-1"
                    >
                      <Check className="w-3.5 h-3.5" />
                      <span>Complete</span>
                    </button>
                    <button
                      type="button"
                      disabled={busyId === entry.queue_entry_id}
                      onClick={() => void handleUpdateStatus(entry.queue_entry_id, "no_show")}
                      className="px-3 py-1.5 rounded-lg border border-rose-300 bg-white hover:bg-rose-50 text-rose-700 text-xs font-bold flex items-center gap-1"
                    >
                      <UserX className="w-3.5 h-3.5" />
                      <span>No Show</span>
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {completedEntries.length > 0 && (
            <div className="pt-3 border-t border-slate-100 text-xs text-slate-500">
              Completed / Closed today: {completedEntries.length}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
