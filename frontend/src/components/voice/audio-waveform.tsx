"use client";

import { useEffect, useState } from "react";

interface AudioWaveformProps {
  active: boolean;
  color?: string;
  barCount?: number;
}

export function AudioWaveform({
  active,
  color = "#0f766e",
  barCount = 18,
}: AudioWaveformProps) {
  const [heights, setHeights] = useState<number[]>(() =>
    Array.from({ length: barCount }, () => 8),
  );

  useEffect(() => {
    if (!active) return;

    const interval = setInterval(() => {
      setHeights(
        Array.from({ length: barCount }, (_, i) => {
          const middleBias = Math.sin((i / barCount) * Math.PI);
          return Math.max(8, Math.floor(middleBias * (Math.random() * 38 + 14)));
        }),
      );
    }, 90);

    return () => clearInterval(interval);
  }, [active, barCount]);

  const displayHeights = active ? heights : Array.from({ length: barCount }, () => 8);

  return (
    <div
      className="flex items-center justify-center gap-1.5 h-12 py-1 px-3"
      aria-hidden="true"
    >
      {displayHeights.map((h, i) => (
        <span
          key={i}
          className="w-1 rounded-full transition-all duration-100 ease-out"
          style={{
            height: `${h}px`,
            backgroundColor: color,
            opacity: active ? 0.9 : 0.35,
          }}
        />
      ))}
    </div>
  );
}
