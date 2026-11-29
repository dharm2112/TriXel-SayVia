"use client";

import Link from "next/link";
import { useState } from "react";
import {
  ArrowLeft,
  BookOpen,
  Calendar,
  LayoutDashboard,
  ListOrdered,
  Menu,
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
import { MOCK_HOSPITAL_INFO } from "@/lib/mock-data";

export type StaffTab =
  | "overview"
  | "patients"
  | "appointments"
  | "queue"
  | "knowledge"
  | "staff"
  | "settings";

export function StaffShell() {
  const [activeTab, setActiveTab] = useState<StaffTab>("overview");
  const [selectedHospital, setSelectedHospital] = useState(MOCK_HOSPITAL_INFO.hospital_id);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const navItems: { key: StaffTab; label: string; icon: React.ReactNode }[] = [
    { key: "overview", label: "Overview", icon: <LayoutDashboard className="w-4 h-4" /> },
    { key: "patients", label: "Patients", icon: <Users className="w-4 h-4" /> },
    { key: "appointments", label: "Appointments", icon: <Calendar className="w-4 h-4" /> },
    { key: "queue", label: "Queue & Check-in", icon: <ListOrdered className="w-4 h-4" /> },
    { key: "knowledge", label: "Knowledge Base", icon: <BookOpen className="w-4 h-4" /> },
    { key: "staff", label: "Staff & Roles", icon: <ShieldCheck className="w-4 h-4" /> },
    { key: "settings", label: "Settings", icon: <Settings className="w-4 h-4" /> },
  ];

  return (
    <div className="min-h-screen flex bg-slate-100 text-slate-800 font-sans">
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
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-700 text-white font-bold text-sm shadow-md shadow-teal-700/20">
                VC
              </div>
              <div>
                <span className="font-black text-white text-lg tracking-tight block">VoiceCare</span>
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
          <nav className="p-3 space-y-1">
            {navItems.map((item) => {
              const active = activeTab === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    setActiveTab(item.key);
                    setSidebarOpen(false);
                  }}
                  className={`w-full flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-bold transition-all text-left ${
                    active
                      ? "bg-teal-700 text-white shadow-xs font-black"
                      : "text-slate-400 hover:text-white hover:bg-slate-900"
                  }`}
                >
                  <span className={active ? "text-white" : "text-slate-400"}>{item.icon}</span>
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>
        </div>

        {/* Bottom User Profile */}
        <div className="p-4 border-t border-slate-800/80">
          <div className="flex items-center gap-3 p-2.5 rounded-xl bg-slate-900 border border-slate-800">
            <div className="w-9 h-9 rounded-full bg-teal-700 text-white font-black text-xs flex items-center justify-center shrink-0">
              PP
            </div>
            <div className="min-w-0 flex-1">
              <span className="text-xs font-bold text-white block truncate">Dr. Priya Patel</span>
              <span className="text-[10px] font-semibold text-teal-400 uppercase tracking-wider block font-mono">
                Hospital Admin
              </span>
            </div>
          </div>

          <Link
            href="/"
            className="mt-3 flex items-center justify-center gap-2 py-2.5 px-3 rounded-xl text-xs font-bold text-slate-400 hover:text-white hover:bg-slate-900 transition-colors border border-transparent hover:border-slate-800"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Open Patient Kiosk</span>
          </Link>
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
            <select
              id="staff-active-facility"
              aria-label="Active Facility"
              value={selectedHospital}
              onChange={(e) => setSelectedHospital(e.target.value)}
              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-800 bg-slate-50 focus:ring-2 focus:ring-teal-600 max-w-[220px] sm:max-w-none truncate"
            >
              <option value={MOCK_HOSPITAL_INFO.hospital_id}>{MOCK_HOSPITAL_INFO.name}</option>
              <option value="fictional-facility-2">VoiceCare Suburban Outpatient Clinic</option>
            </select>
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
        <main className="p-4 sm:p-6 lg:p-8 flex-1 overflow-y-auto">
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
