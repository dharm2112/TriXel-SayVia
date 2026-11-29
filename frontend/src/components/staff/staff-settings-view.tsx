"use client";

import { useState } from "react";
import { MOCK_HOSPITAL_INFO } from "@/lib/mock-data";

export function StaffSettingsView() {
  const [hospitalName, setHospitalName] = useState(MOCK_HOSPITAL_INFO.name);
  const [emergencyExt, setEmergencyExt] = useState("Ext. 999");
  const [opdHours, setOpdHours] = useState("08:00 AM - 08:00 PM");
  const [savedNotice, setSavedNotice] = useState(false);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setSavedNotice(true);
    setTimeout(() => setSavedNotice(false), 3000);
  };

  return (
    <div className="space-y-6 max-w-4xl animate-in fade-in duration-200">
      <div>
        <h1 className="text-2xl font-black text-slate-900 tracking-tight">Hospital Operational Settings</h1>
        <p className="text-sm text-slate-500">Configure tenant parameters, emergency dispatch, and public profile</p>
      </div>

      <div
        role="note"
        className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs font-semibold text-amber-900"
      >
        Prototype Preview: No backend settings update endpoint is configured yet. Changes here are local preview state only.
      </div>

      {savedNotice && (
        <div
          role="status"
          className="p-4 rounded-xl bg-emerald-50 border border-emerald-300 text-emerald-900 text-sm font-bold animate-in fade-in"
        >
          ✓ Configuration changes recorded and audited successfully.
        </div>
      )}

      <form onSubmit={handleSave} className="p-6 rounded-2xl bg-white border border-slate-200 shadow-xs space-y-5">
        <div>
          <label
            htmlFor="staff-setting-hospital-name"
            className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
          >
            Hospital Facility Display Name
          </label>
          <input
            id="staff-setting-hospital-name"
            type="text"
            value={hospitalName}
            onChange={(e) => setHospitalName(e.target.value)}
            className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
          />
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="staff-setting-emergency-ext"
              className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
            >
              Internal Emergency Extension
            </label>
            <input
              id="staff-setting-emergency-ext"
              type="text"
              value={emergencyExt}
              onChange={(e) => setEmergencyExt(e.target.value)}
              className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
            />
          </div>

          <div>
            <label
              htmlFor="staff-setting-opd-hours"
              className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
            >
              General Outpatient Hours
            </label>
            <input
              id="staff-setting-opd-hours"
              type="text"
              value={opdHours}
              onChange={(e) => setOpdHours(e.target.value)}
              className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
            />
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
          <span className="text-xs font-bold text-slate-700">AI Speech & Language Adapters</span>
          <p className="text-xs text-slate-500">
            Configured Multilingual Adapters: Replaceable backend speech provider (Sarvam AI / Azure Speech) for <code className="font-mono">gu-IN</code>, <code className="font-mono">hi-IN</code>, <code className="font-mono">en-IN</code>.
          </p>
        </div>

        <button
          type="submit"
          className="px-6 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-bold text-sm shadow-xs transition-all"
        >
          Save Hospital Settings
        </button>
      </form>
    </div>
  );
}
