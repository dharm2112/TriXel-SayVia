import type { ReactNode } from "react";

export interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className = "",
}: EmptyStateProps) {
  return (
    <div
      className={`rounded-[16px] border border-dashed border-slate-300 bg-[#f8faf9] p-8 text-center flex flex-col items-center justify-center gap-2.5 ${className}`}
    >
      {icon && (
        <div className="w-11 h-11 rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] flex items-center justify-center">
          {icon}
        </div>
      )}
      <h3 className="text-base font-bold text-slate-900">{title}</h3>
      <p className="text-sm text-slate-600 max-w-md leading-relaxed">{description}</p>
      {action && <div className="pt-2">{action}</div>}
    </div>
  );
}
