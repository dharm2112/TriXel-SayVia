"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Clock, Radio, WifiOff } from "lucide-react";

export interface QueueTicketProps {
  tokenNumber: string;
  status: string;
  patientsAhead: number | null;
  currentlyServing?: string | null;
  doctorName?: string | null;
  departmentName?: string | null;
  appointmentTime?: string | null;
  estimatedWaitMinutes?: number | null;
  connectionStatus?: "connected" | "reconnecting" | "disconnected";
  lastUpdated?: string | null;
}

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  scheduled: { label: "Scheduled", cls: "bg-slate-100 text-slate-700 border-slate-200" },
  checked_in: { label: "Checked In", cls: "bg-sky-50 text-sky-800 border-sky-200" },
  waiting: { label: "Waiting in Queue", cls: "bg-[#e8f0fc] text-[#2157a8] border-[#bfd0e2]" },
  approaching: { label: "Approaching Turn", cls: "bg-amber-50 text-amber-800 border-amber-200" },
  called: { label: "Called to Room", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  serving: { label: "In Consultation", cls: "bg-teal-50 text-teal-800 border-teal-200" },
  completed: { label: "Completed", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  cancelled: { label: "Cancelled", cls: "bg-rose-50 text-rose-800 border-rose-200" },
  delayed: { label: "Delayed", cls: "bg-amber-50 text-amber-900 border-amber-300" },
};

export function QueueTicket({
  tokenNumber,
  status,
  patientsAhead,
  currentlyServing,
  doctorName,
  departmentName,
  appointmentTime,
  estimatedWaitMinutes,
  connectionStatus = "connected",
  lastUpdated,
}: QueueTicketProps) {
  const [pulseKey, setPulseKey] = useState(0);
  const prevAheadRef = useRef(patientsAhead);
  const [announcement, setAnnouncement] = useState("");

  useEffect(() => {
    if (prevAheadRef.current !== patientsAhead) {
      prevAheadRef.current = patientsAhead;
      const id = requestAnimationFrame(() => {
        setPulseKey((k) => k + 1);
        if (patientsAhead === 0) {
          setAnnouncement(`Token ${tokenNumber}: You are next in line.`);
        } else if (typeof patientsAhead === "number") {
          setAnnouncement(`Token ${tokenNumber}: ${patientsAhead} patient(s) ahead of you.`);
        }
      });
      return () => cancelAnimationFrame(id);
    }
  }, [patientsAhead, tokenNumber]);

  const badge = STATUS_BADGE[status] ?? {
    label: status.replace(/_/g, " "),
    cls: "bg-slate-100 text-slate-700 border-slate-200",
  };

  return (
    <article
      aria-label={`Queue Ticket ${tokenNumber}`}
      className="rounded-2xl border border-[#dce4ee] bg-white p-5 shadow-xs"
    >
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#eef2f6] pb-4">
        <div>
          <span className="text-[11px] font-semibold uppercase tracking-wider text-[#526175]">
            Your Queue Token
          </span>
          <div className="mt-1 font-mono text-3xl font-extrabold tracking-tight text-[#09172d] tabular-nums">
            {tokenNumber}
          </div>
        </div>

        <div className="flex flex-col items-end gap-1.5">
          <span className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${badge.cls}`}>
            {status === "called" || status === "completed" ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : status === "cancelled" ? (
              <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {badge.label}
          </span>

          <span className="inline-flex items-center gap-1 text-[11px] text-[#526175]">
            {connectionStatus === "connected" ? (
              <Radio className="h-3 w-3 text-emerald-600" aria-hidden="true" />
            ) : (
              <WifiOff className="h-3 w-3 text-amber-600" aria-hidden="true" />
            )}
            {connectionStatus === "connected"
              ? "Live updates active"
              : connectionStatus === "reconnecting"
              ? "Reconnecting..."
              : "Disconnected"}
          </span>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
        <div
          key={pulseKey}
          className="rounded-xl bg-[#f5f8fc] p-3 transition-opacity duration-[220ms] ease-out"
        >
          <span className="block text-[11px] font-medium text-[#526175]">Patients Ahead</span>
          <span className="mt-0.5 block text-xl font-bold text-[#101e32] tabular-nums">
            {patientsAhead ?? "—"}
          </span>
        </div>

        <div className="rounded-xl bg-[#f5f8fc] p-3">
          <span className="block text-[11px] font-medium text-[#526175]">Currently Serving</span>
          <span className="mt-0.5 block font-mono text-base font-bold text-[#2157a8] tabular-nums">
            {currentlyServing || "—"}
          </span>
        </div>

        <div className="rounded-xl bg-[#f5f8fc] p-3 col-span-2 sm:col-span-1">
          <span className="block text-[11px] font-medium text-[#526175]">Est. Wait</span>
          <span className="mt-0.5 block text-base font-bold text-[#101e32] tabular-nums">
            {typeof estimatedWaitMinutes === "number" ? `~${estimatedWaitMinutes} min` : "—"}
          </span>
        </div>
      </div>

      {(doctorName || departmentName || appointmentTime || lastUpdated) && (
        <dl className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#eef2f6] pt-3 text-xs text-[#526175]">
          <div>
            {doctorName && <span className="font-semibold text-[#101e32]">{doctorName}</span>}
            {departmentName && <span> · {departmentName}</span>}
            {appointmentTime && <span> · {appointmentTime}</span>}
          </div>
          {lastUpdated && <div className="tabular-nums">Updated {lastUpdated}</div>}
        </dl>
      )}
    </article>
  );
}
