"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "outline";
export type ButtonSize = "sm" | "md" | "lg" | "kiosk";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  children: ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-[#0b4f4a] hover:bg-[#093e3a] text-white border border-transparent",
  secondary:
    "bg-[#e6f3f1] hover:bg-[#d5ebe7] text-[#0b4f4a] border border-[#b8ded9]",
  outline:
    "bg-white hover:bg-slate-50 text-slate-800 border border-slate-300",
  ghost:
    "bg-transparent hover:bg-slate-100 text-slate-700 border border-transparent",
  danger:
    "bg-rose-600 hover:bg-rose-700 text-white border border-transparent",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "px-3 py-2 text-xs rounded-[10px] min-h-[36px]",
  md: "px-4 py-2.5 text-sm rounded-[12px] min-h-[44px]",
  lg: "px-5 py-3 text-base rounded-[14px] min-h-[48px]",
  kiosk: "px-6 py-4 text-base rounded-[14px] min-h-[56px]",
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  disabled,
  className = "",
  type = "button",
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={`vc-pressable inline-flex items-center justify-center gap-2 font-bold disabled:opacity-55 disabled:pointer-events-none select-none cursor-pointer ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
