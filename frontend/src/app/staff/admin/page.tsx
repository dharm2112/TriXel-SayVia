"use client";

import Link from "next/link";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bell,
  Building2,
  Calendar,
  Download,
  FileSpreadsheet,
  FlaskConical,
  IndianRupee,
  LayoutDashboard,
  Menu,
  MessageSquare,
  Package,
  RefreshCw,
  Settings,
  ShieldCheck,
  Stethoscope,
  Users,
  X,
} from "lucide-react";

import { StaffWorkspace, StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import {
  actionAdminAlert,
  createExportJob,
  createStaffShift,
  fetchAdminAlerts,
  fetchAdminDepartments,
  fetchAdminDoctors,
  fetchAdminNotifications,
  fetchAdminOverview,
  fetchAdminStaff,
  fetchAuditHistory,
  fetchExportJobs,
  fetchHospitalSettings,
  fetchLeaveRequests,
  fetchRolesMatrix,
  fetchStaffShifts,
  onboardAdminStaff,
  patchAdminStaff,
  previewHospitalSettings,
  queryAdminAiAssistant,
  retryAdminNotification,
  reviewLeaveRequest,
  rollbackHospitalSettings,
  submitLeaveRequest,
  updateHospitalSettings,
  upsertAdminDepartment,
  upsertAdminDoctor,
  type AdminOverviewResponse,
} from "@/lib/admin-api";
import { fetchStaffWsTicket } from "@/lib/queue-api";
import { SayviaCopilotPanel } from "@/components/voice/sayvia-copilot-panel";

type AdminSection =
  | "overview"
  | "departments"
  | "doctors"
  | "employees"
  | "schedules"
  | "finance"
  | "pharmacy"
  | "laboratory"
  | "alerts"
  | "notifications"
  | "audit"
  | "reports"
  | "ai"
  | "settings";

function AdminWorkspaceInner() {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId || "";
  const hasPermission = useCallback(
    (perm: string) => (workspace?.hasPermission ? workspace.hasPermission(perm) : false),
    [workspace],
  );

  const [section, setSection] = useState<AdminSection>("overview");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [dateRange, setDateRange] = useState("today");
  const [deptFilter, setDeptFilter] = useState("");
  const [overview, setOverview] = useState<AdminOverviewResponse | null>(null);
  const [departments, setDepartments] = useState<Array<Record<string, unknown>>>([]);
  const [doctors, setDoctors] = useState<Array<Record<string, unknown>>>([]);
  const [staffList, setStaffList] = useState<Array<Record<string, unknown>>>([]);
  const [rolesMatrix, setRolesMatrix] = useState<Array<{ role: string; permissions: string[] }>>([]);
  const [shifts, setShifts] = useState<Array<Record<string, unknown>>>([]);
  const [leaves, setLeaves] = useState<Array<Record<string, unknown>>>([]);
  const [alerts, setAlerts] = useState<Array<Record<string, unknown>>>([]);
  const [notifications, setNotifications] = useState<Array<Record<string, unknown>>>([]);
  const [auditEvents, setAuditEvents] = useState<Array<Record<string, unknown>>>([]);
  const [exportJobs, setExportJobs] = useState<Array<Record<string, unknown>>>([]);
  const [settingsData, setSettingsData] = useState<Record<string, unknown> | null>(null);

  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  // Forms
  const [deptName, setDeptName] = useState("");
  const [deptDesc, setDeptDesc] = useState("");
  const [docDeptId, setDocDeptId] = useState("");
  const [docName, setDocName] = useState("");
  const [docSpec, setDocSpec] = useState("");
  const [docFee, setDocFee] = useState("500.00");

  const [empEmail, setEmpEmail] = useState("");
  const [empName, setEmpName] = useState("");
  const [empRole, setEmpRole] = useState("receptionist");
  const [empPassword, setEmpPassword] = useState("");

  const [shiftUserId, setShiftUserId] = useState("");
  const [shiftDate, setShiftDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [shiftStart, setShiftStart] = useState("09:00");
  const [shiftEnd, setShiftEnd] = useState("17:00");

  const [leaveStart, setLeaveStart] = useState(() => new Date().toISOString().slice(0, 10));
  const [leaveEnd, setLeaveEnd] = useState(() => new Date().toISOString().slice(0, 10));
  const [leaveReason, setLeaveReason] = useState("");

  const [settingsName, setSettingsName] = useState("");
  const [settingsTz, setSettingsTz] = useState("Asia/Kolkata");
  const [settingsPreview, setSettingsPreview] = useState<{ future_appointments_count: number; warnings: string[] } | null>(null);

  const [reportType, setReportType] = useState("daily_operations");
  const [reportFmt, setReportFmt] = useState("csv");

  const [aiQuery, setAiQuery] = useState("");
  const [aiLang, setAiLang] = useState("en-IN");
  const [aiAnswer, setAiAnswer] = useState<string | null>(null);
  const [auditSearch, setAuditSearch] = useState("");

  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadAll = useCallback(async () => {
    if (!hospitalId || !hasPermission("admin:overview:read")) return;
    try {
      const [ov, depts, docs, rls, shs, lvs, alts, sets] = await Promise.all([
        fetchAdminOverview(hospitalId, { date_range: dateRange, department_id: deptFilter || undefined }),
        fetchAdminDepartments(hospitalId).catch(() => []),
        fetchAdminDoctors(hospitalId).catch(() => []),
        fetchRolesMatrix(hospitalId).catch(() => []),
        fetchStaffShifts(hospitalId).catch(() => []),
        fetchLeaveRequests(hospitalId).catch(() => []),
        fetchAdminAlerts(hospitalId, false).catch(() => []),
        fetchHospitalSettings(hospitalId).catch(() => null),
      ]);
      setOverview(ov);
      setDepartments(depts);
      setDoctors(docs);
      setRolesMatrix(rls);
      setShifts(shs);
      setLeaves(lvs);
      setAlerts(alts);
      if (sets) {
        setSettingsData(sets);
        setSettingsName((prev) => prev || String(sets.display_name || ""));
        setSettingsTz((prev) => prev || String(sets.timezone || "Asia/Kolkata"));
      }
      if (hasPermission("staff:read")) {
        fetchAdminStaff(hospitalId).then(setStaffList).catch(() => {});
      }
      if (hasPermission("audit:read")) {
        fetchAuditHistory(hospitalId, auditSearch || undefined).then(setAuditEvents).catch(() => {});
      }
      if (hasPermission("notifications:manage")) {
        fetchAdminNotifications(hospitalId).then(setNotifications).catch(() => {});
      }
      if (hasPermission("analytics:export")) {
        fetchExportJobs(hospitalId).then(setExportJobs).catch(() => {});
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load administration data.");
    }
  }, [hospitalId, dateRange, deptFilter, auditSearch, hasPermission]);

  useEffect(() => {
    const id = setTimeout(() => {
      setOverview(null);
      setDepartments([]);
      setDoctors([]);
      setStaffList([]);
      setAlerts([]);
      setSettingsName("");
      void loadAll();
    }, 0);
    return () => clearTimeout(id);
  }, [hospitalId, loadAll]);

  // Real-time WebSocket subscription with debounced refresh & polling fallback
  useEffect(() => {
    if (!hospitalId || !workspace?.identity) return;
    let ws: WebSocket | null = null;
    let closed = false;

    const connectWs = async () => {
      try {
        const ticket = await fetchStaffWsTicket(hospitalId);
        if (closed || !ticket) return;
        const proto = window.location.protocol === "https:" ? "wss" : "ws";
        const host = window.location.host;
        const apiUrl = workspace.apiBaseUrl ? workspace.apiBaseUrl.replace(/^http/, "ws") : `${proto}://${host}`;
        ws = new WebSocket(`${apiUrl}/api/v1/ws/queue?hospital_id=${encodeURIComponent(hospitalId)}&ws_ticket=${encodeURIComponent(ticket)}`);
        ws.onopen = () => setWsConnected(true);
        ws.onclose = () => setWsConnected(false);
        ws.onmessage = () => {
          if (debounceRef.current) clearTimeout(debounceRef.current);
          debounceRef.current = setTimeout(() => {
            void loadAll();
          }, 400);
        };
      } catch {
        setWsConnected(false);
      }
    };
    void connectWs();

    const poll = setInterval(() => {
      if (!wsConnected) void loadAll();
    }, 15000);

    return () => {
      closed = true;
      clearInterval(poll);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      ws?.close();
    };
  }, [hospitalId, workspace?.identity, workspace?.apiBaseUrl, loadAll, wsConnected]);

  const runAction = async (fn: () => Promise<void>, okText: string) => {
    setBusy(true);
    setErr(null);
    setBanner(null);
    try {
      await fn();
      setBanner(okText);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Operation failed.");
    } finally {
      setBusy(false);
    }
  };

  if (!workspace?.identity) return null;
  if (!hasPermission("admin:overview:read")) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        You do not have permission (`admin:overview:read`) to access the Hospital Administration Console.
      </div>
    );
  }

  const navItems: Array<{ key: AdminSection; label: string; icon: React.ReactNode; perm?: string }> = [
    { key: "overview", label: "Operations Overview", icon: <LayoutDashboard className="h-4 w-4" /> },
    { key: "departments", label: "Departments", icon: <Building2 className="h-4 w-4" /> },
    { key: "doctors", label: "Doctors", icon: <Stethoscope className="h-4 w-4" /> },
    { key: "employees", label: "Employees & Roles", icon: <Users className="h-4 w-4" />, perm: "staff:read" },
    { key: "schedules", label: "Shifts & Leave", icon: <Calendar className="h-4 w-4" /> },
    { key: "finance", label: "Financial Analytics", icon: <IndianRupee className="h-4 w-4" />, perm: "analytics:financial:read" },
    { key: "pharmacy", label: "Pharmacy & Inventory", icon: <Package className="h-4 w-4" />, perm: "analytics:pharmacy:read" },
    { key: "laboratory", label: "Laboratory Analytics", icon: <FlaskConical className="h-4 w-4" />, perm: "analytics:laboratory:read" },
    { key: "alerts", label: `Alert Center (${overview?.open_admin_alerts ?? 0})`, icon: <AlertTriangle className="h-4 w-4" /> },
    { key: "notifications", label: "Notifications", icon: <Bell className="h-4 w-4" />, perm: "notifications:manage" },
    { key: "audit", label: "Audit History", icon: <ShieldCheck className="h-4 w-4" />, perm: "audit:read" },
    { key: "reports", label: "Reports & Exports", icon: <FileSpreadsheet className="h-4 w-4" />, perm: "analytics:export" },
    { key: "ai", label: "AI Admin Assistant", icon: <MessageSquare className="h-4 w-4" /> },
    { key: "settings", label: "Hospital Settings", icon: <Settings className="h-4 w-4" /> },
  ];

  const visibleNav = navItems.filter((n) => !n.perm || hasPermission(n.perm));
  const ops = overview?.operations;
  const fin = overview?.finance;
  const pi = overview?.pharmacy_inventory;
  const lab = overview?.laboratory;
  const maxDeptLoad = Math.max(1, ...(ops?.department_workload.map((d) => d.scheduled) || [1]));

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col lg:flex-row">
      {/* Mobile Header */}
      <div className="lg:hidden flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
        <button type="button" aria-label="Toggle menu" onClick={() => setSidebarOpen((v) => !v)} className="rounded-lg border border-slate-200 p-2">
          {sidebarOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
        </button>
        <span className="font-bold text-sm text-[#0E5888]">SayVia Administration</span>
        <span className="text-[11px] font-medium text-emerald-700">{wsConnected ? "Live" : "Sync"}</span>
      </div>

      {/* Collapsible Sidebar */}
      <aside className={`${sidebarOpen ? "block" : "hidden"} lg:block w-full lg:w-64 shrink-0 border-r border-slate-200 bg-white p-4 space-y-4`}>
        <div>
          <div className="text-xs font-bold uppercase tracking-wider text-[#0E5888]">SayVia Admin Console</div>
          <div className="mt-1 text-sm font-semibold text-slate-900 truncate">{workspace.hospitalName}</div>
          <div className="text-[11px] text-slate-500">{workspace.dashboard?.role} · {wsConnected ? "WebSocket Live" : "Polling Sync"}</div>
        </div>
        <nav className="space-y-1">
          {visibleNav.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => {
                setSection(item.key);
                setSidebarOpen(false);
              }}
              className={`w-full flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-semibold text-left transition ${
                section === item.key ? "bg-[#0E5888] text-white" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              {item.icon}
              <span className="truncate">{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="pt-3 border-t border-slate-200 space-y-1.5 text-xs">
          <Link href="/staff" className="block rounded-lg px-3 py-1.5 text-slate-600 hover:bg-slate-100">← Staff Workspace</Link>
          <Link href="/staff/laboratory" className="block rounded-lg px-3 py-1.5 text-slate-600 hover:bg-slate-100">Diagnostic Resources</Link>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 p-4 sm:p-6 space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
              <BarChart3 className="h-5 w-5 text-[#0E5888]" />
              {visibleNav.find((n) => n.key === section)?.label || "Hospital Administration"}
            </h1>
            <p className="text-xs text-slate-500">
              Freshness: {overview?.freshness_timestamp ? new Date(overview.freshness_timestamp).toLocaleTimeString() : "Loading…"}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select aria-label="Date range" value={dateRange} onChange={(e) => setDateRange(e.target.value)} className="rounded-xl border border-slate-200 bg-white px-3 py-2">
              <option value="today">Today</option>
              <option value="yesterday">Yesterday</option>
              <option value="last_7_days">Last 7 Days</option>
              <option value="last_30_days">Last 30 Days</option>
              <option value="current_month">Current Month</option>
              <option value="previous_month">Previous Month</option>
              <option value="current_quarter">Current Quarter</option>
            </select>
            <select aria-label="Department filter" value={deptFilter} onChange={(e) => setDeptFilter(e.target.value)} className="rounded-xl border border-slate-200 bg-white px-3 py-2">
              <option value="">All Departments</option>
              {departments.map((d) => (
                <option key={String(d.department_id)} value={String(d.department_id)}>{String(d.name)}</option>
              ))}
            </select>
            <button type="button" onClick={() => void loadAll()} className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 font-semibold text-slate-700 hover:bg-slate-50">
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          </div>
        </header>

        {banner && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">{banner}</div>}
        {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">{err}</div>}

        {section === "overview" && (
          <div className="space-y-6">
            <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                ["Unique Patients", ops?.patients.unique_patients ?? "—"],
                ["Scheduled Appointments", ops?.appointments.total_scheduled ?? "—"],
                ["Completed Consultations", ops?.appointments.completed ?? "—"],
                ["Waiting / In Progress", ops ? `${ops.appointments.waiting} / ${ops.appointments.in_progress}` : "—"],
                ["Avg Wait Time (min)", ops?.queue_and_wait.avg_wait_minutes ?? "N/A"],
                ["Active Doctors", ops?.workforce.active_doctors ?? "—"],
                ["Lab Pending Review", lab?.pending_review ?? "—"],
                ["Low Stock Products", pi?.inventory.low_stock_products ?? "—"],
              ].map(([label, val]) => (
                <div key={String(label)} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="text-[11px] font-medium text-slate-500">{label}</div>
                  <div className="mt-1 text-lg font-bold text-[#0E5888]">{String(val)}</div>
                </div>
              ))}
            </section>

            {fin && (
              <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  ["Gross Invoiced", `₹${fin.gross_invoiced}`],
                  ["Net Invoiced", `₹${fin.net_invoiced}`],
                  ["External Collections", `₹${fin.external_collections}`],
                  ["Outstanding Receivables", `₹${fin.outstanding_receivables}`],
                ].map(([label, val]) => (
                  <div key={String(label)} className="rounded-2xl border border-emerald-200 bg-emerald-50/40 p-4 shadow-sm">
                    <div className="text-[11px] font-medium text-emerald-900">{label}</div>
                    <div className="mt-1 text-lg font-bold text-[#0B8457]">{val}</div>
                  </div>
                ))}
              </section>
            )}

            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2"><Activity className="h-4 w-4 text-[#0E5888]" /> Department Workload &amp; Tabular Breakdown</h2>
              {ops?.department_workload.length ? (
                <div className="space-y-2 text-xs">
                  {ops.department_workload.map((dw) => (
                    <div key={dw.department_name} className="space-y-1">
                      <div className="flex justify-between font-medium">
                        <span>{dw.department_name}</span>
                        <span>{dw.scheduled} scheduled · {dw.completed} completed · {dw.cancelled} cancelled</span>
                      </div>
                      <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                        <div className="h-full bg-[#0E5888] rounded-full" style={{ width: `${Math.round((dw.scheduled / maxDeptLoad) * 100)}%` }} />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-xs text-slate-500">No appointment activity recorded in the selected date range.</div>
              )}
            </section>
          </div>
        )}

        {section === "departments" && (
          <div className="grid lg:grid-cols-2 gap-6 text-xs">
            {hasPermission("admin:department:manage") && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h2 className="text-sm font-bold">Create Department</h2>
                <input placeholder="Department Name *" value={deptName} onChange={(e) => setDeptName(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <input placeholder="Description *" value={deptDesc} onChange={(e) => setDeptDesc(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <button
                  type="button"
                  disabled={busy || !deptName || !deptDesc}
                  onClick={() =>
                    void runAction(async () => {
                      await upsertAdminDepartment(hospitalId, { name: deptName, description: deptDesc });
                      setDeptName("");
                      setDeptDesc("");
                    }, "Department saved.")
                  }
                  className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
                >
                  Create Department
                </button>
              </section>
            )}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2">
              <h2 className="text-sm font-bold">Departments ({departments.length})</h2>
              {departments.map((d) => (
                <div key={String(d.department_id)} className="flex items-center justify-between rounded-xl border border-slate-200 p-3">
                  <div>
                    <strong>{String(d.name)}</strong> · {String(d.active_doctors)} doctor(s) · {String(d.appointment_load)} appt(s)
                    <div className="text-slate-500">{String(d.description)}</div>
                  </div>
                  {hasPermission("admin:department:manage") && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void runAction(() => upsertAdminDepartment(hospitalId, { department_id: d.department_id, is_active: !d.is_active }).then(() => undefined), "Department status updated.")}
                      className="rounded-lg border border-slate-300 px-2.5 py-1 font-semibold"
                    >
                      {d.is_active ? "Deactivate" : "Activate"}
                    </button>
                  )}
                </div>
              ))}
            </section>
          </div>
        )}

        {section === "doctors" && (
          <div className="grid lg:grid-cols-2 gap-6 text-xs">
            {hasPermission("admin:doctor:manage") && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h2 className="text-sm font-bold">Add Doctor Profile</h2>
                <select value={docDeptId} onChange={(e) => setDocDeptId(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2">
                  <option value="">Select Department…</option>
                  {departments.map((d) => (
                    <option key={String(d.department_id)} value={String(d.department_id)}>{String(d.name)}</option>
                  ))}
                </select>
                <input placeholder="Doctor Display Name *" value={docName} onChange={(e) => setDocName(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <input placeholder="Specialty *" value={docSpec} onChange={(e) => setDocSpec(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <input placeholder="Consultation Fee (INR)" value={docFee} onChange={(e) => setDocFee(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <button
                  type="button"
                  disabled={busy || !docDeptId || !docName || !docSpec}
                  onClick={() =>
                    void runAction(async () => {
                      await upsertAdminDoctor(hospitalId, { department_id: docDeptId, display_name: docName, specialty: docSpec, consultation_fee_ref: docFee });
                      setDocName("");
                      setDocSpec("");
                    }, "Doctor profile saved.")
                  }
                  className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
                >
                  Save Doctor
                </button>
              </section>
            )}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2">
              <h2 className="text-sm font-bold">Doctor Directory ({doctors.length})</h2>
              {doctors.map((d) => (
                <div key={String(d.doctor_id)} className="rounded-xl border border-slate-200 p-3">
                  <strong>{String(d.display_name)}</strong> · {String(d.specialty)} ({String(d.department_name || "")})
                  <div className="text-slate-500">Fee Ref: ₹{String(d.consultation_fee_ref)} · Status: {d.is_active ? "Active" : "Inactive"}</div>
                </div>
              ))}
            </section>
          </div>
        )}

        {section === "employees" && (
          <div className="grid lg:grid-cols-2 gap-6 text-xs">
            {hasPermission("admin:staff:manage") && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h2 className="text-sm font-bold">Onboard Staff Member</h2>
                <input placeholder="Email *" value={empEmail} onChange={(e) => setEmpEmail(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <input placeholder="Full Name *" value={empName} onChange={(e) => setEmpName(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <select value={empRole} onChange={(e) => setEmpRole(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2">
                  {rolesMatrix.map((r) => (
                    <option key={r.role} value={r.role}>{r.role}</option>
                  ))}
                </select>
                <input type="password" placeholder="Initial Password *" value={empPassword} onChange={(e) => setEmpPassword(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
                <button
                  type="button"
                  disabled={busy || !empEmail || !empName || !empPassword}
                  onClick={() =>
                    void runAction(async () => {
                      await onboardAdminStaff(hospitalId, { email: empEmail, display_name: empName, role: empRole, password: empPassword });
                      setEmpEmail("");
                      setEmpName("");
                      setEmpPassword("");
                    }, "Staff member onboarded.")
                  }
                  className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
                >
                  Onboard Staff
                </button>
              </section>
            )}
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2">
              <h2 className="text-sm font-bold">Hospital Staff ({staffList.length})</h2>
              {staffList.map((s) => (
                <div key={String(s.membership_id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3">
                  <div>
                    <strong>{String(s.display_name)}</strong> <span className="text-slate-500">({String(s.email)})</span>
                    <div className="text-slate-500">Role: {String(s.role)} · Status: {s.is_active ? "Active" : "Suspended"}</div>
                  </div>
                  {hasPermission("admin:staff:manage") && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void runAction(() => patchAdminStaff(hospitalId, String(s.membership_id), { is_active: !s.is_active }).then(() => undefined), "Staff status updated.")}
                      className="rounded-lg border border-slate-300 px-2.5 py-1 font-semibold"
                    >
                      {s.is_active ? "Suspend" : "Reactivate"}
                    </button>
                  )}
                </div>
              ))}
            </section>
          </div>
        )}

        {section === "schedules" && (
          <div className="grid lg:grid-cols-2 gap-6 text-xs">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold">Staff Shifts ({shifts.length})</h2>
              {hasPermission("admin:schedule:manage") && (
                <div className="grid grid-cols-2 gap-2">
                  <select value={shiftUserId} onChange={(e) => setShiftUserId(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2">
                    <option value="">Select Staff…</option>
                    {staffList.map((s) => (
                      <option key={String(s.user_id)} value={String(s.user_id)}>{String(s.display_name)}</option>
                    ))}
                  </select>
                  <input type="date" value={shiftDate} onChange={(e) => setShiftDate(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                  <input type="time" value={shiftStart} onChange={(e) => setShiftStart(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                  <input type="time" value={shiftEnd} onChange={(e) => setShiftEnd(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                  <button
                    type="button"
                    disabled={busy || !shiftUserId}
                    onClick={() => void runAction(() => createStaffShift(hospitalId, { user_id: shiftUserId, shift_date: shiftDate, start_time: shiftStart, end_time: shiftEnd }).then(() => undefined), "Shift scheduled.")}
                    className="col-span-2 rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
                  >
                    Assign Shift
                  </button>
                </div>
              )}
              {shifts.map((sh) => (
                <div key={String(sh.shift_id)} className="rounded-xl border border-slate-200 p-2.5">
                  <strong>{String(sh.display_name)}</strong> · {String(sh.shift_date)} ({String(sh.start_time)}–{String(sh.end_time)})
                </div>
              ))}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-sm font-bold">Leave Requests ({leaves.length})</h2>
              <div className="grid grid-cols-2 gap-2">
                <input type="date" value={leaveStart} onChange={(e) => setLeaveStart(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input type="date" value={leaveEnd} onChange={(e) => setLeaveEnd(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-2" />
                <input placeholder="Leave reason *" value={leaveReason} onChange={(e) => setLeaveReason(e.target.value)} className="col-span-2 rounded-lg border border-slate-200 px-2.5 py-2" />
                <button
                  type="button"
                  disabled={busy || leaveReason.trim().length < 3}
                  onClick={() =>
                    void runAction(async () => {
                      await submitLeaveRequest(hospitalId, { start_date: leaveStart, end_date: leaveEnd, reason: leaveReason });
                      setLeaveReason("");
                    }, "Leave request submitted.")
                  }
                  className="col-span-2 rounded-xl border border-[#0E5888] px-4 py-2 font-semibold text-[#0E5888]"
                >
                  Submit Leave Request
                </button>
              </div>
              {leaves.map((lv) => (
                <div key={String(lv.leave_id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-2.5">
                  <div>
                    <strong>{String(lv.display_name)}</strong> · {String(lv.start_date)} to {String(lv.end_date)} ({String(lv.status)})
                    <div className="text-slate-500">{String(lv.reason)}</div>
                  </div>
                  {lv.status === "requested" && hasPermission("admin:leave:approve") && (
                    <div className="flex gap-1.5">
                      <button type="button" disabled={busy} onClick={() => void runAction(() => reviewLeaveRequest(hospitalId, String(lv.leave_id), { status: "approved" }).then(() => undefined), "Leave approved.")} className="rounded-lg bg-emerald-700 px-2.5 py-1 text-white font-semibold">Approve</button>
                      <button type="button" disabled={busy} onClick={() => void runAction(() => reviewLeaveRequest(hospitalId, String(lv.leave_id), { status: "rejected" }).then(() => undefined), "Leave rejected.")} className="rounded-lg border border-rose-300 px-2.5 py-1 text-rose-700 font-semibold">Reject</button>
                    </div>
                  )}
                </div>
              ))}
            </section>
          </div>
        )}

        {section === "finance" && fin && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4 text-xs">
            <h2 className="text-sm font-bold">Financial Management Analytics</h2>
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              {[
                ["Gross Invoiced", `₹${fin.gross_invoiced}`],
                ["Discounts & Credits", `₹${fin.approved_discounts_and_credits}`],
                ["Net Invoiced", `₹${fin.net_invoiced}`],
                ["Cash Collected", `₹${fin.cash_collections}`],
                ["Digital Collected", `₹${fin.digital_collections}`],
                ["Advance Applied", `₹${fin.advance_applied}`],
                ["Confirmed Refunds", `₹${fin.confirmed_refunds}`],
                ["Net Retained", `₹${fin.net_retained_collections}`],
                ["Outstanding", `₹${fin.outstanding_receivables}`],
                ["Reconciliation", fin.operational.latest_reconciliation_status],
              ].map(([k, v]) => (
                <div key={String(k)} className="rounded-xl border border-slate-200 p-3">
                  <div className="text-slate-500">{k}</div>
                  <div className="mt-1 font-bold text-[#0B8457]">{v}</div>
                </div>
              ))}
            </div>
            <div>
              <strong>Charges by Category:</strong> {JSON.stringify(fin.charges_by_category)}
            </div>
          </section>
        )}

        {section === "pharmacy" && pi && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
            <h2 className="text-sm font-bold">Pharmacy &amp; Inventory Analytics</h2>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {Object.entries({ ...pi.pharmacy, ...pi.inventory }).map(([k, v]) => (
                <div key={k} className="rounded-xl border border-slate-200 p-3">
                  <div className="text-slate-500">{k.replaceAll("_", " ")}</div>
                  <div className="mt-1 text-base font-bold text-[#0E5888]">{v}</div>
                </div>
              ))}
            </div>
          </section>
        )}

        {section === "laboratory" && lab && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
            <h2 className="text-sm font-bold">Laboratory Operational Analytics</h2>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {Object.entries(lab)
                .filter(([k]) => k !== "freshness_timestamp")
                .map(([k, v]) => (
                  <div key={k} className="rounded-xl border border-slate-200 p-3">
                    <div className="text-slate-500">{k.replaceAll("_", " ")}</div>
                    <div className="mt-1 text-base font-bold text-[#0E5888]">{v ?? "N/A"}</div>
                  </div>
                ))}
            </div>
          </section>
        )}

        {section === "alerts" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold">Administrative Alert Center ({alerts.length})</h2>
              <button type="button" disabled={busy} onClick={() => void runAction(() => fetchAdminAlerts(hospitalId, true).then(setAlerts), "Operational alerts synchronized.")} className="rounded-xl bg-[#0E5888] px-3 py-1.5 font-semibold text-white">
                Sync Alerts
              </button>
            </div>
            {alerts.map((a) => (
              <div key={String(a.alert_id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3">
                <div>
                  <strong className="uppercase">{String(a.severity)}</strong> · {String(a.title)} — {String(a.message)}
                  <div className="text-slate-500">Status: {String(a.status)}</div>
                </div>
                {String(a.status) !== "resolved" && (
                  <div className="flex gap-1.5">
                    <button type="button" disabled={busy} onClick={() => void runAction(() => actionAdminAlert(hospitalId, String(a.alert_id), { action: "acknowledge" }).then(() => undefined), "Alert acknowledged.")} className="rounded-lg border border-slate-300 px-2.5 py-1 font-semibold">Acknowledge</button>
                    <button type="button" disabled={busy} onClick={() => void runAction(() => actionAdminAlert(hospitalId, String(a.alert_id), { action: "resolve", resolution_note: "Resolved via Admin Console" }).then(() => undefined), "Alert resolved.")} className="rounded-lg bg-emerald-700 px-2.5 py-1 font-semibold text-white">Resolve</button>
                  </div>
                )}
              </div>
            ))}
          </section>
        )}

        {section === "notifications" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-2 text-xs">
            <h2 className="text-sm font-bold">Notification Outbox ({notifications.length})</h2>
            {notifications.map((n) => (
              <div key={String(n.outbox_id)} className="flex items-center justify-between rounded-xl border border-slate-200 p-2.5">
                <div>
                  <strong>{String(n.event_type)}</strong> ({String(n.channel)}) · Status: {String(n.status)} · Attempts: {String(n.attempts)}
                </div>
                {n.status === "failed" && (
                  <button type="button" disabled={busy} onClick={() => void runAction(() => retryAdminNotification(hospitalId, String(n.outbox_id)).then(() => undefined), "Notification queued for retry.")} className="rounded-lg bg-[#0E5888] px-2.5 py-1 text-white font-semibold">Retry</button>
                )}
              </div>
            ))}
          </section>
        )}

        {section === "audit" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold">Audit History ({auditEvents.length})</h2>
              <input placeholder="Filter by action…" value={auditSearch} onChange={(e) => setAuditSearch(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-1.5" />
            </div>
            {auditEvents.map((ev) => (
              <div key={String(ev.event_id)} className="rounded-xl border border-slate-200 p-2.5">
                <strong>{String(ev.action)}</strong> ({String(ev.outcome)}) · {String(ev.actor_name || "System")} · {String(ev.occurred_at || "")}
              </div>
            ))}
          </section>
        )}

        {section === "reports" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4 text-xs">
            <h2 className="text-sm font-bold">Structured Report Generation &amp; Exports</h2>
            <div className="flex flex-wrap gap-2">
              <select value={reportType} onChange={(e) => setReportType(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2">
                <option value="daily_operations">Daily Hospital Operations</option>
                <option value="daily_collections">Daily Collections</option>
                <option value="pharmacy_fulfillment">Pharmacy &amp; Inventory Summary</option>
                <option value="diagnostic_workload">Laboratory Workload</option>
                <option value="administrative_audit">Administrative Audit</option>
              </select>
              <select value={reportFmt} onChange={(e) => setReportFmt(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2">
                <option value="csv">CSV</option>
                <option value="pdf">PDF</option>
                <option value="xlsx">XLSX</option>
              </select>
              <button type="button" disabled={busy} onClick={() => void runAction(() => createExportJob(hospitalId, { report_type: reportType, export_format: reportFmt, date_range: dateRange }).then(() => undefined), "Report export generated.")} className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white">
                Generate Export
              </button>
            </div>
            <div className="space-y-2">
              {exportJobs.map((j) => (
                <div key={String(j.job_id)} className="flex items-center justify-between rounded-xl border border-slate-200 p-2.5">
                  <span><strong>{String(j.report_type)}</strong> · {String(j.export_format).toUpperCase()} · {String(j.row_count)} rows</span>
                  <a href={`/api/v1/admin/exports/${String(j.job_id)}/download`} className="inline-flex items-center gap-1 rounded-lg border border-[#0E5888] px-2.5 py-1 font-semibold text-[#0E5888]">
                    <Download className="h-3.5 w-3.5" /> Download
                  </a>
                </div>
              ))}
            </div>
          </section>
        )}

        {section === "ai" && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3 text-xs">
            <h2 className="text-sm font-bold">Multilingual AI Administration Assistant (EN / HI / GU)</h2>
            <div className="flex flex-wrap gap-2">
              <select value={aiLang} onChange={(e) => setAiLang(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2">
                <option value="en-IN">English</option>
                <option value="hi-IN">हिन्दी</option>
                <option value="gu-IN">ગુજરાતી</option>
              </select>
              <input placeholder="Ask about patient visits, collections, wait times, doctors, low stock, or lab reports…" value={aiQuery} onChange={(e) => setAiQuery(e.target.value)} className="flex-1 rounded-lg border border-slate-200 px-3 py-2" />
              <button
                type="button"
                disabled={busy || !aiQuery.trim()}
                onClick={() =>
                  void runAction(async () => {
                    const res = await queryAdminAiAssistant(hospitalId, { transcript: aiQuery, language: aiLang });
                    setAiAnswer(res.response_text);
                  }, "AI query answered from live database.")
                }
                className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white"
              >
                Ask Assistant
              </button>
            </div>
            {aiAnswer && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-950">{aiAnswer}</div>}
            <SayviaCopilotPanel
              roleContext="admin"
              hospitalId={hospitalId}
              title="SAYVIA Unified Admin Copilot"
              subtitle="Voice & text operational intelligence grounded in live database records"
            />
          </section>
        )}

        {section === "settings" && settingsData && (
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4 text-xs">
            <h2 className="text-sm font-bold">Hospital Profile &amp; Configuration (v{String(settingsData.record_version)})</h2>
            <div className="grid sm:grid-cols-2 gap-3">
              <input placeholder="Hospital Display Name" value={settingsName} onChange={(e) => setSettingsName(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2" />
              <input placeholder="Timezone (e.g. Asia/Kolkata)" value={settingsTz} onChange={(e) => setSettingsTz(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2" />
            </div>
            {hasPermission("admin:settings:manage") && (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy} onClick={() => void runAction(() => previewHospitalSettings(hospitalId, { display_name: settingsName, timezone: settingsTz }).then(setSettingsPreview), "Settings preview ready.")} className="rounded-xl border border-slate-300 px-3 py-2 font-semibold">
                  Preview Impact
                </button>
                <button type="button" disabled={busy} onClick={() => void runAction(() => updateHospitalSettings(hospitalId, { display_name: settingsName, timezone: settingsTz }).then(() => undefined), "Hospital settings updated.")} className="rounded-xl bg-[#0E5888] px-4 py-2 font-semibold text-white">
                  Save Settings
                </button>
                {Number(settingsData.record_version) > 1 && (
                  <button type="button" disabled={busy} onClick={() => void runAction(() => rollbackHospitalSettings(hospitalId, Number(settingsData.record_version) - 1).then(() => undefined), "Settings rolled back.")} className="rounded-xl border border-amber-400 px-3 py-2 font-semibold text-amber-800">
                    Rollback to v{Number(settingsData.record_version) - 1}
                  </button>
                )}
              </div>
            )}
            {settingsPreview && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-900">
                Future booked appointments: {settingsPreview.future_appointments_count}. {settingsPreview.warnings.join(" ")}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

export default function AdminPage() {
  return (
    <StaffWorkspace>
      <AdminWorkspaceInner />
    </StaffWorkspace>
  );
}
