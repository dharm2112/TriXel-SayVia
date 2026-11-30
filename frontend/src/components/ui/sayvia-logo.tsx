import React from "react";

interface SayViaLogoProps {
  variant?: "dark" | "light";
  showSubtitle?: boolean;
  subtitle?: string;
  size?: "sm" | "md";
}

/**
 * SayVia Emblem: Rounded medical cross with concentric acoustic wave arcs
 * matching the uploaded SayVia brand mark.
 */
export function SayViaEmblem({ className = "w-9 h-9" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      {/* Inner rounded cross */}
      <path
        d="M27 17C27 14.2386 29.2386 12 32 12C34.7614 12 37 14.2386 37 17V22C37 24.7614 39.2386 27 42 27H47C49.7614 27 52 29.2386 52 32C52 34.7614 49.7614 37 47 37H42C39.2386 37 37 39.2386 37 42V47C37 49.7614 34.7614 52 32 52C29.2386 52 27 49.7614 27 47V42C27 39.2386 24.7614 37 22 37H17C14.2386 37 12 34.7614 12 32C12 29.2386 14.2386 27 17 27H22C24.7614 27 27 24.7614 27 22V17Z"
        stroke="#2A6ACA"
        strokeWidth="3.2"
        strokeLinejoin="round"
      />
      {/* Middle concentric acoustic cross outline */}
      <path
        d="M22.5 16C22.5 10.7533 26.7533 6.5 32 6.5C37.2467 6.5 41.5 10.7533 41.5 16V18.5C41.5 20.7091 43.2909 22.5 45.5 22.5H48C53.2467 22.5 57.5 26.7533 57.5 32C57.5 37.2467 53.2467 41.5 48 41.5H45.5C43.2909 41.5 41.5 43.2909 41.5 45.5V48C41.5 53.2467 37.2467 57.5 32 57.5C26.7533 57.5 22.5 53.2467 22.5 48V45.5C22.5 43.2909 20.7091 41.5 18.5 41.5H16C10.7533 41.5 6.5 37.2467 6.5 32C6.5 26.7533 10.7533 22.5 16 22.5H18.5C20.7091 22.5 22.5 20.7091 22.5 18.5V16Z"
        stroke="#6F8FBF"
        strokeWidth="2.8"
        strokeLinejoin="round"
      />
      {/* Outer 4 acoustic wave arcs */}
      <path d="M24 3.5C29.2 1.2 34.8 1.2 40 3.5" stroke="#2A6ACA" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M24 60.5C29.2 62.8 34.8 62.8 40 60.5" stroke="#2A6ACA" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M3.5 24C1.2 29.2 1.2 34.8 3.5 40" stroke="#2A6ACA" strokeWidth="3.2" strokeLinecap="round" />
      <path d="M60.5 24C62.8 29.2 62.8 34.8 60.5 40" stroke="#2A6ACA" strokeWidth="3.2" strokeLinecap="round" />
    </svg>
  );
}

export function SayViaLogo({
  variant = "dark",
  showSubtitle = false,
  subtitle = "CONNECTED CARE",
  size = "md",
}: SayViaLogoProps) {
  const textColor = variant === "light" ? "text-white" : "text-[#0B0706]";
  const subColor = variant === "light" ? "text-white/75" : "text-[#5C6B7F]";
  const emblemSize = size === "sm" ? "h-9 w-9" : "h-10 w-10";

  return (
    <span className="inline-flex items-center gap-2.5 select-none">
      <SayViaEmblem className={emblemSize} />
      <span className="flex flex-col leading-none">
        <span
          className={`font-[family-name:var(--font-display)] font-bold tracking-[-0.025em] ${
            size === "sm" ? "text-lg" : "text-[1.3rem]"
          } ${textColor}`}
        >
          SayVia
        </span>
        {showSubtitle ? (
          <span
            className={`mt-0.5 text-[10px] font-semibold tracking-[0.14em] uppercase ${subColor}`}
          >
            {subtitle}
          </span>
        ) : null}
      </span>
    </span>
  );
}
