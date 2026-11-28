"use client";

import { useEffect, useRef } from "react";
import {
  ArrowRight,
  Calendar,
  CheckCircle2,
  Clock,
  PlusCircle,
  Stethoscope,
  UserPlus,
} from "lucide-react";
import { animatePageEntrance } from "@/lib/motion";

interface StaffOverviewViewProps {
  onNavigateTab: (tab: string) => void;
}

export function StaffOverviewView({ onNavigateTab }: StaffOverviewViewProps) {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  const metrics = [
    {
      label: "Today's Appointments",
      value: "48",
      change: "+12% from yesterday",
      icon: <Calendar className="w-4 h-4 text-teal-700" />,
      color: "bg-teal-50 border-teal-200",
    },
    {
      label: "Checked-In Patients",
      value: "26",
      change: "14 completed",
      icon: <CheckCircle2 className="w-4 h-4 text-emerald-700" />,
      color: "bg-emerald-50 border-emerald-200",
    },
    {
      label: "Waiting in Queue",
      value: "12",
      change: "Avg wait: 14 mins",
      icon: <Clock className="w-4 h-4 text-amber-700" />,
      color: "bg-amber-50 border-amber-200",
    },
    {
      label: "Physicians On Duty",
      value: "6 / 8",
      change: "All departments active",
      icon: <Stethoscope className="w-4 h-4 text-sky-700" />,
      color: "bg-sky-50 border-sky-200",
    },
  ];

  const upcomingAppointments = [
    { time: "10:15 AM", patient: "Rajesh Chandra Shah", doctor: "Dr. Ananya Sharma", dept: "General Medicine", status: "Checked In", room: "Room 101" },
    { time: "10:30 AM", patient: "Kavita M. Patel", doctor: "Dr. Rajesh K. Patel", dept: "Cardiology", status: "Waiting", room: "Room 102" },
    { time: "10:45 AM", patient: "Arjun Verma", doctor: "Dr. Vikram Sengupta", dept: "Orthopedics", status: "Scheduled", room: "Room 104" },
    { time: "11:00 AM", patient: "Sunita Devi", doctor: "Dr. Meera Trivedi", dept: "Pediatrics", status: "Scheduled", room: "Room 106" },
  ];

  const deptLoads = [
    { name: "General Medicine", count: 18, pct: 38, color: "bg-teal-600" },
    { name: "Cardiology", count: 12, pct: 25, color: "bg-emerald-600" },
    { name: "Orthopedics", count: 10, pct: 21, color: "bg-sky-600" },
    { name: "Pediatrics", count: 8, pct: 16, color: "bg-amber-600" },
  ];

  return (
    <div ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      {/* Metric Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {metrics.map((m, i) => (
          <div key={i} className="p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs flex flex-col justify-between">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-500">{m.label}</span>
              <div className={`w-8 h-8 rounded-lg flex items-center justify-center font-bold text-sm border ${m.color}`}>
                {m.icon}
              </div>
            </div>
            <div className="my-3">
              <span className="text-3xl font-black text-slate-900 font-mono">{m.value}</span>
            </div>
            <span className="text-xs font-semibold text-slate-400">{m.change}</span>
          </div>
        ))}
      </div>

      {/* Main Split: Live Schedule & Department Load */}
      <div className="grid lg:grid-cols-12 gap-6">
        {/* Left Column: Live Queue & Schedule */}
        <div className="lg:col-span-8 p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-black text-slate-900 tracking-tight">Today&apos;s Active Schedule</h2>
              <p className="text-xs text-slate-500">Real-time status of current and upcoming consultations</p>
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
          <div className="p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs space-y-4">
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
          <div className="p-6 rounded-2xl bg-gradient-to-br from-teal-950 via-slate-900 to-slate-950 text-white shadow-md space-y-3 border border-teal-900/50">
            <h3 className="text-base font-bold text-teal-100">Quick Reception Actions</h3>
            <p className="text-xs text-teal-200/70">Rapid reception commands for walk-ins and patient lookup</p>
            <div className="grid grid-cols-2 gap-2 pt-2">
              <button
                onClick={() => onNavigateTab("queue")}
                className="p-3 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-bold text-center border border-white/10 transition-colors flex items-center justify-center gap-1.5"
              >
                <PlusCircle className="w-3.5 h-3.5" />
                <span>+ Walk-In</span>
              </button>
              <button
                onClick={() => onNavigateTab("patients")}
                className="p-3 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-bold text-center border border-white/10 transition-colors flex items-center justify-center gap-1.5"
              >
                <UserPlus className="w-3.5 h-3.5" />
                <span>Register Patient</span>
              </button>
              <button
                onClick={() => onNavigateTab("appointments")}
                className="p-3.5 rounded-xl bg-teal-500 hover:bg-teal-400 text-slate-950 text-xs font-black text-center transition-colors col-span-2 flex items-center justify-center gap-2"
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
