"use client";

import type { ReactNode } from "react";
import { CheckCircle2, Circle, Clock } from "lucide-react";

export interface TimelineItem {
  id: string;
  title: string;
  timestamp?: string;
  description?: string;
  status?: "completed" | "active" | "pending";
  meta?: ReactNode;
}

export function Timeline({ items }: { items: TimelineItem[] }) {
  return (
    <ol className="relative space-y-3 border-l border-[#dce4ee] pl-5">
      {items.map((item) => {
        const isDone = item.status === "completed";
        const isActive = item.status === "active";
        return (
          <li key={item.id} className="relative">
            <span
              className={`absolute -left-[27px] top-0.5 flex h-4 w-4 items-center justify-center rounded-full bg-white ${
                isDone
                  ? "text-[#0f766e]"
                  : isActive
                  ? "text-[#2157a8]"
                  : "text-slate-400"
              }`}
              aria-hidden="true"
            >
              {isDone ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : isActive ? (
                <Clock className="h-3.5 w-3.5" />
              ) : (
                <Circle className="h-3 w-3" />
              )}
            </span>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-xs font-semibold text-[#101e32]">{item.title}</p>
              {item.timestamp && (
                <span className="text-[11px] text-[#526175] tabular-nums">{item.timestamp}</span>
              )}
            </div>
            {item.description && (
              <p className="mt-0.5 text-xs text-[#526175]">{item.description}</p>
            )}
            {item.meta && <div className="mt-1">{item.meta}</div>}
          </li>
        );
      })}
    </ol>
  );
}
