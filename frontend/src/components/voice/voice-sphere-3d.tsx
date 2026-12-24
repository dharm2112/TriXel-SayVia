"use client";

import { type KeyboardEvent, useEffect, useRef, useState, useSyncExternalStore } from "react";

export type AssistantVisualState =
  | "idle"
  | "awaiting_permission"
  | "mic_activated"
  | "listening"
  | "recognizing"
  | "processing"
  | "ai_responding"
  | "responding"
  | "speaking"
  | "interrupted"
  | "muted"
  | "offline"
  | "permission_denied"
  | "error"
  | "completed";

interface VoiceSphere3DProps {
  state: AssistantVisualState;
  size?: number;
  className?: string;
  onClick?: () => void;
  ariaLabel?: string;
  ariaPressed?: boolean;
  analyser?: AnalyserNode | null;
  paused?: boolean;
}

/** Triggers voice sphere click action on Enter or Space without scrolling the page. */
export function handleVoiceSphereKeyDown(
  event: Pick<KeyboardEvent<HTMLElement>, "key" | "preventDefault">,
  onClick?: () => void,
): void {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    onClick?.();
  }
}

const STATE_LABELS: Record<AssistantVisualState, string> = {
  idle: "STANDBY",
  awaiting_permission: "ALLOW MIC",
  mic_activated: "MIC READY",
  listening: "LISTENING",
  recognizing: "RECOGNIZING",
  processing: "PROCESSING",
  ai_responding: "RESPONDING",
  responding: "RESPONDING",
  speaking: "SPEAKING",
  interrupted: "PAUSED",
  muted: "MUTED",
  offline: "OFFLINE",
  permission_denied: "MIC BLOCKED",
  error: "ATTENTION",
  completed: "CONFIRMED",
};

const STATE_INTENSITY: Record<AssistantVisualState, number> = {
  idle: 0.1,
  awaiting_permission: 0.08,
  mic_activated: 0.14,
  listening: 0.22,
  recognizing: 0.24,
  processing: 0.13,
  ai_responding: 0.16,
  responding: 0.16,
  speaking: 0.2,
  interrupted: 0.06,
  muted: 0.05,
  offline: 0.04,
  permission_denied: 0.06,
  error: 0.09,
  completed: 0.12,
};

export function VoiceSphere3D({
  state,
  size = 320,
  className = "",
  onClick,
  ariaLabel,
  ariaPressed,
  analyser = null,
  paused = false,
}: VoiceSphere3DProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const analyserRef = useRef<AnalyserNode | null>(analyser);
  useEffect(() => {
    analyserRef.current = analyser;
  }, [analyser]);

  const [canvasSupported, setCanvasSupported] = useState(true);
  const reducedMotion = useSyncExternalStore(
    (onStoreChange) => {
      if (typeof window === "undefined") return () => {};
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      mq.addEventListener("change", onStoreChange);
      return () => mq.removeEventListener("change", onStoreChange);
    },
    () => (typeof window !== "undefined" ? window.matchMedia("(prefers-reduced-motion: reduce)").matches : false),
    () =>
      typeof process !== "undefined" && process.env.VITEST && typeof window !== "undefined"
        ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
        : false,
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || reducedMotion || paused) return;

    const ctx = canvas.getContext("2d");
    if (!ctx) {
      const id = requestAnimationFrame(() => setCanvasSupported(false));
      return () => cancelAnimationFrame(id);
    }

    let isVisible = true;
    let isPageHidden = typeof document !== "undefined" ? document.hidden : false;
    let frameId = 0;
    let last = 0;
    let t = 0;
    let tilt = 0;
    let targetTilt = 0;
    let smoothedAmp = 0;
    let freqBuffer: Uint8Array<ArrayBuffer> | null = null;
    const tau = Math.PI * 2;

    const dpr = Math.min(1.6, typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1);
    canvas.width = size * dpr;
    canvas.height = size * dpr;

    const isErrorState = state === "error" || state === "permission_denied" || state === "offline";
    const baseHue = isErrorState ? 345 : state === "completed" ? 160 : 178;

    const paint = () => {
      const w = canvas.width;
      const h = canvas.height;
      const r = Math.min(w, h) * 0.365;
      ctx.clearRect(0, 0, w, h);
      ctx.save();
      ctx.translate(w / 2, h / 2);
      ctx.rotate(-0.42 + tilt);
      ctx.globalCompositeOperation = "lighter";

      const glow = ctx.createRadialGradient(0, 0, 0, 0, 0, r * 1.3);
      if (isErrorState) {
        glow.addColorStop(0, "rgba(69,10,20,0.18)");
        glow.addColorStop(0.68, "rgba(225,29,72,0.28)");
        glow.addColorStop(1, "rgba(225,29,72,0)");
      } else {
        glow.addColorStop(0, "rgba(7,24,56,0.15)");
        glow.addColorStop(0.68, "rgba(20,89,239,0.27)");
        glow.addColorStop(0.8, "rgba(55,140,255,0.26)");
        glow.addColorStop(1, "rgba(5,58,255,0)");
      }
      ctx.fillStyle = glow;
      ctx.fillRect(-2 * r, -2 * r, 4 * r, 4 * r);

      const intensity = STATE_INTENSITY[state] + smoothedAmp * 0.22;
      const rings = 96;
      const segs = 128;
      for (let i = 1; i < rings; i++) {
        const a = (Math.PI * i) / rings;
        const s = Math.sin(a);
        const c = Math.cos(a);
        ctx.beginPath();
        for (let j = 0; j <= segs; j++) {
          const b = (tau * j) / segs;
          const z = s * Math.sin(b);
          const x = s * Math.cos(b);
          const ripple =
            intensity * Math.sin(3 * b + 5 * a + t) * s * s +
            0.045 * Math.cos(6 * a - t);
          const y = c + ripple + 0.19 * Math.sin(x * 3 + t * 0.65) * s * s;
          const scale = r * (1 + 0.1 * z + 0.055 * Math.cos(3 * a + t));
          ctx.lineTo(x * scale, (y * 0.93 + z * 0.368) * scale);
        }
        const hue = baseHue + (75 * i) / rings + 12 * Math.sin(a * 7 + t);
        const alpha = 0.24 + 0.28 * Math.pow(Math.cos(5 * a + t * 0.7), 6);
        ctx.strokeStyle = `hsla(${hue}, 98%, 64%, ${alpha})`;
        ctx.lineWidth = Math.max(0.85, r * 0.0044);
        ctx.stroke();
      }
      ctx.restore();
    };

    const loop = (now: number) => {
      frameId = 0;
      if (!isVisible || isPageHidden) return;
      if (now - last >= 32) {
        const activeAnalyser = analyserRef.current;
        let rawAmp = 0;
        if (activeAnalyser) {
          if (!freqBuffer || freqBuffer.length !== activeAnalyser.frequencyBinCount) {
            freqBuffer = new Uint8Array(new ArrayBuffer(activeAnalyser.frequencyBinCount));
          }
          activeAnalyser.getByteFrequencyData(freqBuffer);
          let sum = 0;
          for (let i = 0; i < freqBuffer.length; i++) sum += freqBuffer[i];
          rawAmp = sum / (freqBuffer.length * 255);
        }
        smoothedAmp = smoothedAmp * 0.78 + rawAmp * 0.22;

        const speed = state === "listening" || state === "speaking" ? 0.002 : 0.00072;
        t += Math.min(50, now - last) * speed;
        last = now;
        tilt += (targetTilt - tilt) * 0.12;
        paint();
      }
      frameId = requestAnimationFrame(loop);
    };

    const sync = () => {
      cancelAnimationFrame(frameId);
      if (isVisible && !isPageHidden) {
        frameId = requestAnimationFrame(loop);
      }
    };

    const handleVisibility = () => {
      isPageHidden = document.hidden;
      sync();
    };
    const handlePointerMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width > 0) {
        targetTilt = ((e.clientX - rect.left) / rect.width - 0.5) * 0.55;
      }
    };
    const handlePointerLeave = () => {
      targetTilt = 0;
    };

    let observer: IntersectionObserver | null = null;
    if (typeof IntersectionObserver !== "undefined") {
      observer = new IntersectionObserver(
        (entries) => {
          isVisible = entries.some((entry) => entry.isIntersecting);
          sync();
        },
        { threshold: 0.05 },
      );
      observer.observe(canvas);
    }

    document.addEventListener("visibilitychange", handleVisibility);
    canvas.addEventListener("pointermove", handlePointerMove);
    canvas.addEventListener("pointerleave", handlePointerLeave);
    paint();
    sync();

    return () => {
      cancelAnimationFrame(frameId);
      observer?.disconnect();
      document.removeEventListener("visibilitychange", handleVisibility);
      canvas.removeEventListener("pointermove", handlePointerMove);
      canvas.removeEventListener("pointerleave", handlePointerLeave);
    };
  }, [state, size, reducedMotion, paused]);

  const accessibleName = ariaLabel ?? `Voice Assistant Status: ${state}`;

  if (!canvasSupported || reducedMotion || paused) {
    const pulseColors: Record<AssistantVisualState, string> = {
      idle: "bg-[#09172d] border-2 border-[#77efd7]/45",
      awaiting_permission: "bg-[#0d2240] border-2 border-[#2a6aca]/75",
      mic_activated: "bg-[#0b2740] border-2 border-[#77efd7]/80",
      listening: "bg-[#0c2d48] border-2 border-[#77efd7]",
      recognizing: "bg-[#0c2d48] border-2 border-[#77efd7]",
      processing: "bg-[#13233d] border-2 border-indigo-400/80",
      ai_responding: "bg-[#0c2e3d] border-2 border-sky-400/80",
      responding: "bg-[#0c2e3d] border-2 border-sky-400/80",
      speaking: "bg-[#0c2d48] border-2 border-[#77efd7]",
      interrupted: "bg-[#09172d] border-2 border-amber-400/75",
      muted: "bg-[#09172d] border-2 border-slate-500/65",
      offline: "bg-slate-900 border-2 border-slate-500",
      permission_denied: "bg-rose-950 border-2 border-rose-400",
      error: "bg-rose-950 border-2 border-rose-400",
      completed: "bg-emerald-950 border-2 border-emerald-400",
    };

    return (
      <div
        className={`voice-sphere-fallback relative flex items-center justify-center cursor-pointer rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-[#77efd7] ${className}`}
        style={{ width: size, height: size }}
        onClick={onClick}
        onKeyDown={(e) => handleVoiceSphereKeyDown(e, onClick)}
        role="button"
        tabIndex={0}
        aria-label={accessibleName}
        aria-pressed={ariaPressed}
      >
        <div
          className={`w-40 h-40 rounded-full transition-[background-color,border-color] duration-200 flex items-center justify-center ${pulseColors[state]}`}
        >
          <div className="w-28 h-28 rounded-full bg-[#09172d]/90 border border-white/20 flex items-center justify-center">
            <div className="space-y-1 text-center">
              <span className="block text-[10px] font-bold tracking-widest text-[#77efd7] font-mono">
                SayVia
              </span>
              <span className="block text-xs font-extrabold text-white tracking-wider">
                {STATE_LABELS[state]}
              </span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`voice-sphere-wrapper relative flex flex-col items-center justify-center select-none rounded-full focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-[#77efd7] ${className}`}
      onClick={onClick}
      onKeyDown={(e) => handleVoiceSphereKeyDown(e, onClick)}
      role="button"
      tabIndex={0}
      aria-label={accessibleName}
      aria-pressed={ariaPressed}
    >
      <div className="absolute top-2 text-center pointer-events-none z-10 space-y-0.5">
        <span className="text-[10px] font-bold tracking-[0.2em] text-[#77efd7]/90 font-mono block">
          SAYVIA ASSISTANT
        </span>
        <span className="text-xs font-extrabold tracking-widest text-white block">
          {STATE_LABELS[state]}
        </span>
      </div>

      <canvas
        ref={canvasRef}
        className="voice-sphere-3d relative cursor-pointer block"
        style={{ width: size, height: size }}
      />
    </div>
  );
}
