import type { HTMLAttributes, ReactNode } from "react";

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: "default" | "subtle" | "elevated" | "voice-stage";
  padding?: "none" | "sm" | "md" | "lg";
  children: ReactNode;
}

const VARIANT_CLASSES: Record<NonNullable<CardProps["variant"]>, string> = {
  default: "bg-white border border-slate-200 rounded-[16px]",
  subtle: "bg-[#eef2f1] border border-slate-200/80 rounded-[16px]",
  elevated:
    "bg-white border border-slate-200 rounded-[16px] shadow-[0_12px_28px_-8px_rgba(15,23,42,0.08)]",
  "voice-stage":
    "bg-[#071a19] text-white border border-[#14433f] rounded-[20px]",
};

const PADDING_CLASSES: Record<NonNullable<CardProps["padding"]>, string> = {
  none: "",
  sm: "p-4",
  md: "p-6",
  lg: "p-6 sm:p-8",
};

export function Card({
  variant = "default",
  padding = "md",
  className = "",
  children,
  ...props
}: CardProps) {
  return (
    <div
      className={`${VARIANT_CLASSES[variant]} ${PADDING_CLASSES[padding]} ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
