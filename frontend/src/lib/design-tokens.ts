/**
 * SayVia Design System Tokens
 * Grounded in the Medora clinical palette, high-contrast legibility (en-IN / hi-IN / gu-IN),
 * and GPU-composited motion timing.
 */

export const SAYVIA_TOKENS = {
  colors: {
    canvas: "#EFF2F5",
    surface: "#FFFFFF",
    surfaceSubtle: "#E5EBF1",
    voiceStage: "#0B1628",
    voiceStageElevated: "#13233D",
    textPrimary: "#0B0706",
    textSecondary: "#334155",
    textMuted: "#5C6B7F",
    brandPrimary: "#2A6ACA",
    brandHover: "#2157A8",
    brandSecondary: "#6F8FBF",
    brandMuted: "#AAB8C8",
    brandSubtle: "#E8F0FC",
    brandBorder: "#C2D5F2",
    warmAccent: "#A65F49",
    warmDeep: "#5A3F38",
    success: "#047857",
    successBg: "#ECFDF5",
    warning: "#B45309",
    warningBg: "#FFFBEB",
    danger: "#DC2626",
    dangerBg: "#FEF2F2",
    borderSubtle: "#DCE3EC",
    borderStrong: "#AAB8C8",
  },
  typography: {
    displayFamily: "var(--font-display), 'Manrope', -apple-system, BlinkMacSystemFont, 'Noto Sans', sans-serif",
    bodyFamily:
      "var(--font-body), 'Inter', 'Noto Sans', 'Noto Sans Gujarati', 'Noto Sans Devanagari', system-ui, sans-serif",
    monoFamily: "var(--font-mono), ui-monospace, SFMono-Regular, Menlo, monospace",
  },
  radii: {
    sm: "10px",
    md: "14px",
    lg: "16px",
    hero: "24px",
    pill: "9999px",
  },
  elevation: {
    card: "0 1px 2px rgba(11, 7, 6, 0.04)",
    elevated: "0 16px 36px -12px rgba(11, 22, 40, 0.12), 0 4px 12px -4px rgba(42, 106, 202, 0.08)",
    focus: "0 0 0 3px rgba(42, 106, 202, 0.25)",
  },
  motion: {
    durationFastMs: 150,
    durationNormalMs: 220,
    durationSlowMs: 360,
    easeOutExpo: "cubic-bezier(0.16, 1, 0.3, 1)",
    easeInOut: "cubic-bezier(0.4, 0, 0.2, 1)",
  },
  breakpoints: {
    sm: 640,
    md: 768,
    lg: 1024,
    xl: 1280,
  },
} as const;

export const VOICECARE_TOKENS = SAYVIA_TOKENS;
