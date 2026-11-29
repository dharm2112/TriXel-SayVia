"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  Calendar,
  CheckCircle2,
  Clock,
  PlusCircle,
  Stethoscope,
  UserPlus,
  Users,
  XCircle,
} from "lucide-react";
import { animatePageEntrance } from "@/lib/motion";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";
import { connectQueueWebSocket } from "@/lib/queue-api";
import { type Appointment } from "@/lib/staff-contracts";

interface DepartmentLoad {
  department_name: string;
  count: number;
}

interface AdminMetrics {
  total_doctors: number;
  total_patients: number;
  total_appointments: number;
  today_bookings: number;
  available_slots: number;
  booked_slots: number;
  waiting_patients: number;
  completed_appointments: number;
  cancelled_appointments: number;
  department_loads: DepartmentLoad[];
}

interface StaffOverviewViewProps {
  onNavigateTab: (tab: string) => void;
}

const DEPT_COLORS = [
  "bg-teal-700",
  "bg-blue-600",
  "bg-emerald-600",
  "bg-amber-600",
  "bg-indigo-600",
  "bg-rose-600",
];

export function StaffOverviewView({ onNavigateTab }: StaffOverviewViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { hospitalId, request } = useStaffWorkspace();
  const [liveAppointments, setLiveAppointments] = useState<Appointment[]>([]);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  const loadDashboardData = useCallback(async () => {
    if (!hospitalId) return;
    const today = new Date().toISOString().split("T")[0];
    try {
      const [apts, liveMetrics] = await Promise.all([
        request<Appointment[]>(`/api/v1/staff/appointments?date=${today}`),
        request<AdminMetrics>("/api/v1/staff/metrics"),
      ]);
      if (Array.isArray(apts)) setLiveAppointments(apts);
      if (liveMetrics && typeof liveMetrics.total_doctors === "number") {
        setMetrics(liveMetrics);
      }
    } catch {
      // handled by workspace state
    }
  }, [hospitalId, request]);

  useEffect(() => {
    if (!hospitalId) return;
    let active = true;
    const today = new Date().toISOString().split("T")[0];
    Promise.all([
      request<Appointment[]>(`/api/v1/staff/appointments?date=${today}`),
      request<AdminMetrics>("/api/v1/staff/metrics"),
    ])
      .then(([apts, liveMetrics]) => {
        if (!active) return;
        if (Array.isArray(apts)) setLiveAppointments(apts);
        if (liveMetrics && typeof liveMetrics.total_doctors === "number") {
          setMetrics(liveMetrics);
        }
      })
      .catch(() => {
        // leave empty state if unavailable
      });

    const disconnect = connectQueueWebSocket(() => {
      if (active) void loadDashboardData();
    });

    return () => {
      active = false;
      disconnect();
    };
  }, [hospitalId, request, loadDashboardData]);

  const totalAppointments = metrics?.total_appointments ?? liveAppointments.length;
  const todayBookings = metrics?.today_bookings ?? liveAppointments.length;
  const waitingCount = metrics?.waiting_patients ?? 0;
  const totalDoctors = metrics?.total_doctors ?? 0;
  const totalPatients = metrics?.total_patients ?? 0;
  const availableSlots = metrics?.available_slots ?? 0;
  const bookedSlots = metrics?.booked_slots ?? 0;
  const completedCount = metrics?.completed_appointments ?? 0;
  const cancelledCount = metrics?.cancelled_appointments ?? 0;

  const upcomingAppointments = liveAppointments.slice(0, 6).map((a) => ({
    id: a.appointment_id,
    time: new Date(a.starts_at).toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    }),
    patient: a.patient_name,
    doctor: a.doctor_name,
    dept: a.department_name,
    status: a.status,
  }));

  const rawLoads = metrics?.department_loads ?? [];
  const totalLoadCount = rawLoads.reduce((acc, item) => acc + item.count, 0) || 1;
  const deptLoads = rawLoads.slice(0, 6).map((item, idx) => ({
    name: item.department_name,
    count: item.count,
    pct: Math.round((item.count / totalLoadCount) * 100),
    color: DEPT_COLORS[idx % DEPT_COLORS.length],
  }));

  return (
    <div ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 bg-white p-5 rounded-3xl border border-slate-200/80 shadow-2xs">
        <div>
          <span className="text-[10px] font-bold uppercase tracking-widest text-teal-800 font-mono block">
            VoiceCare Operational Intelligence
          </span>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight mt-0.5">
            Hospital Clinical Insights
          </h1>
        </div>

        <div className="flex items-center gap-2 bg-slate-100 p-1.5 rounded-2xl border border-slate-200 text-xs font-semibold text-slate-700">
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse ml-1" />
          <span>Live PostgreSQL + WS Sync</span>
          <span className="text-slate-300">|</span>
          <span className="font-mono font-bold text-slate-900">
            {new Date().toLocaleDateString("en-IN", { month: "short", day: "numeric", year: "numeric" })}
          </span>
        </div>
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-6 rounded-3xl bg-slate-950 text-white border border-slate-800 shadow-md flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-teal-400">
              Today&apos;s Bookings
            </span>
            <div className="w-8 h-8 rounded-xl bg-teal-500/20 text-teal-400 flex items-center justify-center">
              <Calendar className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-white">
              {todayBookings}
            </span>
            <p className="text-xs text-teal-200/70 mt-1 font-medium">
              {totalAppointments} total appointments recorded
            </p>
          </div>
          <div className="text-xs text-emerald-400 font-semibold font-mono">
            {availableSlots} open slots · {bookedSlots} booked
          </div>
        </div>

        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Waiting Patients
            </span>
            <div className="w-8 h-8 rounded-xl bg-amber-50 text-amber-700 border border-amber-200 flex items-center justify-center">
              <Clock className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">
              {waitingCount}
            </span>
            <p className="text-xs text-slate-500 mt-1 font-medium">
              Active patients in today&apos;s queue
            </p>
          </div>
          <button
            onClick={() => onNavigateTab("queue")}
            className="text-left text-xs text-amber-700 font-semibold hover:underline"
          >
            Open Live Queue →
          </button>
        </div>

        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Completed / Cancelled
            </span>
            <div className="w-8 h-8 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center justify-center">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4 flex items-baseline gap-3">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">
              {completedCount}
            </span>
            <span className="text-sm font-bold text-rose-600 flex items-center gap-1">
              <XCircle className="w-3.5 h-3.5" /> {cancelledCount} cancelled
            </span>
          </div>
          <div className="text-xs text-emerald-700 font-semibold">
            {totalPatients} registered patients
          </div>
        </div>

        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Active Doctors
            </span>
            <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-700 border border-blue-200 flex items-center justify-center">
              <Stethoscope className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">
              {totalDoctors}
            </span>
            <p className="text-xs text-slate-500 mt-1 font-medium">
              Across {rawLoads.length} active departments
            </p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-blue-700 font-semibold">
            <Users className="w-3.5 h-3.5" />
            <span>Database-backed directory</span>
          </div>
        </div>
      </div>

      {/* Main Split: Live Schedule & Department Load */}
      <div className="grid lg:grid-cols-12 gap-6">
        <div className="lg:col-span-8 p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-black text-slate-900 tracking-tight flex items-center gap-2">
                <Activity className="w-4 h-4 text-teal-700" />
                <span>Today&apos;s Appointments</span>
              </h2>
              <p className="text-xs text-slate-500">
                Real-time PostgreSQL appointments synced with voice bookings
              </p>
            </div>
            <button
              onClick={() => onNavigateTab("appointments")}
              className="text-xs font-bold text-teal-700 hover:text-teal-900 flex items-center gap-1"
            >
              <span>View Full Schedule</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="overflow-x-auto">
            {upcomingAppointments.length === 0 ? (
              <p className="text-sm text-slate-500 py-8 text-center">
                No appointments scheduled for today yet. New voice or staff bookings will appear here automatically.
              </p>
            ) : (
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-100 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                    <th className="py-2.5">Time</th>
                    <th className="py-2.5">Patient Name</th>
                    <th className="py-2.5">Doctor &amp; Specialty</th>
                    <th className="py-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-sm">
                  {upcomingAppointments.map((apt) => (
                    <tr key={apt.id} className="hover:bg-slate-50/70 transition-colors font-medium">
                      <td className="py-3 font-mono font-bold text-slate-800">{apt.time}</td>
                      <td className="py-3 text-slate-900 font-semibold">{apt.patient}</td>
                      <td className="py-3 text-slate-600">
                        <div>{apt.doctor}</div>
                        <small className="text-xs text-slate-400">{apt.dept}</small>
                      </td>
                      <td className="py-3">
                        <span className="inline-block px-2.5 py-0.5 rounded-full text-xs font-bold uppercase bg-slate-100 text-slate-700">
                          {apt.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        <div className="lg:col-span-4 space-y-6">
          <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs space-y-4">
            <h3 className="text-base font-black text-slate-900 tracking-tight">
              Department Consultation Load
            </h3>
            <div className="space-y-3">
              {deptLoads.length === 0 ? (
                <p className="text-xs text-slate-500">No department data available yet.</p>
              ) : (
                deptLoads.map((d) => (
                  <div key={d.name} className="space-y-1">
                    <div className="flex justify-between text-xs font-bold">
                      <span className="text-slate-700">{d.name}</span>
                      <span className="text-slate-500 font-mono">
                        {d.count} visits ({d.pct}%)
                      </span>
                    </div>
                    <div className="h-2 w-full bg-slate-100 rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${d.color}`} style={{ width: `${d.pct}%` }} />
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="p-6 rounded-3xl bg-slate-950 text-white shadow-md space-y-3 border border-slate-800">
            <h3 className="text-base font-bold text-teal-100">Quick Clinical Actions</h3>
            <p className="text-xs text-teal-200/70">
              Rapid reception commands for queue control, registration, and slot management
            </p>
            <div className="grid grid-cols-2 gap-2 pt-2">
              <button
                onClick={() => onNavigateTab("queue")}
                className="p-3 rounded-2xl bg-white/10 hover:bg-white/20 text-xs font-bold text-center border border-white/10 transition-colors flex items-center justify-center gap-1.5"
              >
                <PlusCircle className="w-3.5 h-3.5 text-teal-400" />
                <span>Live Queue</span>
              </button>
              <button
                onClick={() => onNavigateTab("patients")}
                className="p-3 rounded-2xl bg-white/10 hover:bg-white/20 text-xs font-bold text-center border border-white/10 transition-colors flex items-center justify-center gap-1.5"
              >
                <UserPlus className="w-3.5 h-3.5 text-teal-400" />
                <span>Register Patient</span>
              </button>
              <button
                onClick={() => onNavigateTab("appointments")}
                className="p-3.5 rounded-2xl bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs font-black text-center transition-colors col-span-2 flex items-center justify-center gap-2"
              >
                <Calendar className="w-4 h-4 stroke-[2.5]" />
                <span>Manage Appointments &amp; Doctors</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
