"use client";

import { useState } from "react";

type StaffUser = {
  id: string;
  display_name: string;
  email: string;
  role: "hospital_admin" | "receptionist" | "doctor" | "laboratory_staff";
  is_active: boolean;
};

export function StaffMembershipsView() {
  const [staff, setStaff] = useState<StaffUser[]>([
    { id: "u-1", display_name: "Dr. Priya Patel", email: "priya.patel@voicecare.org", role: "hospital_admin", is_active: true },
    { id: "u-2", display_name: "Sanjay Dave", email: "sanjay.dave@voicecare.org", role: "receptionist", is_active: true },
    { id: "u-3", display_name: "Dr. Rajesh K. Patel", email: "rajesh.patel@voicecare.org", role: "doctor", is_active: true },
  ]);

  const handleToggleActive = (id: string) => {
    setStaff((prev) =>
      prev.map((s) => (s.id === id ? { ...s, is_active: !s.is_active } : s)),
    );
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Staff & Hospital Membership</h1>
          <p className="text-sm text-slate-500">
            Tenant-scoped OIDC memberships. Actions create safe, immutable audit events.
          </p>
        </div>
      </div>

      {/* Staff Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Name</th>
                <th className="py-3.5 px-6">OIDC Email</th>
                <th className="py-3.5 px-6">Assigned Hospital Role</th>
                <th className="py-3.5 px-6">Account Status</th>
                <th className="py-3.5 px-6 text-right">Access Control</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-sm">
              {staff.map((s) => (
                <tr key={s.id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="py-4 px-6 font-bold text-slate-900">{s.display_name}</td>
                  <td className="py-4 px-6 text-slate-600 font-mono text-xs">{s.email}</td>
                  <td className="py-4 px-6">
                    <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-teal-50 text-teal-800 border border-teal-200">
                      {s.role.replace("_", " ").toUpperCase()}
                    </span>
                  </td>
                  <td className="py-4 px-6">
                    <span
                      className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-bold ${
                        s.is_active
                          ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                          : "bg-rose-50 text-rose-800 border border-rose-200"
                      }`}
                    >
                      {s.is_active ? "Active" : "Deactivated"}
                    </span>
                  </td>
                  <td className="py-4 px-6 text-right">
                    <button
                      onClick={() => handleToggleActive(s.id)}
                      className={`px-3 py-1.5 rounded-lg font-bold text-xs border ${
                        s.is_active
                          ? "border-rose-200 text-rose-700 hover:bg-rose-50"
                          : "border-emerald-200 text-emerald-700 hover:bg-emerald-50"
                      }`}
                    >
                      {s.is_active ? "Deactivate" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
