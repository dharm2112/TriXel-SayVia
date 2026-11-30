"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, Clock, Globe, ShieldAlert, UserCheck } from "lucide-react";
import { SayViaEmblem } from "@/components/ui/sayvia-logo";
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
    <header className="sticky top-0 z-30 w-full bg-white/95 backdrop-blur-md border-b border-slate-200 px-4 lg:px-8 py-3">
      <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          className="vc-pressable flex items-center gap-3.5 cursor-pointer group select-none text-left bg-transparent border-0 p-0 rounded-[12px]"
          onClick={onHomeClick}
          aria-label="SayVia Home"
        >
          <span className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#E8F0FC] border border-[#C2D5F2] group-hover:bg-[#DCE8FA] transition-colors">
            <SayViaEmblem className="w-8 h-8" />
          </span>
          <span className="block">
            <span className="flex items-center gap-2">
              <span className="text-xl font-extrabold tracking-tight text-[#0B0706]">
                SayVia
              </span>
              <span className="hidden sm:inline-block text-[11px] font-bold px-2.5 py-0.5 rounded-full bg-[#E8F0FC] text-[#2A6ACA] border border-[#C2D5F2]">
                Patient Kiosk
              </span>
            </span>
            <span className="block text-xs sm:text-sm font-semibold text-slate-600 line-clamp-1 max-w-[260px] sm:max-w-md">
              {hospitalName}
            </span>
          </span>
        </button>

        <div className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-[10px] bg-[#eef2f1] border border-slate-200 text-xs font-mono font-semibold text-slate-700 tabular-nums">
          <Clock className="w-3.5 h-3.5 text-[#0b4f4a]" aria-hidden="true" />
          <span>{currentTime || "IST Live"}</span>
        </div>

        <div className="flex items-center gap-2 sm:gap-3 ml-auto">
          <div
            className="flex items-center bg-[#eef2f1] p-1 rounded-[12px] border border-slate-200"
            role="group"
            aria-label={t.langSelector}
          >
            <Globe className="w-4 h-4 text-slate-500 ml-1.5 mr-1 hidden sm:block" aria-hidden="true" />
            {VOICE_LANGUAGES.map((item) => {
              const active = language === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  lang={item.value}
                  onClick={() => onLanguageChange(item.value)}
                  className={`vc-pressable px-3 py-2 text-xs sm:text-sm font-bold rounded-[10px] min-h-[44px] ${
                    active
                      ? "bg-white text-[#0b4f4a] border border-slate-200"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                  aria-pressed={active}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={onEmergencyClick}
            className="vc-pressable flex items-center gap-2 px-4 py-2.5 rounded-[12px] bg-rose-600 hover:bg-rose-700 text-white font-bold text-sm min-h-[48px]"
          >
            <ShieldAlert className="w-4 h-4 text-white stroke-[2.5]" aria-hidden="true" />
            <span className="hidden sm:inline">{t.emergencyButton}</span>
          </button>

          <Link
            href="/"
            className="vc-pressable flex items-center gap-1.5 px-3 py-2 text-xs font-bold text-slate-700 hover:text-[#2A6ACA] rounded-[10px] hover:bg-[#E8F0FC] min-h-[44px]"
            title="Back to SayVia Home"
          >
            <ArrowLeft className="w-4 h-4 text-slate-500" aria-hidden="true" />
            <span className="hidden lg:inline">SayVia Home</span>
          </Link>

          <Link
            href="/staff"
            className="vc-pressable flex items-center gap-1.5 px-3 py-2 text-xs font-bold text-slate-700 hover:text-[#0b4f4a] rounded-[10px] hover:bg-[#eef2f1] min-h-[44px]"
            title={t.staffPortalLink}
          >
            <UserCheck className="w-4 h-4 text-slate-500" aria-hidden="true" />
            <span className="hidden xl:inline">{t.staffPortalLink}</span>
          </Link>
        </div>
      </div>
    </header>
  );
}
