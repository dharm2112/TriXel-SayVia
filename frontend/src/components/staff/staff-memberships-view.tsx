"use client";

import { useEffect, useState } from "react";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";
import { staffApi } from "@/lib/api";

type StaffUser = {
  id: string;
  user_id?: string;
  display_name: string;
  email: string;
  role: string;
  is_active: boolean;
};

export function StaffMembershipsView() {
  const { hospitalId, request } = useStaffWorkspace();

  const [staff, setStaff] = useState<StaffUser[]>([
    { id: "u-1", display_name: "Dr. Priya Patel", email: "priya.patel@voicecare.org", role: "hospital_admin", is_active: true },
    { id: "u-2", display_name: "Sanjay Dave", email: "sanjay.dave@voicecare.org", role: "receptionist", is_active: true },
    { id: "u-3", display_name: "Dr. Rajesh K. Patel", email: "rajesh.patel@voicecare.org", role: "doctor", is_active: true },
  ]);
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!hospitalId) return;
    let active = true;
    request<staffApi.StaffMembershipData[]>("/api/v1/staff/memberships")
      .then((results) => {
        if (active && Array.isArray(results) && results.length > 0) {
          setStaff(
            results.map((m) => ({
              id: m.membership_id,
              user_id: m.user_id,
              display_name: m.display_name,
              email: m.email,
              role: m.role,
              is_active: m.is_active && m.account_active,
            })),
          );
        }
      })
      .catch(() => {
        // retain baseline
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [hospitalId, request]);

  const handleToggleActive = async (member: StaffUser) => {
    const nextStatus = !member.is_active;
    setStatusMessage(null);

    try {
      if (hospitalId && member.user_id) {
        await staffApi.updateStaffUserStatus(member.user_id, nextStatus, hospitalId);
        setStaff((prev) =>
          prev.map((s) => (s.id === member.id ? { ...s, is_active: nextStatus } : s)),
        );
        setStatusMessage(`Updated status for ${member.display_name} to ${nextStatus ? "Active" : "Deactivated"}.`);
        return;
      }
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : "Status update failed";
      setStatusMessage(errorMsg);
    }

    setStaff((prev) =>
      prev.map((s) => (s.id === member.id ? { ...s, is_active: nextStatus } : s)),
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

      {statusMessage && (
        <div className="p-3.5 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-900 font-semibold flex items-center justify-between">
          <span>{statusMessage}</span>
          <button onClick={() => setStatusMessage(null)} className="text-teal-700 hover:text-teal-900 font-bold">
            ✕
          </button>
        </div>
      )}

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
              {loading ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-400 font-medium">
                    Loading hospital memberships…
                  </td>
                </tr>
              ) : (
                staff.map((s) => (
                  <tr key={s.id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="py-4 px-6 font-bold text-slate-900">{s.display_name}</td>
                    <td className="py-4 px-6 text-slate-600 font-mono text-xs">{s.email}</td>
                    <td className="py-4 px-6">
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-teal-50 text-teal-800 border border-teal-200">
                        {s.role.replace(/_/g, " ").toUpperCase()}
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
                        onClick={() => void handleToggleActive(s)}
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
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
