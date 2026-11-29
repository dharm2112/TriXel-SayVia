"use client";

import { useCallback, useEffect, useState } from "react";
import {
  type Appointment,
  type AppointmentOptions,
  type AppointmentStatus,
} from "@/lib/staff-contracts";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";
import { appointmentApi } from "@/lib/api";
import { connectQueueWebSocket } from "@/lib/queue-api";

export function StaffAppointmentsView() {
  const { hospitalId, request } = useStaffWorkspace();

  const [selectedDept, setSelectedDept] = useState("all");
  const [selectedDoctor, setSelectedDoctor] = useState("all");
  const [selectedDate, setSelectedDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [showManageCatalog, setShowManageCatalog] = useState(false);
  const [newDocName, setNewDocName] = useState("");
  const [newDocSpecialty, setNewDocSpecialty] = useState("");
  const [newDocSummary, setNewDocSummary] = useState("");
  const [newDocDeptId, setNewDocDeptId] = useState("");
  const [slotDocId, setSlotDocId] = useState("");
  const [slotStart, setSlotStart] = useState("");
  const [slotEnd, setSlotEnd] = useState("");
  const [editRoomDocId, setEditRoomDocId] = useState("");
  const [editRoomNumber, setEditRoomNumber] = useState("");
  const [editFloorNumber, setEditFloorNumber] = useState("");
  const [editBuildingName, setEditBuildingName] = useState("");
  const [editWing, setEditWing] = useState("");
  const [editLocationDesc, setEditLocationDesc] = useState("");
  const [cancelModalApt, setCancelModalApt] = useState<Appointment | null>(null);
  const [options, setOptions] = useState<AppointmentOptions>({
    departments: [],
    doctors: [],
  });
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const [appointments, setAppointments] = useState<Appointment[]>([]);

  const loadAppointments = useCallback(() => {
    if (!hospitalId) return;
    request<Appointment[]>(
      `/api/v1/staff/appointments?date=${encodeURIComponent(selectedDate)}`,
    )
      .then((results) => {
        if (Array.isArray(results)) {
          setAppointments(results);
        }
      })
      .catch(() => {
        // leave current state
      })
      .finally(() => {
        setLoading(false);
      });
  }, [hospitalId, selectedDate, request]);

  // Load scheduling options
  useEffect(() => {
    if (!hospitalId) return;
    let active = true;

    request<AppointmentOptions>("/api/v1/staff/appointment-options")
      .then((opts) => {
        if (active) setOptions(opts);
      })
      .catch(() => {
        // fallback
      });

    return () => {
      active = false;
    };
  }, [hospitalId, request]);

  useEffect(() => {
    if (!hospitalId) return;
    let active = true;
    request<Appointment[]>(
      `/api/v1/staff/appointments?date=${encodeURIComponent(selectedDate)}`,
    )
      .then((results) => {
        if (active && Array.isArray(results)) {
          setAppointments(results);
        }
      })
      .catch(() => {
        // keep current state
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    const disconnect = connectQueueWebSocket(() => {
      if (active) loadAppointments();
    });

    return () => {
      active = false;
      disconnect();
    };
  }, [hospitalId, selectedDate, request, loadAppointments]);

  const handleUpdateStatus = async (
    aptId: string,
    nextStatus: Exclude<AppointmentStatus, "scheduled" | "cancelled">,
  ) => {
    setStatusMessage(null);
    try {
      if (hospitalId) {
        const updated = await appointmentApi.updateAppointmentStatus(aptId, nextStatus, hospitalId);
        setAppointments((prev) =>
          prev.map((apt) => (apt.appointment_id === aptId ? updated : apt)),
        );
        setStatusMessage(`Appointment marked as ${nextStatus}.`);
        return;
      }
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : "Status update failed";
      setStatusMessage(errorMsg);
    }

    setAppointments((prev) =>
      prev.map((apt) => (apt.appointment_id === aptId ? { ...apt, status: nextStatus } : apt)),
    );
  };

  const handleConfirmCancel = async () => {
    if (!cancelModalApt) return;
    const aptId = cancelModalApt.appointment_id;
    setStatusMessage(null);

    try {
      if (hospitalId) {
        const cancelled = await appointmentApi.cancelAppointment(aptId, hospitalId);
        setAppointments((prev) =>
          prev.map((apt) => (apt.appointment_id === aptId ? cancelled : apt)),
        );
        setStatusMessage("Appointment cancelled and slot released back to schedule.");
        setCancelModalApt(null);
        return;
      }
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : "Cancel request failed";
      setStatusMessage(errorMsg);
    }

    setAppointments((prev) =>
      prev.map((apt) => (apt.appointment_id === aptId ? { ...apt, status: "cancelled" } : apt)),
    );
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
        <button
          type="button"
          onClick={() => setShowManageCatalog((v) => !v)}
          className="px-4 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold shadow-xs"
        >
          {showManageCatalog ? "Hide Doctor & Slot Manager" : "Manage Doctors & Slots"}
        </button>
      </div>

      {showManageCatalog && (
        <div className="grid md:grid-cols-2 gap-4 p-4 rounded-2xl bg-slate-50 border border-slate-200">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!hospitalId) return;
              const deptId = newDocDeptId || options.departments[0]?.department_id;
              if (!deptId) return;
              try {
                await request("/api/v1/staff/doctors", {
                  method: "POST",
                  body: JSON.stringify({
                    department_id: deptId,
                    display_name: newDocName,
                    specialty: newDocSpecialty,
                    profile_summary: newDocSummary || `${newDocSpecialty} specialist.`,
                  }),
                });
                setStatusMessage(`Added doctor ${newDocName}.`);
                setNewDocName("");
                setNewDocSpecialty("");
                setNewDocSummary("");
                const opts = await request<AppointmentOptions>("/api/v1/staff/appointment-options");
                setOptions(opts);
              } catch (err) {
                setStatusMessage(err instanceof Error ? err.message : "Could not add doctor.");
              }
            }}
            className="space-y-2.5 bg-white p-4 rounded-xl border border-slate-200"
          >
            <h2 className="text-sm font-black text-slate-900">Add Doctor</h2>
            <select
              value={newDocDeptId || options.departments[0]?.department_id || ""}
              onChange={(e) => setNewDocDeptId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
            >
              {options.departments.map((d) => (
                <option key={d.department_id} value={d.department_id}>
                  {d.name}
                </option>
              ))}
            </select>
            <input
              type="text"
              required
              placeholder="Doctor name (e.g. Dr. Kavita Shah)"
              value={newDocName}
              onChange={(e) => setNewDocName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
            />
            <input
              type="text"
              required
              placeholder="Specialization (e.g. Cardiology)"
              value={newDocSpecialty}
              onChange={(e) => setNewDocSpecialty(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
            />
            <button
              type="submit"
              className="px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold"
            >
              Save Doctor
            </button>
          </form>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!hospitalId) return;
              const docId = slotDocId || options.doctors[0]?.doctor_id;
              if (!docId || !slotStart || !slotEnd) return;
              try {
                await request("/api/v1/staff/appointment-slots", {
                  method: "POST",
                  body: JSON.stringify({
                    doctor_id: docId,
                    starts_at: new Date(slotStart).toISOString(),
                    ends_at: new Date(slotEnd).toISOString(),
                  }),
                });
                setStatusMessage("Added available appointment slot.");
                setSlotStart("");
                setSlotEnd("");
              } catch (err) {
                setStatusMessage(err instanceof Error ? err.message : "Could not add slot.");
              }
            }}
            className="space-y-2.5 bg-white p-4 rounded-xl border border-slate-200"
          >
            <h2 className="text-sm font-black text-slate-900">Add Available Slot</h2>
            <select
              value={slotDocId || options.doctors[0]?.doctor_id || ""}
              onChange={(e) => setSlotDocId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
            >
              {options.doctors.map((doc) => (
                <option key={doc.doctor_id} value={doc.doctor_id}>
                  {doc.display_name} ({doc.specialty})
                </option>
              ))}
            </select>
            <div className="grid grid-cols-2 gap-2">
              <input
                type="datetime-local"
                required
                aria-label="Slot start"
                value={slotStart}
                onChange={(e) => setSlotStart(e.target.value)}
                className="px-2 py-2 rounded-lg border border-slate-300 text-xs"
              />
              <input
                type="datetime-local"
                required
                aria-label="Slot end"
                value={slotEnd}
                onChange={(e) => setSlotEnd(e.target.value)}
                className="px-2 py-2 rounded-lg border border-slate-300 text-xs"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold"
            >
              Add Slot
            </button>
          </form>

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const docId = editRoomDocId || options.doctors[0]?.doctor_id;
              if (!docId || !hospitalId) return;
              try {
                await request(`/api/v1/staff/doctors/${docId}`, {
                  method: "PATCH",
                  body: JSON.stringify({
                    room_number: editRoomNumber || null,
                    floor_number: editFloorNumber || null,
                    building_name: editBuildingName || null,
                    wing: editWing || null,
                    location_description: editLocationDesc || null,
                  }),
                });
                setStatusMessage("Updated doctor room location in PostgreSQL.");
              } catch (err) {
                setStatusMessage(err instanceof Error ? err.message : "Could not update room location.");
              }
            }}
            className="md:col-span-2 space-y-2.5 bg-white p-4 rounded-xl border border-slate-200"
          >
            <h2 className="text-sm font-black text-slate-900">Edit Doctor Room &amp; Location</h2>
            <div className="grid sm:grid-cols-3 gap-2">
              <select
                aria-label="Select doctor for room update"
                value={editRoomDocId || options.doctors[0]?.doctor_id || ""}
                onChange={(e) => setEditRoomDocId(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              >
                {options.doctors.map((doc) => (
                  <option key={doc.doctor_id} value={doc.doctor_id}>
                    {doc.display_name} ({doc.specialty})
                  </option>
                ))}
              </select>
              <input
                type="text"
                placeholder="Room number (e.g. Room 305)"
                value={editRoomNumber}
                onChange={(e) => setEditRoomNumber(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              />
              <input
                type="text"
                placeholder="Floor (e.g. 3rd Floor)"
                value={editFloorNumber}
                onChange={(e) => setEditFloorNumber(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              />
              <input
                type="text"
                placeholder="Building (e.g. Main Block)"
                value={editBuildingName}
                onChange={(e) => setEditBuildingName(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              />
              <input
                type="text"
                placeholder="Wing (e.g. East Wing)"
                value={editWing}
                onChange={(e) => setEditWing(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              />
              <input
                type="text"
                placeholder="Directions / description"
                value={editLocationDesc}
                onChange={(e) => setEditLocationDesc(e.target.value)}
                className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold"
            >
              Save Room Location
            </button>
          </form>
        </div>
      )}

      {statusMessage && (
        <div className="p-3.5 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-900 font-semibold flex items-center justify-between">
          <span>{statusMessage}</span>
          <button onClick={() => setStatusMessage(null)} className="text-teal-700 hover:text-teal-900 font-bold">
            ✕
          </button>
        </div>
      )}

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
            {options.departments.length > 0 ? (
              options.departments.map((d) => (
                <option key={d.department_id} value={d.name}>
                  {d.name}
                </option>
              ))
            ) : (
              <>
                <option value="General Medicine">General Medicine</option>
                <option value="Cardiology">Cardiology</option>
                <option value="Orthopedics">Orthopedics</option>
              </>
            )}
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
            {options.doctors.length > 0 ? (
              options.doctors.map((doc) => (
                <option key={doc.doctor_id} value={doc.display_name}>
                  {doc.display_name} ({doc.specialty})
                </option>
              ))
            ) : (
              <>
                <option value="Dr. Ananya Sharma">Dr. Ananya Sharma</option>
                <option value="Dr. Rajesh K. Patel">Dr. Rajesh K. Patel</option>
                <option value="Dr. Vikram Sengupta">Dr. Vikram Sengupta</option>
              </>
            )}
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
              {loading ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-400 font-medium">
                    Loading appointments from database…
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-400 font-medium">
                    No appointments scheduled for this date and filter.
                  </td>
                </tr>
              ) : (
                filtered.map((apt) => (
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
                          onClick={() => void handleUpdateStatus(apt.appointment_id, "confirmed")}
                          className="px-3 py-1.5 rounded-lg bg-teal-50 text-teal-800 hover:bg-teal-100 font-bold text-xs border border-teal-200"
                        >
                          Confirm
                        </button>
                      )}
                      {apt.status === "confirmed" && (
                        <button
                          onClick={() => void handleUpdateStatus(apt.appointment_id, "completed")}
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
                ))
              )}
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
                onClick={() => void handleConfirmCancel()}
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
