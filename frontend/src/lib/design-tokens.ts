/**
 * VoiceCare Design System Tokens
 * Grounded in clinical clarity, high-contrast legibility (en-IN / hi-IN / gu-IN),
 * and GPU-composited motion timing.
 */

export const VOICECARE_TOKENS = {
  colors: {
    canvas: "#f5f7f6",
    surface: "#ffffff",
    surfaceSubtle: "#eef2f1",
    voiceStage: "#071a19",
    voiceStageElevated: "#0d2927",
    textPrimary: "#0f172a",
    textSecondary: "#334155",
    textMuted: "#64748b",
    brandPrimary: "#0b4f4a",
    brandHover: "#093e3a",
    brandSubtle: "#e6f3f1",
    brandBorder: "#99d5cf",
    success: "#047857",
    successBg: "#ecfdf5",
    warning: "#b45309",
    warningBg: "#fffbeb",
    danger: "#dc2626",
    dangerBg: "#fef2f2",
    borderSubtle: "#e2e8f0",
    borderStrong: "#cbd5e1",
  },
  typography: {
    displayFamily: "var(--font-display), -apple-system, BlinkMacSystemFont, 'Noto Sans', sans-serif",
    bodyFamily:
      "var(--font-display), 'Noto Sans', 'Noto Sans Gujarati', 'Noto Sans Devanagari', system-ui, sans-serif",
    monoFamily: "var(--font-mono), ui-monospace, SFMono-Regular, Menlo, monospace",
  },
  radii: {
    sm: "10px",
    md: "14px",
    lg: "16px",
    pill: "9999px",
  },
  elevation: {
    card: "0 1px 2px rgba(15, 23, 42, 0.04)",
    elevated: "0 12px 28px -8px rgba(15, 23, 42, 0.08), 0 4px 10px -4px rgba(15, 23, 42, 0.04)",
    focus: "0 0 0 3px rgba(11, 79, 74, 0.22)",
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
