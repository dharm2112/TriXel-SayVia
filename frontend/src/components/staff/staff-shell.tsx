"use client";

import Link from "next/link";
import { useState } from "react";
import {
  ArrowLeft,
  BookOpen,
  Calendar,
  LayoutDashboard,
  ListOrdered,
  LogOut,
  Menu,
  RotateCw,
  Settings,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { StaffAppointmentsView } from "./staff-appointments-view";
import { StaffKnowledgeView } from "./staff-knowledge-view";
import { StaffMembershipsView } from "./staff-memberships-view";
import { StaffOverviewView } from "./staff-overview-view";
import { StaffPatientsView } from "./staff-patients-view";
import { StaffQueueView } from "./staff-queue-view";
import { StaffSettingsView } from "./staff-settings-view";
import { SayViaEmblem } from "@/components/ui/sayvia-logo";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";

export type StaffTab =
  | "overview"
  | "patients"
  | "appointments"
  | "queue"
  | "knowledge"
  | "staff"
  | "settings";

export function StaffShell() {
  const {
    identity,
    dashboard,
    hospitalId,
    hospitalName,
    loading,
    error,
    setHospitalId,
    hasPermission,
    loginWithPassword,
    logoutUser,
    refresh,
  } = useStaffWorkspace();

  const [activeTab, setActiveTab] = useState<StaffTab>("overview");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  const navItems: {
    key: StaffTab;
    label: string;
    icon: React.ReactNode;
    requiredPermission?: string;
  }[] = [
    { key: "overview", label: "Overview", icon: <LayoutDashboard className="w-4 h-4" /> },
    {
      key: "patients",
      label: "Patients",
      icon: <Users className="w-4 h-4" />,
      requiredPermission: "patients:read",
    },
    {
      key: "appointments",
      label: "Appointments",
      icon: <Calendar className="w-4 h-4" />,
      requiredPermission: "appointments:read",
    },
    { key: "queue", label: "Queue & Check-in", icon: <ListOrdered className="w-4 h-4" /> },
    {
      key: "knowledge",
      label: "Knowledge Base",
      icon: <BookOpen className="w-4 h-4" />,
      requiredPermission: "hospital:settings:manage",
    },
    {
      key: "staff",
      label: "Staff & Roles",
      icon: <ShieldCheck className="w-4 h-4" />,
      requiredPermission: "staff:read",
    },
    { key: "settings", label: "Settings", icon: <Settings className="w-4 h-4" /> },
  ];

  const visibleNavItems = navItems.filter(
    (item) => !item.requiredPermission || hasPermission(item.requiredPermission),
  );

  // If loading session
  if (loading && !identity) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-900 text-slate-100">
        <div className="text-center space-y-4">
          <div className="w-12 h-12 rounded-2xl bg-teal-600 flex items-center justify-center font-black text-xl text-white mx-auto shadow-lg shadow-teal-500/20 animate-pulse">
            VC
          </div>
          <p className="text-sm font-semibold text-slate-400">Verifying staff credentials…</p>
        </div>
      </div>
    );
  }

  // If not logged in
  if (!identity) {
    return (
      <div className="sv-signin min-h-screen flex flex-col items-center justify-center bg-slate-950 px-4 text-slate-100">
        <div className="w-full max-w-md p-8 rounded-3xl bg-slate-900 border border-slate-800 shadow-2xl space-y-6">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white flex items-center justify-center p-1 shadow-xs">
              <SayViaEmblem className="w-8 h-8" />
            </div>
            <div>
              <h1 className="text-xl font-black text-white">SayVia Staff Workspace</h1>
              <p className="text-xs text-teal-400 font-mono uppercase tracking-wider">Authentication Required</p>
            </div>
          </div>

          <p className="text-sm text-slate-400 leading-relaxed">
            Access to hospital patient records, clinical schedules, and memberships is restricted to verified clinical and administrative staff.
          </p>

          {error && (
            <div
              role="alert"
              className="p-3.5 rounded-xl bg-rose-950/50 border border-rose-800/60 text-xs text-rose-300"
            >
              {error}
            </div>
          )}

          <form
            className="space-y-4 pt-1"
            onSubmit={(e) => {
              e.preventDefault();
              void loginWithPassword(loginEmail, loginPassword);
            }}
          >
            <div className="space-y-1.5">
              <label htmlFor="staff-login-email" className="block text-xs font-semibold text-slate-300">
                Staff Email
              </label>
              <input
                id="staff-login-email"
                type="email"
                autoComplete="email"
                required
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                placeholder="staff@hospital.org"
                className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="staff-login-password" className="block text-xs font-semibold text-slate-300">
                Password
              </label>
              <input
                id="staff-login-password"
                type="password"
                autoComplete="current-password"
                required
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder="Enter your password"
                className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="vc-pressable w-full py-3.5 px-4 rounded-[12px] bg-[#0b4f4a] hover:bg-[#093e3a] disabled:opacity-60 text-white font-bold text-sm flex items-center justify-center gap-2"
            >
              <ShieldCheck className="w-4 h-4" />
              <span>{loading ? "Signing in…" : "Sign in"}</span>
            </button>
          </form>

          <div className="border-t border-slate-800/80 pt-4 flex items-center justify-between text-xs text-slate-500">
            <Link href="/kiosk" className="hover:text-slate-300 flex items-center gap-1.5 transition-colors">
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Open Patient Kiosk</span>
            </Link>
            <Link href="/" className="hover:text-slate-300 transition-colors">
              SayVia Home
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const userInitials = identity.display_name
    ? identity.display_name
        .split(" ")
        .map((n) => n[0])
        .slice(0, 2)
        .join("")
        .toUpperCase()
    : "ST";

  const userRole = (dashboard?.role || identity.memberships[0]?.role || "staff").replace(/_/g, " ").toUpperCase();

  return (
    <div className="sv-hub min-h-screen flex bg-slate-100 text-slate-800 font-sans">
      {/* Mobile Sidebar Overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-900/60 lg:hidden backdrop-blur-xs"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:static top-0 bottom-0 left-0 z-50 w-64 bg-slate-950 text-slate-300 flex flex-col justify-between shrink-0 border-r border-slate-800/80 transition-transform duration-200 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0"
        }`}
      >
        <div>
          {/* Brand Header */}
          <div className="p-6 border-b border-slate-800/80 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white p-1 shadow-xs">
                <SayViaEmblem className="w-8 h-8" />
              </div>
              <div>
                <span className="font-black text-white text-lg tracking-tight block">SayVia</span>
                <span className="text-[10px] font-bold uppercase tracking-widest text-teal-400 font-mono">
                  Staff Workspace
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              className="lg:hidden text-slate-400 hover:text-white"
              aria-label="Close sidebar"
            >
              <X className="w-5 h-5" aria-hidden="true" />
            </button>
          </div>

          {/* Navigation Items */}
          <nav className="p-3 space-y-1" aria-label="Staff workspace sections">
            {visibleNavItems.map((item) => {
              const active = activeTab === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    setActiveTab(item.key);
                    setSidebarOpen(false);
                  }}
                  className={`vc-pressable w-full flex items-center gap-3 px-4 py-3 rounded-[12px] text-sm font-bold text-left ${
                    active
                      ? "bg-[#0b4f4a] text-white font-extrabold"
                      : "text-slate-400 hover:text-white hover:bg-slate-900"
                  }`}
                >
                  <span className={active ? "text-white" : "text-slate-400"}>{item.icon}</span>
                  <span>{item.label}</span>
                </button>
              );
            })}
            {hasPermission("admin:overview:read") && (
              <Link
                href="/staff/admin"
                className="vc-pressable w-full flex items-center gap-3 px-4 py-3 rounded-[12px] text-sm font-bold text-teal-300 hover:text-white hover:bg-slate-900"
              >
                <ShieldCheck className="w-4 h-4" />
                <span>Admin Console</span>
              </Link>
            )}
          </nav>
        </div>

        {/* Bottom User Profile */}
        <div className="p-4 border-t border-slate-800/80 space-y-3">
          <div className="flex items-center gap-3 p-2.5 rounded-xl bg-slate-900 border border-slate-800">
            <div className="w-9 h-9 rounded-full bg-teal-700 text-white font-black text-xs flex items-center justify-center shrink-0">
              {userInitials}
            </div>
            <div className="min-w-0 flex-1">
              <span className="text-xs font-bold text-white block truncate">{identity.display_name}</span>
              <span className="text-[10px] font-semibold text-teal-400 uppercase tracking-wider block font-mono">
                {userRole}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void logoutUser()}
              title="Sign Out"
              aria-label="Sign Out"
              className="vc-pressable p-2 rounded-[10px] text-slate-400 hover:text-rose-400 hover:bg-slate-800 min-h-[40px] min-w-[40px] inline-flex items-center justify-center"
            >
              <LogOut className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>

          <div className="space-y-1">
            {hasPermission("clinical:read") && (
              <Link
                href="/staff/doctor"
                className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-teal-300 hover:text-white hover:bg-slate-900 transition-colors"
              >
                <span>Open Doctor Workspace →</span>
              </Link>
            )}
            {hasPermission("pharmacy:worklist:read") && (
              <Link
                href="/staff/pharmacy"
                className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-sky-300 hover:text-white hover:bg-slate-900 transition-colors"
              >
                <span>Open Pharmacy Portal →</span>
              </Link>
            )}
            {hasPermission("laboratory:worklist:read") && (
              <Link href="/staff/laboratory" className="flex items-center justify-center min-h-11 rounded-xl text-xs font-bold text-cyan-200 hover:text-white hover:bg-slate-900">
                Open Laboratory →
              </Link>
            )}
            {hasPermission("billing:read") && (
              <Link href="/staff/billing" className="flex items-center justify-center min-h-11 rounded-xl text-xs font-bold text-cyan-200 hover:text-white hover:bg-slate-900">
                Open Billing →
              </Link>
            )}
            {hasPermission("inventory:read") && (
              <Link
                href="/staff/inventory"
                className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-cyan-300 hover:text-white hover:bg-slate-900 transition-colors"
              >
                <span>Open Pharmacy Inventory →</span>
              </Link>
            )}
            {hasPermission("patients:read") && (
              <Link
                href="/staff/patients"
                className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-teal-300 hover:text-white hover:bg-slate-900 transition-colors"
              >
                <span>Open Patient Workflows →</span>
              </Link>
            )}
            {hasPermission("appointments:read") && (
              <Link
                href="/staff/appointments"
                className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-teal-300 hover:text-white hover:bg-slate-900 transition-colors"
              >
                <span>Open Slot Booking →</span>
              </Link>
            )}
            <Link
              href="/kiosk"
              className="flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold text-slate-400 hover:text-white hover:bg-slate-900 transition-colors border border-transparent hover:border-slate-800"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Open Patient Kiosk</span>
            </Link>
            <Link
              href="/"
              className="flex items-center justify-center gap-2 py-1.5 px-3 rounded-xl text-xs font-semibold text-slate-500 hover:text-white hover:bg-slate-900 transition-colors"
            >
              <span>SayVia Home</span>
            </Link>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Navbar */}
        <header className="h-16 bg-white border-b border-slate-200 px-4 sm:px-6 flex items-center justify-between gap-4 sticky top-0 z-20 shadow-2xs">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setSidebarOpen(true)}
              className="lg:hidden p-2 rounded-lg text-slate-600 hover:bg-slate-100"
              aria-label="Open Sidebar"
            >
              <Menu className="w-5 h-5" />
            </button>
            <label
              htmlFor="staff-active-facility"
              className="text-xs font-bold uppercase tracking-wider text-slate-400 hidden sm:inline"
            >
              Active Facility:
            </label>
            {identity.memberships.length > 1 ? (
              <select
                id="staff-active-facility"
                aria-label="Active Facility"
                value={hospitalId}
                onChange={(e) => setHospitalId(e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-800 bg-slate-50 focus:ring-2 focus:ring-teal-600 max-w-[240px] sm:max-w-none truncate"
              >
                {identity.memberships.map((m) => (
                  <option key={m.membership_id} value={m.hospital_id}>
                    {m.hospital_name} ({m.role.replace(/_/g, " ")})
                  </option>
                ))}
              </select>
            ) : (
              <span className="text-xs font-bold text-slate-800 px-2 py-1 rounded bg-slate-100">
                {hospitalName || "SayVia Main Hospital"}
              </span>
            )}
            <button
              type="button"
              onClick={() => void refresh()}
              title="Refresh facility data"
              aria-label="Refresh facility data"
              className="p-1 rounded text-slate-400 hover:text-slate-700 transition-colors"
            >
              <RotateCw className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Right Header Status */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200 text-xs font-bold font-mono">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              <span>Operational · DB Synced</span>
            </div>
          </div>
        </header>

        {/* Tab Content View */}
        <main id="staff-main-content" className="p-4 sm:p-6 lg:p-8 flex-1 overflow-y-auto">
          {activeTab === "overview" && (
            <StaffOverviewView onNavigateTab={(tab) => setActiveTab(tab as StaffTab)} />
          )}
          {activeTab === "patients" && <StaffPatientsView />}
          {activeTab === "appointments" && <StaffAppointmentsView />}
          {activeTab === "queue" && <StaffQueueView />}
          {activeTab === "knowledge" && <StaffKnowledgeView />}
          {activeTab === "staff" && <StaffMembershipsView />}
          {activeTab === "settings" && <StaffSettingsView />}
        </main>
      </div>
    </div>
  );
}
