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
  const { hospitalId, request, hasPermission } = useStaffWorkspace();
  const canReadStaff = hasPermission("staff:read");
  const canManageStaff = hasPermission("staff:manage");

  const [staff, setStaff] = useState<StaffUser[]>([]);
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!hospitalId || !canReadStaff) return;
    let active = true;

    void Promise.resolve().then(async () => {
      if (!active) return;
      setLoading(true);
      setErrorMessage(null);
      try {
        const results = await request<staffApi.StaffMembershipData[]>(
          "/api/v1/staff/memberships",
        );
        if (active && Array.isArray(results)) {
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
      } catch (err: unknown) {
        if (active) {
          setStaff([]);
          setErrorMessage(
            err instanceof Error
              ? err.message
              : "Could not load hospital memberships.",
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    });

    return () => {
      active = false;
    };
  }, [hospitalId, canReadStaff, request]);

  const handleToggleActive = async (member: StaffUser) => {
    if (!hospitalId || !canManageStaff || !member.user_id) return;
    const nextStatus = !member.is_active;
    setStatusMessage(null);
    setErrorMessage(null);

    try {
      await staffApi.updateStaffUserStatus(member.user_id, nextStatus, hospitalId);
      setStaff((prev) =>
        prev.map((s) => (s.id === member.id ? { ...s, is_active: nextStatus } : s)),
      );
      setStatusMessage(
        `Updated status for ${member.display_name} to ${nextStatus ? "Active" : "Deactivated"}.`,
      );
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof Error ? err.message : "Status update failed.",
      );
    }
  };

  if (!canReadStaff) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-black text-slate-900 tracking-tight">
          Staff & Hospital Membership
        </h1>
        <p
          role="alert"
          className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-sm font-semibold text-amber-900"
        >
          Your staff role does not have permission to view hospital memberships.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight">Staff & Hospital Membership</h1>
          <p className="text-sm text-slate-500">
            Tenant-scoped staff memberships. Actions create safe, immutable audit events.
          </p>
        </div>
      </div>

      {statusMessage && (
        <div
          role="status"
          className="p-3.5 rounded-xl bg-teal-50 border border-teal-200 text-xs text-teal-900 font-semibold flex items-center justify-between"
        >
          <span>{statusMessage}</span>
          <button
            type="button"
            aria-label="Dismiss status message"
            onClick={() => setStatusMessage(null)}
            className="text-teal-700 hover:text-teal-900 font-bold"
          >
            ✕
          </button>
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-900 font-semibold"
        >
          {errorMessage}
        </div>
      )}

      {/* Staff Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Name</th>
                <th className="py-3.5 px-6">Staff Email</th>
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
              ) : staff.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-slate-400 font-medium">
                    No staff memberships found for this hospital.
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
                      {canManageStaff ? (
                        <button
                          type="button"
                          onClick={() => void handleToggleActive(s)}
                          className={`px-3 py-1.5 rounded-lg font-bold text-xs border ${
                            s.is_active
                              ? "border-rose-200 text-rose-700 hover:bg-rose-50"
                              : "border-emerald-200 text-emerald-700 hover:bg-emerald-50"
                          }`}
                        >
                          {s.is_active ? "Deactivate" : "Activate"}
                        </button>
                      ) : (
                        <span className="text-xs text-slate-400">View only</span>
                      )}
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
