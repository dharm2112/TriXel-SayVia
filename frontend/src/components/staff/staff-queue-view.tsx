"use client";

import { useState } from "react";
import { Check, Clock, Megaphone, Plus, UserX } from "lucide-react";

type QueueToken = {
  id: string;
  token: string;
  patient_name: string;
  department: string;
  room: string;
  status: "waiting" | "called" | "completed" | "no_show";
  source: "appointment" | "walk_in";
  time: string;
};

export function StaffQueueView() {
  const [tokens, setTokens] = useState<QueueToken[]>([
    { id: "q-1", token: "VC-201", patient_name: "Ramesh Chandra Shah", department: "General Medicine", room: "Room 101", status: "called", source: "appointment", time: "09:40 AM" },
    { id: "q-2", token: "VC-202", patient_name: "Kavita M. Patel", department: "Cardiology", room: "Room 102", status: "waiting", source: "appointment", time: "09:45 AM" },
    { id: "q-3", token: "W-101", patient_name: "Walk-in Patient A", department: "General Medicine", room: "Room 101", status: "waiting", source: "walk_in", time: "09:50 AM" },
    { id: "q-4", token: "VC-203", patient_name: "Arjun Verma", department: "Orthopedics", room: "Room 104", status: "waiting", source: "appointment", time: "10:00 AM" },
  ]);

  const [isWalkInModalOpen, setIsWalkInModalOpen] = useState(false);
  const [walkInDept, setWalkInDept] = useState("General Medicine");
  const [auditReasonModal, setAuditReasonModal] = useState<{ tokenId: string; nextStatus: "completed" | "no_show" } | null>(null);
  const [auditReason, setAuditReason] = useState("");

  const handleCallNext = (id: string) => {
    setTokens((prev) =>
      prev.map((t) => (t.id === id ? { ...t, status: "called" } : t)),
    );
  };

  const handleCreateWalkIn = (e: React.FormEvent) => {
    e.preventDefault();
    const nextNum = 102 + tokens.filter((t) => t.source === "walk_in").length;
    const newToken: QueueToken = {
      id: `q-${Date.now()}`,
      token: `W-${nextNum}`,
      patient_name: `Walk-in Patient (${walkInDept})`,
      department: walkInDept,
      room: walkInDept === "Cardiology" ? "Room 102" : "Room 101",
      status: "waiting",
      source: "walk_in",
      time: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true }),
    };

    setTokens([...tokens, newToken]);
    setIsWalkInModalOpen(false);
  };

  const handleConfirmStatusChange = () => {
    if (!auditReasonModal) return;
    setTokens((prev) =>
      prev.map((t) =>
        t.id === auditReasonModal.tokenId ? { ...t, status: auditReasonModal.nextStatus } : t,
      ),
    );
    setAuditReasonModal(null);
    setAuditReason("");
  };

  const waitingTokens = tokens.filter((t) => t.status === "waiting");
  const calledTokens = tokens.filter((t) => t.status === "called");

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Queue & Check-in Control</h1>
          <p className="text-sm text-slate-500">Coordinate appointment check-ins and walk-in tokens without automated clinical priority</p>
          <div
            role="note"
            className="mt-2 inline-flex items-center gap-2 px-3 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-600"
          >
            <span className="w-2 h-2 rounded-full bg-amber-500 animate-pulse" />
            <span>Roadmap Status: Queue persistence endpoints deferred in Backend Stage 2 · Interactive client preview active</span>
          </div>
        </div>

        <button
          onClick={() => setIsWalkInModalOpen(true)}
          className="px-5 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-sm shadow-xs transition-all flex items-center gap-2"
        >
          <Plus className="w-4 h-4" />
          <span>Issue New Walk-In Token</span>
        </button>
      </div>

      {/* Main Grid: Waiting vs Called */}
      <div className="grid lg:grid-cols-2 gap-6">
        {/* Waiting List */}
        <div className="p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-amber-500" />
              <h2 className="text-lg font-bold text-slate-900">Waiting Patients ({waitingTokens.length})</h2>
            </div>
          </div>

          <div className="space-y-3">
            {waitingTokens.map((t) => (
              <div
                key={t.id}
                className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 hover:bg-white transition-all flex items-center justify-between gap-3"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xl font-black text-slate-900">{t.token}</span>
                    <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-md bg-slate-200 text-slate-700 font-mono">
                      {t.source}
                    </span>
                  </div>
                  <p className="text-sm font-semibold text-slate-800 mt-1">{t.patient_name}</p>
                  <p className="text-xs text-slate-500 flex items-center gap-1 mt-0.5">
                    <Clock className="w-3 h-3 text-slate-400" />
                    <span>{t.department} · {t.room} · Checked in at {t.time}</span>
                  </p>
                </div>

                <button
                  onClick={() => handleCallNext(t.id)}
                  className="px-4 py-2.5 rounded-xl bg-teal-800 hover:bg-teal-900 text-white font-bold text-xs shadow-xs min-h-[44px] flex items-center gap-1.5"
                >
                  <Megaphone className="w-3.5 h-3.5" />
                  <span>Call Next</span>
                </button>
              </div>
            ))}
          </div>
        </div>

        {/* Called / Active in Consultation */}
        <div className="p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping" />
              <h2 className="text-lg font-bold text-slate-900">Now Consulting ({calledTokens.length})</h2>
            </div>
          </div>

          <div className="space-y-3">
            {calledTokens.map((t) => (
              <div
                key={t.id}
                className="p-4 rounded-xl border-2 border-emerald-300 bg-emerald-50/40 flex items-center justify-between gap-3"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-2xl font-black text-emerald-900">{t.token}</span>
                    <span className="text-xs font-bold text-emerald-800 bg-emerald-100 px-2 py-0.5 rounded-md">
                      In Room {t.room}
                    </span>
                  </div>
                  <p className="text-sm font-bold text-slate-900 mt-1">{t.patient_name}</p>
                  <p className="text-xs text-slate-600">{t.department}</p>
                </div>

                <div className="flex flex-col gap-1.5">
                  <button
                    onClick={() => setAuditReasonModal({ tokenId: t.id, nextStatus: "completed" })}
                    className="px-3.5 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white font-bold text-xs flex items-center gap-1"
                  >
                    <Check className="w-3.5 h-3.5" />
                    <span>Done</span>
                  </button>
                  <button
                    onClick={() => setAuditReasonModal({ tokenId: t.id, nextStatus: "no_show" })}
                    className="px-3.5 py-1.5 rounded-lg border border-slate-300 hover:bg-slate-100 text-slate-600 font-bold text-xs flex items-center gap-1"
                  >
                    <UserX className="w-3.5 h-3.5" />
                    <span>No-Show</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Walk-in Modal */}
      {isWalkInModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="walkin-dialog-title"
        >
          <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl border border-slate-200 p-6 space-y-4 animate-in zoom-in-95">
            <h3 id="walkin-dialog-title" className="text-xl font-bold text-slate-900">
              Issue Walk-in Queue Token
            </h3>
            <p className="text-xs text-slate-500 font-medium">
              Creates a synthetic queue token for unscheduled outpatients. Fictional demo token.
            </p>
            <form onSubmit={handleCreateWalkIn} className="space-y-4">
              <div>
                <label
                  htmlFor="staff-walkin-dept"
                  className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
                >
                  Department
                </label>
                <select
                  id="staff-walkin-dept"
                  value={walkInDept}
                  onChange={(e) => setWalkInDept(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold"
                >
                  <option value="General Medicine">General Medicine</option>
                  <option value="Cardiology">Cardiology</option>
                  <option value="Orthopedics">Orthopedics</option>
                  <option value="Pediatrics">Pediatrics</option>
                </select>
              </div>

              <div className="flex gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsWalkInModalOpen(false)}
                  className="flex-1 py-3 rounded-xl border border-slate-300 font-bold text-sm"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="flex-1 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-sm shadow-xs"
                >
                  Generate Token
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Audit Reason Modal for Queue Changes */}
      {auditReasonModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="queue-audit-dialog-title"
        >
          <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl border border-slate-200 p-6 space-y-4 animate-in zoom-in-95">
            <h3 id="queue-audit-dialog-title" className="text-lg font-bold text-slate-900">
              Record Operational Change Reason
            </h3>
            <p className="text-xs text-slate-600 font-medium">
              Hospital audit requirements: Please provide a safe operational reason code for updating this token to <strong>{auditReasonModal.nextStatus}</strong>.
            </p>
            <div>
              <label htmlFor="staff-queue-audit-reason" className="sr-only">
                Operational change reason
              </label>
              <input
                id="staff-queue-audit-reason"
                type="text"
                required
                value={auditReason}
                onChange={(e) => setAuditReason(e.target.value)}
                placeholder="e.g., consultation concluded, or patient departed"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <div className="flex gap-3 pt-2">
              <button
                onClick={() => setAuditReasonModal(null)}
                className="flex-1 py-2.5 rounded-xl border border-slate-300 font-bold text-sm"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmStatusChange}
                disabled={!auditReason.trim()}
                className="flex-1 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:bg-slate-300 text-white font-bold text-sm"
              >
                Save & Audit
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
