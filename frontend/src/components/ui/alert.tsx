import type { ReactNode } from "react";
import { AlertCircle, CheckCircle2, Info, ShieldAlert } from "lucide-react";

export type AlertTone = "info" | "success" | "warning" | "danger";

export interface AlertProps {
  tone?: AlertTone;
  title?: string;
  role?: "alert" | "status" | "note";
  className?: string;
  children: ReactNode;
}

const STYLE_MAP: Record<AlertTone, { box: string; icon: ReactNode }> = {
  info: {
    box: "bg-[#e6f3f1] border-[#b8ded9] text-[#073b37]",
    icon: <Info className="w-4 h-4 shrink-0 text-[#0b4f4a]" aria-hidden="true" />,
  },
  success: {
    box: "bg-emerald-50 border-emerald-200 text-emerald-900",
    icon: <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-700" aria-hidden="true" />,
  },
  warning: {
    box: "bg-amber-50 border-amber-200 text-amber-900",
    icon: <AlertCircle className="w-4 h-4 shrink-0 text-amber-700" aria-hidden="true" />,
  },
  danger: {
    box: "bg-rose-50 border-rose-200 text-rose-900",
    icon: <ShieldAlert className="w-4 h-4 shrink-0 text-rose-700" aria-hidden="true" />,
  },
};

export function Alert({
  tone = "info",
  title,
  role,
  className = "",
  children,
}: AlertProps) {
  const { box, icon } = STYLE_MAP[tone];
  const resolvedRole = role ?? (tone === "danger" || tone === "warning" ? "alert" : "status");
  return (
    <div
      role={resolvedRole}
      className={`flex items-start gap-3 p-3.5 rounded-[12px] border text-sm font-medium ${box} ${className}`}
    >
      <div className="mt-0.5">{icon}</div>
      <div className="min-w-0 flex-1 space-y-0.5">
        {title && <div className="font-bold">{title}</div>}
        <div>{children}</div>
      </div>
    </div>
  );
}
