"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, Clock, Globe, ShieldAlert, UserCheck } from "lucide-react";
import { TRANSLATIONS } from "@/lib/i18n";
import { VOICE_LANGUAGES, type VoiceLanguage } from "@/lib/voice";

interface KioskHeaderProps {
  hospitalName: string;
  language: VoiceLanguage;
  onLanguageChange: (lang: VoiceLanguage) => void;
  onEmergencyClick: () => void;
  onHomeClick?: () => void;
}

export function KioskHeader({
  hospitalName,
  language,
  onLanguageChange,
  onEmergencyClick,
  onHomeClick,
}: KioskHeaderProps) {
  const t = TRANSLATIONS[language];
  const [currentTime, setCurrentTime] = useState("");

  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      setCurrentTime(
        now.toLocaleTimeString("en-IN", {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: true,
        }),
      );
    };
    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  return (
    <header className="sticky top-0 z-30 w-full bg-white/95 backdrop-blur-md border-b border-slate-200/90 shadow-2xs px-4 lg:px-8 py-3 transition-all">
      <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-3">
        {/* Left: Brand Identity */}
        <button
          type="button"
          className="flex items-center gap-3.5 cursor-pointer group select-none text-left bg-transparent border-0 p-0 rounded-xl"
          onClick={onHomeClick}
          aria-label="VoiceCare Home"
        >
          <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-800 text-white shadow-md shadow-teal-900/10 group-hover:bg-teal-900 transition-colors">
            <Activity className="w-6 h-6 text-teal-200 stroke-[2.2]" aria-hidden="true" />
          </span>
          <span className="block">
            <span className="flex items-center gap-2">
              <span className="text-xl font-black tracking-tight text-slate-900">
                VoiceCare
              </span>
              <span className="hidden sm:inline-block text-[10px] font-bold tracking-widest uppercase px-2 py-0.5 rounded-full bg-teal-50 text-teal-800 border border-teal-200/70 font-mono">
                Patient Kiosk
              </span>
            </span>
            <span className="block text-xs sm:text-sm font-semibold text-slate-500 line-clamp-1 max-w-[260px] sm:max-w-md">
              {hospitalName}
            </span>
          </span>
        </button>

        {/* Center: Live Clock */}
        <div className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-100 border border-slate-200/80 text-xs font-mono font-semibold text-slate-700">
          <Clock className="w-3.5 h-3.5 text-teal-700" />
          <span>{currentTime || "IST Live"}</span>
        </div>

        {/* Right: Language Selector + Emergency + Staff */}
        <div className="flex items-center gap-2 sm:gap-3 ml-auto">
          {/* Language Switcher */}
          <div className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200" role="group" aria-label={t.langSelector}>
            <Globe className="w-4 h-4 text-slate-400 ml-1.5 mr-1 hidden sm:block" />
            {VOICE_LANGUAGES.map((item) => {
              const active = language === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  lang={item.value}
                  onClick={() => onLanguageChange(item.value)}
                  className={`px-3 py-2 text-xs sm:text-sm font-bold rounded-lg transition-all min-h-[44px] ${
                    active
                      ? "bg-white text-teal-900 shadow-xs border border-slate-200"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                  aria-pressed={active}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          {/* Emergency Action */}
          <button
            type="button"
            onClick={onEmergencyClick}
            className="flex items-center gap-2 px-4 py-2.5 rounded-xl bg-rose-600 text-white font-bold text-sm shadow-md shadow-rose-600/20 hover:bg-rose-700 active:scale-95 transition-all min-h-[48px]"
          >
            <ShieldAlert className="w-4 h-4 text-white stroke-[2.5] animate-pulse" />
            <span className="hidden sm:inline">{t.emergencyButton}</span>
          </button>

          {/* Staff Login Link */}
          <Link
            href="/staff"
            className="flex items-center gap-1.5 px-3 py-2 text-xs font-bold text-slate-600 hover:text-teal-800 rounded-lg hover:bg-slate-100 transition-colors min-h-[44px]"
            title={t.staffPortalLink}
          >
            <UserCheck className="w-4 h-4 text-slate-500" />
            <span className="hidden xl:inline">{t.staffPortalLink}</span>
          </Link>
        </div>
      </div>
    </header>
  );
}
