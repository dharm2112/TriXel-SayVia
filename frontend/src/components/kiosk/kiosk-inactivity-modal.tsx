"use client";

import { useEffect, useState } from "react";
import { TRANSLATIONS } from "@/lib/i18n";
import { type VoiceLanguage } from "@/lib/voice";

interface KioskInactivityModalProps {
  isOpen: boolean;
  language: VoiceLanguage;
  onStayActive: () => void;
  onTimeout: () => void;
  countdownSeconds?: number;
}

export function KioskInactivityModal({
  isOpen,
  language,
  onStayActive,
  onTimeout,
  countdownSeconds = 10,
}: KioskInactivityModalProps) {
  const t = TRANSLATIONS[language];
  const [remaining, setRemaining] = useState(countdownSeconds);

  useEffect(() => {
    if (!isOpen) return;

    const interval = setInterval(() => {
      setRemaining((prev) => {
        if (prev <= 1) {
          clearInterval(interval);
          onTimeout();
          return countdownSeconds;
        }
        return prev - 1;
      });
    }, 1000);

    return () => clearInterval(interval);
  }, [isOpen, countdownSeconds, onTimeout]);

  if (!isOpen) return null;

  const strokeDashoffset = 283 - (283 * remaining) / countdownSeconds;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-md"
      role="dialog"
      aria-modal="true"
      aria-labelledby="inactivity-dialog-title"
    >
      <div className="w-full max-w-md p-8 bg-white rounded-3xl shadow-2xl border border-teal-100 text-center animate-in zoom-in-95 duration-150">
        {/* Circular Progress Ring */}
        <div className="relative w-24 h-24 mx-auto mb-5 flex items-center justify-center">
          <svg className="w-full h-full -rotate-90" viewBox="0 0 100 100">
            <circle
              cx="50"
              cy="50"
              r="45"
              fill="none"
              stroke="#e2e8f0"
              strokeWidth="8"
            />
            <circle
              cx="50"
              cy="50"
              r="45"
              fill="none"
              stroke="#0f766e"
              strokeWidth="8"
              strokeDasharray="283"
              strokeDashoffset={strokeDashoffset}
              strokeLinecap="round"
              className="transition-[stroke-dashoffset] duration-1000 ease-linear"
            />
          </svg>
          <span className="absolute text-3xl font-black font-mono text-teal-900">
            {remaining}
          </span>
        </div>

        <h3 id="inactivity-dialog-title" className="text-2xl font-black text-slate-900 mb-2">
          {t.kioskInactivityWarning} {remaining}s
        </h3>
        <p className="text-sm text-slate-500 mb-6 font-medium">
          Touch the screen anywhere to keep your session open and protect your confidential information.
        </p>

        <button
          onClick={() => {
            setRemaining(countdownSeconds);
            onStayActive();
          }}
          type="button"
          className="w-full py-4 px-6 rounded-2xl bg-teal-800 hover:bg-teal-900 active:scale-[0.99] text-white font-black text-lg shadow-md vc-pressable min-h-[64px]"
        >
          {t.kioskStayActive}
        </button>
      </div>
    </div>
  );
}
