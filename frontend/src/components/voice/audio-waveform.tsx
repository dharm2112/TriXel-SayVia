"use client";

import { useEffect, useRef } from "react";

interface AudioWaveformProps {
  active: boolean;
  mediaStream?: MediaStream | null;
  audioElement?: HTMLAudioElement | null;
  color?: string;
  barCount?: number;
}

const CONNECTED_AUDIO_ELEMENTS = new WeakMap<HTMLAudioElement, MediaElementAudioSourceNode>();

/**
 * Real-audio GPU-composited waveform using Web Audio API AnalyserNode.
 * Never fabricates audio levels with Math.random(); falls back to a calm
 * deterministic resting level when no live stream/audio element is attached
 * or when prefers-reduced-motion is enabled.
 */
export function AudioWaveform({
  active,
  mediaStream = null,
  audioElement = null,
  color = "#2dd4bf",
  barCount = 20,
}: AudioWaveformProps) {
  const barRefs = useRef<(HTMLSpanElement | null)[]>([]);

  useEffect(() => {
    const resetBars = (scale: number) => {
      for (let i = 0; i < barCount; i++) {
        const el = barRefs.current[i];
        if (el) {
          el.style.transform = `scaleY(${scale})`;
        }
      }
    };

    if (!active || typeof window === "undefined") {
      resetBars(0.22);
      return;
    }

    const reducedMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reducedMotion) {
      resetBars(0.45);
      return;
    }

    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;

    if (!AudioCtx || (!mediaStream && !audioElement)) {
      resetBars(0.45);
      return;
    }

    let ctx: AudioContext | null = null;
    let rafId = 0;

    try {
      ctx = new AudioCtx();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      analyser.smoothingTimeConstant = 0.78;

      if (mediaStream) {
        const src = ctx.createMediaStreamSource(mediaStream);
        src.connect(analyser);
      } else if (audioElement) {
        let mediaSource = CONNECTED_AUDIO_ELEMENTS.get(audioElement);
        if (!mediaSource) {
          mediaSource = ctx.createMediaElementSource(audioElement);
          CONNECTED_AUDIO_ELEMENTS.set(audioElement, mediaSource);
        }
        mediaSource.connect(analyser);
        analyser.connect(ctx.destination);
      }

      const bins = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        analyser.getByteFrequencyData(bins);
        for (let i = 0; i < barCount; i++) {
          const el = barRefs.current[i];
          if (!el) continue;
          const binIdx = Math.min(bins.length - 1, Math.floor((i / barCount) * bins.length));
          const normalized = (bins[binIdx] ?? 0) / 255;
          const scale = Math.max(0.22, Math.min(1, 0.22 + normalized * 0.78));
          el.style.transform = `scaleY(${scale.toFixed(3)})`;
        }
        rafId = window.requestAnimationFrame(tick);
      };
      rafId = window.requestAnimationFrame(tick);
    } catch {
      resetBars(0.45);
    }

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      if (ctx && ctx.state !== "closed") {
        void ctx.close().catch(() => undefined);
      }
    };
  }, [active, mediaStream, audioElement, barCount]);

  return (
    <div
      className="flex items-center justify-center gap-1.5 h-12 py-1 px-3"
      aria-hidden="true"
    >
      {Array.from({ length: barCount }).map((_, i) => (
        <span
          key={i}
          ref={(el) => {
            barRefs.current[i] = el;
          }}
          className="w-1 h-9 rounded-full origin-center transition-transform duration-100 ease-out"
          style={{
            transform: "scaleY(0.22)",
            backgroundColor: color,
            opacity: active ? 0.92 : 0.35,
          }}
        />
      ))}
    </div>
  );
}
