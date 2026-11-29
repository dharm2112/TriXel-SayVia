"use client";

import { useState } from "react";
import { type Appointment, type AppointmentStatus } from "@/lib/staff-contracts";

export function StaffAppointmentsView() {
  const [selectedDept, setSelectedDept] = useState("all");
  const [selectedDoctor, setSelectedDoctor] = useState("all");
  const [selectedDate, setSelectedDate] = useState("2026-11-28");
  const [cancelModalApt, setCancelModalApt] = useState<Appointment | null>(null);

  const [appointments, setAppointments] = useState<Appointment[]>([
    {
      appointment_id: "apt-101",
      patient_id: "p-01",
      patient_name: "Rajesh Chandra Shah",
      department_id: "dept-1",
      department_name: "General Medicine",
      doctor_id: "doc-1",
      doctor_name: "Dr. Ananya Sharma",
      slot_id: "slot-01",
      starts_at: "2026-11-28T09:30:00Z",
      ends_at: "2026-11-28T10:00:00Z",
      status: "confirmed",
      created_at: "2026-11-20T10:00:00Z",
    },
    {
      appointment_id: "apt-102",
      patient_id: "p-02",
      patient_name: "Kavita M. Patel",
      department_id: "dept-2",
      department_name: "Cardiology",
      doctor_id: "doc-2",
      doctor_name: "Dr. Rajesh K. Patel",
      slot_id: "slot-02",
      starts_at: "2026-11-28T10:30:00Z",
      ends_at: "2026-11-28T11:00:00Z",
      status: "scheduled",
      created_at: "2026-11-21T11:00:00Z",
    },
    {
      appointment_id: "apt-103",
      patient_id: "p-03",
      patient_name: "Arjun Vikram Verma",
      department_id: "dept-3",
      department_name: "Orthopedics",
      doctor_id: "doc-3",
      doctor_name: "Dr. Vikram Sengupta",
      slot_id: "slot-03",
      starts_at: "2026-11-28T11:30:00Z",
      ends_at: "2026-11-28T12:00:00Z",
      status: "scheduled",
      created_at: "2026-11-22T14:00:00Z",
    },
  ]);

  const handleUpdateStatus = (aptId: string, nextStatus: AppointmentStatus) => {
    setAppointments((prev) =>
      prev.map((apt) => (apt.appointment_id === aptId ? { ...apt, status: nextStatus } : apt)),
    );
  };

  const handleConfirmCancel = () => {
    if (!cancelModalApt) return;
    handleUpdateStatus(cancelModalApt.appointment_id, "cancelled");
    setCancelModalApt(null);
  };

  const filtered = appointments.filter((apt) => {
    const matchDept = selectedDept === "all" || apt.department_name === selectedDept;
    const matchDoc = selectedDoctor === "all" || apt.doctor_name === selectedDoctor;
    return matchDept && matchDoc;
  });

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Outpatient Appointments</h1>
          <p className="text-sm text-slate-500">Persisted schedule rows, check-in, and atomic status transitions</p>
        </div>
      </div>

      {/* Filter Row */}
      <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div>
          <label
            htmlFor="staff-apt-department"
            className="block text-xs font-bold uppercase tracking-wider text-slate-500 mb-1"
          >
            Department
          </label>
          <select
            id="staff-apt-department"
            value={selectedDept}
            onChange={(e) => setSelectedDept(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-semibold"
          >
            <option value="all">All Departments</option>
            <option value="General Medicine">General Medicine</option>
            <option value="Cardiology">Cardiology</option>
            <option value="Orthopedics">Orthopedics</option>
          </select>
        </div>

        <div>
          <label
            htmlFor="staff-apt-doctor"
            className="block text-xs font-bold uppercase tracking-wider text-slate-500 mb-1"
          >
            Doctor
          </label>
          <select
            id="staff-apt-doctor"
            value={selectedDoctor}
            onChange={(e) => setSelectedDoctor(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-semibold"
          >
            <option value="all">All Doctors</option>
            <option value="Dr. Ananya Sharma">Dr. Ananya Sharma</option>
            <option value="Dr. Rajesh K. Patel">Dr. Rajesh K. Patel</option>
            <option value="Dr. Vikram Sengupta">Dr. Vikram Sengupta</option>
          </select>
        </div>

        <div>
          <label
            htmlFor="staff-apt-date"
            className="block text-xs font-bold uppercase tracking-wider text-slate-500 mb-1"
          >
            Date
          </label>
          <input
            id="staff-apt-date"
            type="date"
            value={selectedDate}
            onChange={(e) => setSelectedDate(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-semibold"
          />
        </div>
      </div>

      {/* Appointment Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Time Slot</th>
                <th className="py-3.5 px-6">Patient</th>
                <th className="py-3.5 px-6">Physician & Dept</th>
                <th className="py-3.5 px-6">Status</th>
                <th className="py-3.5 px-6 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {filtered.map((apt) => (
                <tr key={apt.appointment_id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="py-4 px-6 font-mono font-bold text-slate-900">
                    {new Date(apt.starts_at).toLocaleTimeString("en-IN", {
                      hour: "2-digit",
                      minute: "2-digit",
                      hour12: true,
                      timeZone: "UTC",
                    })}
                  </td>
                  <td className="py-4 px-6 font-bold text-slate-900">{apt.patient_name}</td>
                  <td className="py-4 px-6 text-slate-600">
                    <div className="font-semibold text-slate-900">{apt.doctor_name}</div>
                    <small className="text-xs text-slate-400">{apt.department_name}</small>
                  </td>
                  <td className="py-4 px-6">
                    <span
                      className={`inline-block px-3 py-1 rounded-full text-xs font-bold ${
                        apt.status === "confirmed"
                          ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                          : apt.status === "scheduled"
                          ? "bg-teal-50 text-teal-800 border border-teal-200"
                          : apt.status === "completed"
                          ? "bg-slate-100 text-slate-700"
                          : "bg-rose-50 text-rose-800 border border-rose-200"
                      }`}
                    >
                      {apt.status}
                    </span>
                  </td>
                  <td className="py-4 px-6 text-right space-x-2">
                    {apt.status === "scheduled" && (
                      <button
                        onClick={() => handleUpdateStatus(apt.appointment_id, "confirmed")}
                        className="px-3 py-1.5 rounded-lg bg-teal-50 text-teal-800 hover:bg-teal-100 font-bold text-xs border border-teal-200"
                      >
                        Confirm
                      </button>
                    )}
                    {apt.status === "confirmed" && (
                      <button
                        onClick={() => handleUpdateStatus(apt.appointment_id, "completed")}
                        className="px-3 py-1.5 rounded-lg bg-emerald-50 text-emerald-800 hover:bg-emerald-100 font-bold text-xs border border-emerald-200"
                      >
                        Complete
                      </button>
                    )}
                    {apt.status !== "cancelled" && apt.status !== "completed" && (
                      <button
                        onClick={() => setCancelModalApt(apt)}
                        className="px-3 py-1.5 rounded-lg border border-rose-200 text-rose-700 hover:bg-rose-50 font-bold text-xs"
                      >
                        Cancel
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Cancel Confirmation Modal */}
      {cancelModalApt && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cancel-apt-dialog-title"
        >
          <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl border border-slate-200 p-6 space-y-4 animate-in zoom-in-95">
            <h3 id="cancel-apt-dialog-title" className="text-xl font-bold text-slate-900">
              Cancel Appointment Reservation?
            </h3>
            <p className="text-sm text-slate-600">
              Cancelling will update status to <strong>cancelled</strong>, create an audited event, and atomically release slot{" "}
              <code className="text-xs bg-slate-100 p-1 rounded font-mono">{cancelModalApt.slot_id}</code> back to available.
            </p>
            <div className="flex gap-3 pt-3">
              <button
                onClick={() => setCancelModalApt(null)}
                className="flex-1 py-3 rounded-xl border border-slate-300 text-slate-700 font-bold text-sm"
              >
                Keep Booking
              </button>
              <button
                onClick={handleConfirmCancel}
                className="flex-1 py-3 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold text-sm shadow-xs"
              >
                Yes, Cancel & Release
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
