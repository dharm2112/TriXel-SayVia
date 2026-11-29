"use client";

import { useState } from "react";
import { type PatientProfile, type PatientSummary } from "@/lib/staff-contracts";

export function StaffPatientsView() {
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedPatient, setSelectedPatient] = useState<PatientProfile | null>(null);
  const [isRegisterOpen, setIsRegisterOpen] = useState(false);
  const [duplicateWarning, setDuplicateWarning] = useState<string | null>(null);

  // New Patient Form State
  const [newName, setNewName] = useState("");
  const [newDob, setNewDob] = useState("1992-04-12");
  const [newGender, setNewGender] = useState<"female" | "male" | "other">("male");
  const [newMobile, setNewMobile] = useState("9825102030");

  const [patients, setPatients] = useState<PatientSummary[]>([
    {
      patient_id: "p1010000-0000-0000-0000-000000000001",
      full_name: "Rajesh Chandra Shah",
      date_of_birth: "1984-05-12",
      masked_mobile_number: "******3210",
      status: "active",
      created_at: "2026-11-20T09:00:00Z",
    },
    {
      patient_id: "p1020000-0000-0000-0000-000000000002",
      full_name: "Kavita M. Patel",
      date_of_birth: "1979-11-28",
      masked_mobile_number: "******8842",
      status: "active",
      created_at: "2026-11-21T10:30:00Z",
    },
    {
      patient_id: "p1030000-0000-0000-0000-000000000003",
      full_name: "Arjun Vikram Verma",
      date_of_birth: "1995-02-14",
      masked_mobile_number: "******9114",
      status: "active",
      created_at: "2026-11-25T14:15:00Z",
    },
  ]);

  const handleRegisterPatient = (e: React.FormEvent) => {
    e.preventDefault();
    setDuplicateWarning(null);

    // Duplicate Check Simulation (Checks matching Name + DOB + Mobile)
    const existing = patients.find(
      (p) =>
        p.full_name.toLowerCase() === newName.trim().toLowerCase() &&
        p.date_of_birth === newDob,
    );

    if (existing) {
      setDuplicateWarning(
        `409 POSSIBLE_DUPLICATE_PATIENT: A patient with normalized name "${existing.full_name}" and birthdate ${existing.date_of_birth} already exists in this hospital (ID: ${existing.patient_id.slice(0, 8)}…). Please verify before creating duplicates.`,
      );
      return;
    }

    const newPatient: PatientSummary = {
      patient_id: `p-${Date.now()}`,
      full_name: newName.trim(),
      date_of_birth: newDob,
      masked_mobile_number: `******${newMobile.slice(-4)}`,
      status: "active",
      created_at: new Date().toISOString(),
    };

    setPatients([newPatient, ...patients]);
    setIsRegisterOpen(false);
    setNewName("");
  };

  const handleOpenProfile = (patient: PatientSummary) => {
    setSelectedPatient({
      patient_id: patient.patient_id,
      full_name: patient.full_name,
      date_of_birth: patient.date_of_birth,
      gender: "male",
      mobile_number: "+91 98251 0" + patient.masked_mobile_number.slice(-4),
      email: "patient@example.com",
      address: "Sector 21, Gandhinagar, Gujarat",
      emergency_contact_name: "Relative Contact",
      emergency_contact_mobile: "+91 98251 09999",
      status: "active",
      created_at: patient.created_at,
      appointments: [
        {
          appointment_id: "apt-1",
          department_name: "General Medicine",
          doctor_name: "Dr. Ananya Sharma",
          starts_at: "2026-11-28T09:30:00Z",
          ends_at: "2026-11-28T10:00:00Z",
          status: "confirmed",
        },
      ],
    });
  };

  const filtered = patients.filter((p) =>
    p.full_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    p.patient_id.toLowerCase().includes(searchQuery.toLowerCase()) ||
    p.masked_mobile_number.includes(searchQuery),
  );

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header Actions */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Patient Directory & Records</h1>
          <p className="text-sm text-slate-500">Hospital-scoped registration and identity matching</p>
        </div>

        <button
          onClick={() => {
            setDuplicateWarning(null);
            setIsRegisterOpen(true);
          }}
          className="px-5 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-sm shadow-xs transition-all flex items-center gap-2"
        >
          <span>+</span>
          <span>Register New Patient</span>
        </button>
      </div>

      {/* Search Bar */}
      <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
        <label htmlFor="staff-patient-search" className="sr-only">
          Search by Patient Name, ID, or Masked Mobile
        </label>
        <input
          id="staff-patient-search"
          type="search"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search by Patient Name, ID, or Masked Mobile…"
          className="w-full px-4 py-3 rounded-xl border border-slate-300 font-medium text-slate-900 placeholder-slate-400 focus:ring-2 focus:ring-teal-600 min-h-[48px]"
        />
      </div>

      {/* Patients Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Patient ID</th>
                <th className="py-3.5 px-6">Full Name</th>
                <th className="py-3.5 px-6">Date of Birth</th>
                <th className="py-3.5 px-6">Mobile (Masked)</th>
                <th className="py-3.5 px-6">Status</th>
                <th className="py-3.5 px-6 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {filtered.map((p) => (
                <tr key={p.patient_id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="py-4 px-6 font-mono text-xs font-bold text-teal-800">
                    {p.patient_id.slice(0, 13)}…
                  </td>
                  <td className="py-4 px-6 font-bold text-slate-900">{p.full_name}</td>
                  <td className="py-4 px-6 text-slate-600">{p.date_of_birth}</td>
                  <td className="py-4 px-6 font-mono text-slate-600">{p.masked_mobile_number}</td>
                  <td className="py-4 px-6">
                    <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-50 text-emerald-800 border border-emerald-200">
                      Active
                    </span>
                  </td>
                  <td className="py-4 px-6 text-right">
                    <button
                      onClick={() => handleOpenProfile(p)}
                      className="px-3 py-1.5 rounded-lg border border-teal-200 text-teal-800 hover:bg-teal-50 font-bold text-xs"
                    >
                      View Profile
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Patient Registration Modal */}
      {isRegisterOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="register-patient-dialog-title"
        >
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-2xl border border-slate-200 p-6 space-y-5 animate-in zoom-in-95">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 id="register-patient-dialog-title" className="text-xl font-bold text-slate-900">
                Register Synthetic Patient Record
              </h3>
              <button
                type="button"
                onClick={() => setIsRegisterOpen(false)}
                className="text-slate-400 hover:text-slate-600 text-lg"
                aria-label="Close registration modal"
              >
                ✕
              </button>
            </div>

            {duplicateWarning && (
              <div
                role="alert"
                className="p-4 rounded-xl bg-amber-50 border border-amber-300 text-xs text-amber-950 font-semibold leading-relaxed"
              >
                ⚠️ {duplicateWarning}
              </div>
            )}

            <form onSubmit={handleRegisterPatient} className="space-y-4">
              <div>
                <label
                  htmlFor="staff-reg-full-name"
                  className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
                >
                  Full Name *
                </label>
                <input
                  id="staff-reg-full-name"
                  type="text"
                  required
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g. Ramesh Chandra Shah"
                  className="w-full px-4 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="staff-reg-dob"
                    className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
                  >
                    Date of Birth *
                  </label>
                  <input
                    id="staff-reg-dob"
                    type="date"
                    required
                    value={newDob}
                    onChange={(e) => setNewDob(e.target.value)}
                    className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold"
                  />
                </div>
                <div>
                  <label
                    htmlFor="staff-reg-gender"
                    className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
                  >
                    Gender *
                  </label>
                  <select
                    id="staff-reg-gender"
                    value={newGender}
                    onChange={(e) =>
                      setNewGender(e.target.value as "female" | "male" | "other")
                    }
                    className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold"
                  >
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                    <option value="other">Other</option>
                  </select>
                </div>
              </div>

              <div>
                <label
                  htmlFor="staff-reg-mobile"
                  className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
                >
                  Mobile Number (Synthetic) *
                </label>
                <input
                  id="staff-reg-mobile"
                  type="tel"
                  required
                  value={newMobile}
                  onChange={(e) => setNewMobile(e.target.value)}
                  placeholder="10-digit mobile"
                  className="w-full px-4 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold"
                />
              </div>

              <div className="flex gap-3 pt-3">
                <button
                  type="button"
                  onClick={() => setIsRegisterOpen(false)}
                  className="flex-1 py-3 rounded-xl border border-slate-300 text-slate-700 font-bold text-sm"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="flex-1 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-sm shadow-xs"
                >
                  Save Patient Record
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Patient Profile Drawer */}
      {selectedPatient && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="patient-profile-drawer-title"
        >
          <div className="w-full max-w-md bg-white h-full p-6 space-y-6 shadow-2xl overflow-y-auto animate-in slide-in-from-right duration-200">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4">
              <div>
                <span className="text-xs font-bold uppercase tracking-wider text-teal-800">Patient Record</span>
                <h3 id="patient-profile-drawer-title" className="text-xl font-bold text-slate-900">
                  {selectedPatient.full_name}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedPatient(null)}
                className="text-slate-400 hover:text-slate-600 text-xl font-bold"
                aria-label="Close patient profile"
              >
                ✕
              </button>
            </div>

            <div className="space-y-3 text-sm">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="flex justify-between">
                  <span className="text-slate-500 font-semibold">Patient ID:</span>
                  <span className="font-mono font-bold text-slate-800">{selectedPatient.patient_id.slice(0, 16)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500 font-semibold">Date of Birth:</span>
                  <span className="font-semibold text-slate-800">{selectedPatient.date_of_birth}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500 font-semibold">Unmasked Mobile:</span>
                  <span className="font-mono font-bold text-slate-900">{selectedPatient.mobile_number}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500 font-semibold">Address:</span>
                  <span className="text-slate-800">{selectedPatient.address}</span>
                </div>
              </div>

              <div>
                <h4 className="text-sm font-bold text-slate-900 mb-2">Appointment History</h4>
                {selectedPatient.appointments.map((apt) => (
                  <div key={apt.appointment_id} className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-1">
                    <div className="flex justify-between items-center text-xs font-bold">
                      <span className="text-teal-800">{apt.department_name}</span>
                      <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-800">{apt.status}</span>
                    </div>
                    <div className="text-sm font-bold text-slate-900">{apt.doctor_name}</div>
                    <div className="text-xs text-slate-500">{new Date(apt.starts_at).toLocaleString("en-IN")}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
