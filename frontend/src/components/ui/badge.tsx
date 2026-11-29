import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "teal" | "success" | "warning" | "danger" | "dark";

export interface BadgeProps {
  tone?: BadgeTone;
  mono?: boolean;
  className?: string;
  children: ReactNode;
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-slate-100 text-slate-700 border-slate-200",
  teal: "bg-[#e6f3f1] text-[#0b4f4a] border-[#b8ded9]",
  success: "bg-emerald-50 text-emerald-800 border-emerald-200",
  warning: "bg-amber-50 text-amber-800 border-amber-200",
  danger: "bg-rose-50 text-rose-800 border-rose-200",
  dark: "bg-[#0d2927] text-teal-100 border-[#1a4d48]",
};

export function Badge({
  tone = "neutral",
  mono = false,
  className = "",
  children,
}: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-bold leading-none ${
        mono ? "font-mono tabular-nums" : ""
      } ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
