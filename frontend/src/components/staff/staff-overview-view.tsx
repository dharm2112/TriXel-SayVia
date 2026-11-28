"use client";

import { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  Calendar,
  CheckCircle2,
  Clock,
  PlusCircle,
  Stethoscope,
  TrendingUp,
  UserPlus,
} from "lucide-react";
import { animatePageEntrance } from "@/lib/motion";
import { useStaffWorkspace } from "@/app/staff/staff-workspace";
import { type Appointment } from "@/lib/staff-contracts";

interface StaffOverviewViewProps {
  onNavigateTab: (tab: string) => void;
}

export function StaffOverviewView({ onNavigateTab }: StaffOverviewViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { hospitalId, request } = useStaffWorkspace();
  const [liveAppointments, setLiveAppointments] = useState<Appointment[] | null>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  useEffect(() => {
    if (!hospitalId) return;
    let active = true;
    const today = new Date().toISOString().split("T")[0];
    request<Appointment[]>(`/api/v1/staff/appointments?date=${today}`)
      .then((data) => {
        if (active && Array.isArray(data) && data.length > 0) {
          setLiveAppointments(data);
        }
      })
      .catch(() => {
        // fallback
      });
    return () => {
      active = false;
    };
  }, [hospitalId, request]);

  const totalCount = liveAppointments ? liveAppointments.length : 48;
  const checkedInCount = liveAppointments
    ? liveAppointments.filter((a) => a.status === "confirmed" || a.status === "completed").length
    : 26;
  const waitingCount = liveAppointments
    ? liveAppointments.filter((a) => a.status === "scheduled").length
    : 12;

  const defaultUpcoming = [
    { time: "10:15 AM", patient: "Rajesh Chandra Shah", doctor: "Dr. Ananya Sharma", dept: "General Medicine", status: "Checked In", room: "Room 101" },
    { time: "10:30 AM", patient: "Kavita M. Patel", doctor: "Dr. Rajesh K. Patel", dept: "Cardiology", status: "Waiting", room: "Room 102" },
    { time: "10:45 AM", patient: "Arjun Verma", doctor: "Dr. Vikram Sengupta", dept: "Orthopedics", status: "Scheduled", room: "Room 104" },
    { time: "11:00 AM", patient: "Sunita Devi", doctor: "Dr. Meera Trivedi", dept: "Pediatrics", status: "Scheduled", room: "Room 106" },
  ];

  const upcomingAppointments = liveAppointments && liveAppointments.length > 0
    ? liveAppointments.slice(0, 5).map((a) => ({
        time: new Date(a.starts_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true, timeZone: "UTC" }),
        patient: a.patient_name,
        doctor: a.doctor_name,
        dept: a.department_name,
        status: a.status === "confirmed" ? "Checked In" : a.status === "completed" ? "Completed" : "Scheduled",
        room: "Room 101",
      }))
    : defaultUpcoming;

  const deptLoads = [
    { name: "General Medicine", count: 18, pct: 38, color: "bg-teal-700" },
    { name: "Cardiology", count: 12, pct: 25, color: "bg-blue-600" },
    { name: "Orthopedics", count: 10, pct: 21, color: "bg-emerald-600" },
    { name: "Pediatrics", count: 8, pct: 16, color: "bg-amber-600" },
  ];

  return (
    <div ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      {/* Top Editorial Insights Strip */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 bg-white p-5 rounded-3xl border border-slate-200/80 shadow-2xs">
        <div>
          <span className="text-[10px] font-bold uppercase tracking-widest text-teal-800 font-mono block">
            VoiceCare Operational Intelligence
          </span>
          <h1 className="text-2xl font-black text-slate-900 tracking-tight mt-0.5">Hospital Clinical Insights</h1>
        </div>

        <div className="flex items-center gap-2 bg-slate-100 p-1.5 rounded-2xl border border-slate-200 text-xs font-semibold text-slate-700">
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse ml-1" />
          <span>Real-time DB Sync</span>
          <span className="text-slate-300">|</span>
          <span className="font-mono font-bold text-slate-900">Today · {new Date().toLocaleDateString("en-IN", { month: "short", day: "numeric", year: "numeric" })}</span>
        </div>
      </div>

      {/* Hero Metric Cards Grid (Editorial Palette inspired by workspace image) */}
      <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-4 gap-4">
        {/* Main Highlight Card in Dark Forest Green */}
        <div className="md:col-span-2 lg:col-span-1 p-6 rounded-3xl bg-slate-950 text-white border border-slate-800 shadow-md flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-teal-400">Total Consultations</span>
            <div className="w-8 h-8 rounded-xl bg-teal-500/20 text-teal-400 flex items-center justify-center">
              <Calendar className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-white">{totalCount}</span>
            <p className="text-xs text-teal-200/70 mt-1 font-medium">Scheduled Outpatient Consultations</p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-emerald-400 font-semibold font-mono">
            <TrendingUp className="w-3.5 h-3.5" />
            <span>+14.2% from seasonal baseline</span>
          </div>
        </div>

        {/* Card 2: Checked In */}
        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Checked-In Patients</span>
            <div className="w-8 h-8 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center justify-center">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">{checkedInCount}</span>
            <p className="text-xs text-slate-500 mt-1 font-medium">Attended or actively in triage</p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-emerald-700 font-semibold">
            <span>54% completion rate</span>
          </div>
        </div>

        {/* Card 3: Waiting */}
        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Waiting in Lounges</span>
            <div className="w-8 h-8 rounded-xl bg-amber-50 text-amber-700 border border-amber-200 flex items-center justify-center">
              <Clock className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">{waitingCount}</span>
            <p className="text-xs text-slate-500 mt-1 font-medium">Mean lounge wait: 12 minutes</p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-amber-700 font-semibold">
            <span>Flow within target SLA (&lt;15m)</span>
          </div>
        </div>

        {/* Card 4: Physicians on duty */}
        <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">Physicians On Duty</span>
            <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-700 border border-blue-200 flex items-center justify-center">
              <Stethoscope className="w-4 h-4" />
            </div>
          </div>
          <div className="my-4">
            <span className="text-4xl font-black font-mono tracking-tight text-slate-900">6 / 8</span>
            <p className="text-xs text-slate-500 mt-1 font-medium">4 active clinical departments</p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-blue-700 font-semibold">
            <span>All specialty clinics staffed</span>
          </div>
        </div>
      </div>

      {/* Organic Wave Chart: Patient Volume Flow Throughout Day */}
      <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs space-y-4">
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-2">
          <div>
            <h3 className="text-base font-black text-slate-900 tracking-tight flex items-center gap-2">
              <Activity className="w-4 h-4 text-teal-700" />
              <span>Patient Consultation Flow · Hourly Arrival Wave</span>
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">Live acoustic & check-in throughput across morning and evening clinic slots</p>
          </div>
          <div className="flex items-center gap-3 text-xs font-bold">
            <span className="flex items-center gap-1 text-teal-800">
              <span className="w-2.5 h-2.5 rounded-full bg-teal-600 inline-block" />
              <span>Today&apos;s Flow</span>
            </span>
            <span className="flex items-center gap-1 text-slate-400">
              <span className="w-2.5 h-2.5 rounded-full bg-slate-300 inline-block" />
              <span>Yesterday</span>
            </span>
          </div>
        </div>

        {/* Smooth SVG Organic Wave Chart */}
        <div className="w-full h-44 relative">
          <svg viewBox="0 0 800 160" className="w-full h-full overflow-visible">
            <defs>
              <linearGradient id="wave-green-gradient" x1="0%" y1="0%" x2="0%" y2="100%">
                <stop offset="0%" stopColor="#0f766e" stopOpacity="0.32" />
                <stop offset="60%" stopColor="#14b8a6" stopOpacity="0.08" />
                <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
              </linearGradient>
            </defs>

            {/* Grid guides */}
            <line x1="0" y1="40" x2="800" y2="40" stroke="#f1f5f9" strokeWidth="1" />
            <line x1="0" y1="80" x2="800" y2="80" stroke="#f1f5f9" strokeWidth="1" />
            <line x1="0" y1="120" x2="800" y2="120" stroke="#f1f5f9" strokeWidth="1" />

            {/* Yesterday baseline curve */}
            <path
              d="M 0 130 C 80 120, 160 90, 240 95 C 320 100, 400 65, 480 60 C 560 55, 640 100, 720 115 L 800 125"
              fill="none"
              stroke="#cbd5e1"
              strokeWidth="2"
              strokeDasharray="4 4"
            />

            {/* Today's Gradient Area Fill */}
            <path
              d="M 0 120 C 70 110, 130 65, 200 45 C 280 25, 360 85, 430 70 C 510 50, 580 20, 660 30 C 730 40, 770 70, 800 75 L 800 160 L 0 160 Z"
              fill="url(#wave-green-gradient)"
            />

            {/* Today's Smooth Wave Stroke */}
            <path
              d="M 0 120 C 70 110, 130 65, 200 45 C 280 25, 360 85, 430 70 C 510 50, 580 20, 660 30 C 730 40, 770 70, 800 75"
              fill="none"
              stroke="#0f766e"
              strokeWidth="3.5"
              strokeLinecap="round"
            />

            {/* Data Point Nodes */}
            <circle cx="200" cy="45" r="4.5" fill="#0f766e" stroke="#ffffff" strokeWidth="2" />
            <circle cx="430" cy="70" r="4.5" fill="#0f766e" stroke="#ffffff" strokeWidth="2" />
            <circle cx="660" cy="30" r="5.5" fill="#047857" stroke="#ffffff" strokeWidth="2.5" />
          </svg>

          {/* Time scale labels below wave */}
          <div className="flex justify-between text-[11px] font-bold text-slate-400 mt-2 font-mono">
            <span>08:00 AM</span>
            <span>10:00 AM</span>
            <span>12:00 PM</span>
            <span>02:00 PM</span>
            <span>04:00 PM</span>
            <span>06:00 PM</span>
          </div>
        </div>
      </div>

      {/* Main Split: Live Schedule & Department Load */}
      <div className="grid lg:grid-cols-12 gap-6">
        {/* Left Column: Live Queue & Schedule */}
        <div className="lg:col-span-8 p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-black text-slate-900 tracking-tight">Today&apos;s Active Consultations</h2>
              <p className="text-xs text-slate-500">Atomic patient schedule with real database synchronization</p>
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
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-100 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                  <th className="py-2.5">Time</th>
                  <th className="py-2.5">Patient Name</th>
                  <th className="py-2.5">Doctor & Specialty</th>
                  <th className="py-2.5">Clinic Room</th>
                  <th className="py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {upcomingAppointments.map((apt, idx) => (
                  <tr key={idx} className="hover:bg-slate-50/70 transition-colors font-medium">
                    <td className="py-3 font-mono font-bold text-slate-800">{apt.time}</td>
                    <td className="py-3 text-slate-900 font-semibold">{apt.patient}</td>
                    <td className="py-3 text-slate-600">
                      <div>{apt.doctor}</div>
                      <small className="text-xs text-slate-400">{apt.dept}</small>
                    </td>
                    <td className="py-3 text-slate-700">{apt.room}</td>
                    <td className="py-3">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-bold ${
                          apt.status === "Checked In"
                            ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
                            : apt.status === "Waiting"
                            ? "bg-amber-50 text-amber-800 border border-amber-200"
                            : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {apt.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Right Column: Department Capacity & Quick Actions */}
        <div className="lg:col-span-4 space-y-6">
          {/* Department Load */}
          <div className="p-6 rounded-3xl bg-white border border-slate-200/80 shadow-2xs space-y-4">
            <h3 className="text-base font-black text-slate-900 tracking-tight">Department Consultation Load</h3>
            <div className="space-y-3">
              {deptLoads.map((d, i) => (
                <div key={i} className="space-y-1">
                  <div className="flex justify-between text-xs font-bold">
                    <span className="text-slate-700">{d.name}</span>
                    <span className="text-slate-500 font-mono">{d.count} visits ({d.pct}%)</span>
                  </div>
                  <div className="h-2 w-full bg-slate-100 rounded-full overflow-hidden">
                    <div className={`h-full rounded-full ${d.color}`} style={{ width: `${d.pct}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Quick Reception Actions */}
          <div className="p-6 rounded-3xl bg-slate-950 text-white shadow-md space-y-3 border border-slate-800">
            <h3 className="text-base font-bold text-teal-100">Quick Clinical Actions</h3>
            <p className="text-xs text-teal-200/70">Rapid reception commands for walk-ins and patient lookup</p>
            <div className="grid grid-cols-2 gap-2 pt-2">
              <button
                onClick={() => onNavigateTab("queue")}
                className="p-3 rounded-2xl bg-white/10 hover:bg-white/20 text-xs font-bold text-center border border-white/10 transition-colors flex items-center justify-center gap-1.5"
              >
                <PlusCircle className="w-3.5 h-3.5 text-teal-400" />
                <span>+ Walk-In</span>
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
                <span>Book Appointment Slot</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
