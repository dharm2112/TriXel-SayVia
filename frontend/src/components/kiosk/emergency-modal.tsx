"use client";

import { useEffect, useRef } from "react";
import { AlertTriangle, MapPin, Phone, ShieldAlert, X } from "lucide-react";
import { TRANSLATIONS } from "@/lib/i18n";
import { animateModalEntrance } from "@/lib/motion";
import { type VoiceLanguage } from "@/lib/voice";

interface EmergencyModalProps {
  isOpen: boolean;
  onClose: () => void;
  language: VoiceLanguage;
}

export function EmergencyModal({ isOpen, onClose, language }: EmergencyModalProps) {
  const t = TRANSLATIONS[language];
  const modalBoxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    if (isOpen) {
      window.addEventListener("keydown", handleKeyDown);
      if (modalBoxRef.current) {
        animateModalEntrance(modalBoxRef.current);
      }
    }
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-md"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="emergency-dialog-title"
    >
      <div
        ref={modalBoxRef}
        className="relative w-full max-w-2xl overflow-hidden rounded-3xl bg-white shadow-2xl border-2 border-rose-500"
      >
        {/* Urgent Header */}
        <div className="bg-rose-700 px-6 py-5 text-white flex items-center justify-between">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-white/20 text-white shrink-0">
              <ShieldAlert className="w-7 h-7 stroke-[2.5] animate-pulse" />
            </div>
            <div>
              <h2 id="emergency-dialog-title" className="text-2xl font-black tracking-tight">
                {t.emergencyTitle}
              </h2>
              <p className="text-rose-100 text-xs sm:text-sm font-medium">{t.emergencySubtitle}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-full bg-white/20 p-2.5 text-white hover:bg-white/30 transition-colors"
            aria-label={t.emergencyClose}
          >
            <X className="w-6 h-6 stroke-[2.5]" />
          </button>
        </div>

        {/* Content Body */}
        <div className="p-6 md:p-8 space-y-6">
          <div className="flex items-start gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-rose-950 font-bold text-base sm:text-lg leading-relaxed">
            <AlertTriangle className="w-6 h-6 text-rose-600 shrink-0 mt-0.5" />
            <span>{t.emergencyInstructions}</span>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <a
              href="tel:112"
              className="flex items-center justify-center gap-3 p-5 rounded-2xl bg-rose-700 text-white font-black text-xl shadow-lg hover:bg-rose-800 active:scale-[0.98] transition-all min-h-[72px]"
            >
              <Phone className="w-6 h-6 animate-bounce" />
              <span>{t.emergencyCall}</span>
            </a>

            <div className="p-4 rounded-2xl border border-slate-200 bg-slate-50 flex flex-col justify-center">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
                Hospital Internal Desk
              </span>
              <span className="text-base sm:text-lg font-bold text-slate-900 mt-1">{t.emergencyDesk}</span>
            </div>
          </div>

          {/* Physical Red Wayfinding Strip guidance */}
          <div className="p-5 rounded-2xl border border-amber-200 bg-amber-50/70 space-y-2">
            <div className="flex items-center gap-2 text-amber-900 font-bold text-sm uppercase tracking-wide">
              <MapPin className="w-4 h-4 text-amber-700" />
              <span>Immediate Physical Location & Wayfinding</span>
            </div>
            <p className="text-slate-900 font-bold text-base">{t.emergencyLocation}</p>
            <p className="text-xs text-amber-900/80 font-medium pt-1">
              Follow the <strong className="text-rose-700 underline font-black">RED FLOOR STRIP</strong> directly from this kiosk corridor straight into the Trauma Bay.
            </p>
          </div>

          <button
            onClick={onClose}
            type="button"
            className="w-full py-4 px-6 rounded-2xl border-2 border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-bold text-base transition-colors min-h-[56px]"
          >
            {t.emergencyClose}
          </button>
        </div>
      </div>
    </div>
  );
}
