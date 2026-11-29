"use client";

import { useState } from "react";
import { EmptyState } from "./empty-state";

export interface BarChartDatum {
  label: string;
  value: number;
  hint?: string;
}

export interface BarChartProps {
  data: BarChartDatum[];
  ariaLabel: string;
  emptyTitle?: string;
  emptyDescription?: string;
  unitLabel?: string;
}

export function BarChart({
  data,
  ariaLabel,
  emptyTitle = "No chart data available",
  emptyDescription = "Live records will appear here once created in the database.",
  unitLabel = "visits",
}: BarChartProps) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  if (data.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const maxValue = Math.max(...data.map((d) => d.value), 1);

  return (
    <div className="space-y-3" role="region" aria-label={ariaLabel}>
      <div className="space-y-2.5">
        {data.map((item, idx) => {
          const pct = Math.max(2, Math.round((item.value / maxValue) * 100));
          const isActive = activeIndex === idx;
          return (
            <div
              key={item.label}
              tabIndex={0}
              onMouseEnter={() => setActiveIndex(idx)}
              onMouseLeave={() => setActiveIndex(null)}
              onFocus={() => setActiveIndex(idx)}
              onBlur={() => setActiveIndex(null)}
              className="group rounded-[10px] p-1.5 -mx-1.5 transition-[background-color] duration-150 hover:bg-slate-50 focus:bg-slate-50 focus:outline-none"
            >
              <div className="flex items-center justify-between text-xs font-bold mb-1 gap-2">
                <span className="text-slate-800 truncate">{item.label}</span>
                <span className="font-mono tabular-nums text-slate-600 shrink-0">
                  {item.value} {unitLabel}
                  {isActive && item.hint ? ` · ${item.hint}` : ""}
                </span>
              </div>
              <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-[transform,background-color] duration-300 origin-left ${
                    isActive ? "bg-[#093e3a]" : "bg-[#0b4f4a]"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
