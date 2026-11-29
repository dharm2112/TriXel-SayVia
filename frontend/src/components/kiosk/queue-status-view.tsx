"use client";

import { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  Clock,
  Search,
  ShieldCheck,
} from "lucide-react";
import { TRANSLATIONS } from "@/lib/i18n";
import { animatePageEntrance } from "@/lib/motion";
import { type VoiceLanguage } from "@/lib/voice";

interface QueueStatusViewProps {
  language: VoiceLanguage;
  onBack: () => void;
}

export function QueueStatusView({ language, onBack }: QueueStatusViewProps) {
  const t = TRANSLATIONS[language];
  const containerRef = useRef<HTMLDivElement>(null);
  const [tokenInput, setTokenInput] = useState("VC-204");
  const [searchedToken, setSearchedToken] = useState<string | null>("VC-204");

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
    }
  }, []);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (tokenInput.trim()) {
      setSearchedToken(tokenInput.trim().toUpperCase());
    }
  };

  return (
    <section ref={containerRef} className="space-y-6 animate-in fade-in duration-200">
      {/* Top Header & Back */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <button
            onClick={onBack}
            className="inline-flex items-center gap-2 text-sm font-bold text-teal-800 hover:text-teal-950 mb-2 transition-colors py-1.5 px-3 -ml-2 rounded-xl hover:bg-teal-50"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t.backToHome}</span>
          </button>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">{t.queueTitle}</h1>
          <p className="text-base text-slate-600 mt-1">{t.queueSubtitle}</p>
          <div className="mt-2 inline-flex items-center gap-2 px-3 py-1 rounded-full bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-600">
            <span className="w-2 h-2 rounded-full bg-teal-500 animate-pulse" />
            <span>Demonstration Preview · Real-time Queue Engine (Backend endpoint deferred in Roadmap)</span>
          </div>
        </div>
      </div>

      {/* Token Search Form */}
      <form onSubmit={handleSearch} className="max-w-xl flex gap-3">
        <div className="relative flex-1">
          <label htmlFor="queue-token-input" className="sr-only">
            {t.enterTokenPlaceholder}
          </label>
          <Search className="w-5 h-5 absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            id="queue-token-input"
            type="text"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder={t.enterTokenPlaceholder}
            className="w-full pl-12 pr-5 py-4 rounded-xl border border-slate-300 font-mono font-bold text-xl text-slate-900 uppercase placeholder:normal-case placeholder:font-sans placeholder:font-normal placeholder:text-sm focus:ring-2 focus:ring-teal-600 min-h-[56px]"
          />
        </div>
        <button
          type="submit"
          className="px-6 py-4 rounded-xl bg-teal-800 hover:bg-teal-900 text-white font-bold text-base shadow-xs min-h-[56px]"
        >
          {t.checkStatusBtn}
        </button>
      </form>

      {/* Live Operational Board Cards */}
      <div className="grid md:grid-cols-2 gap-6 max-w-4xl" aria-live="polite">
        {/* Currently Serving Board */}
        <div className="p-6 rounded-2xl bg-white border border-slate-200/90 shadow-2xs flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-teal-800 mb-2">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping" />
              <span>{t.currentServing}</span>
            </div>
            <div className="text-5xl font-black font-mono text-slate-900 tracking-wider my-3">
              VC-201
            </div>
            <p className="text-sm font-semibold text-slate-600">
              Room 102 · General Medicine & Diabetic Care
            </p>
          </div>
          <div className="mt-6 pt-4 border-t border-slate-100 text-xs font-semibold text-slate-400 flex items-center gap-1.5">
            <Activity className="w-3.5 h-3.5 text-emerald-600" />
            <span>Updated live from Hospital Reception Desk</span>
          </div>
        </div>

        {/* Your Token Card */}
        {searchedToken && (
          <div className="p-6 rounded-2xl bg-teal-800 text-white shadow-md flex flex-col justify-between">
            <div>
              <span className="text-xs font-bold uppercase tracking-wider text-teal-200">
                {t.yourToken}
              </span>
              <div className="text-5xl font-black font-mono text-white tracking-wider my-3">
                {searchedToken}
              </div>
              <div className="flex items-center gap-2 text-base font-bold text-teal-100">
                <Clock className="w-4 h-4 text-amber-300" />
                <span>{t.estimatedWait}:</span>
                <span className="text-amber-300 font-black">~12 - 15 minutes</span>
              </div>
              <p className="text-xs text-teal-100/80 mt-2">
                There are <strong>2 patients</strong> ahead of you for Room 102.
              </p>
            </div>
            <div className="mt-6 pt-4 border-t border-teal-700/60 text-xs text-teal-200 font-medium">
              Please take a seat in the OPD Waiting Lounge (Ground Floor).
            </div>
          </div>
        )}
      </div>

      {/* Safety & Privacy Disclaimer */}
      <div className="p-5 rounded-2xl bg-slate-50 border border-slate-200 max-w-4xl text-xs sm:text-sm text-slate-600 font-medium leading-relaxed flex items-start gap-3">
        <ShieldCheck className="w-5 h-5 text-teal-700 shrink-0 mt-0.5" />
        <div>
          <strong className="text-slate-800">Patient Privacy Guarantee:</strong> {t.queueDisclaimer}
        </div>
      </div>
    </section>
  );
}
