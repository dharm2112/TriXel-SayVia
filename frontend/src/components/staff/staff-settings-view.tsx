"use client";

import { useContext, useEffect, useState } from "react";
import { StaffWorkspaceContext } from "@/app/staff/staff-workspace";
import { getHospitalInfo, type HospitalInfo } from "@/lib/hospital-info";

export function StaffSettingsView() {
  const workspace = useContext(StaffWorkspaceContext);
  const hospitalId = workspace?.hospitalId ?? null;
  const request = workspace?.request;
  const [hospitalName, setHospitalName] = useState("");
  const [address, setAddress] = useState("");
  const [phone, setPhone] = useState("");
  const [openingHours, setOpeningHours] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    let active = true;
    getHospitalInfo(window.location.origin)
      .then((info: HospitalInfo) => {
        if (!active) return;
        setHospitalName(info.name);
        setAddress(info.address);
        setPhone(info.phone);
        setOpeningHours(info.opening_hours);
      })
      .catch(() => {
        // leave blank if offline
      });
    return () => {
      active = false;
    };
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSavedNotice(null);
    setErrorMsg(null);
    try {
      if (!hospitalId || !request) throw new Error("Staff session required to update hospital settings.");
      await request("/api/v1/staff/hospital-info", {
        method: "PATCH",
        body: JSON.stringify({
          name: hospitalName,
          address,
          phone,
          opening_hours: openingHours,
        }),
      });
      setSavedNotice("Hospital settings saved to PostgreSQL.");
      setTimeout(() => setSavedNotice(null), 4000);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not save hospital settings.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6 max-w-4xl animate-in fade-in duration-200">
      <div>
        <h1 className="text-2xl font-black text-slate-900 tracking-tight">Hospital Operational Settings</h1>
        <p className="text-sm text-slate-500">
          Configure hospital profile, contact number, and outpatient hours in PostgreSQL
        </p>
      </div>

      {savedNotice && (
        <div
          role="status"
          className="p-4 rounded-xl bg-emerald-50 border border-emerald-300 text-emerald-900 text-sm font-bold animate-in fade-in"
        >
          ✓ {savedNotice}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-sm font-bold"
        >
          {errorMsg}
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
            required
            className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
          />
        </div>

        <div>
          <label
            htmlFor="staff-setting-address"
            className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
          >
            Campus Address
          </label>
          <input
            id="staff-setting-address"
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            required
            className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
          />
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="staff-setting-emergency-ext"
              className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1"
            >
              Hospital Contact Phone
            </label>
            <input
              id="staff-setting-emergency-ext"
              type="text"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              required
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
              value={openingHours}
              onChange={(e) => setOpeningHours(e.target.value)}
              required
              className="w-full px-4 py-2.5 rounded-xl border border-slate-300 font-semibold text-slate-900"
            />
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
          <span className="text-xs font-bold text-slate-700">AI Speech &amp; Language Adapters</span>
          <p className="text-xs text-slate-500">
            Configured Multilingual Adapters: Sarvam AI STT/TTS + Groq/Gemini LLM for{" "}
            <code className="font-mono">gu-IN</code>, <code className="font-mono">hi-IN</code>,{" "}
            <code className="font-mono">en-IN</code>.
          </p>
        </div>

        <button
          type="submit"
          disabled={saving}
          className="px-6 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 disabled:opacity-60 text-white font-bold text-sm shadow-xs transition-all"
        >
          {saving ? "Saving..." : "Save Hospital Settings"}
        </button>
      </form>
    </div>
  );
}
