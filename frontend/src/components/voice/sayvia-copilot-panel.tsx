"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Mic,
  MicOff,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";

import {
  VoiceSphere3D,
  type AssistantVisualState,
} from "@/components/voice/voice-sphere-3d";
import type { VoiceLanguage } from "@/lib/voice";
import {
  fetchVoiceCapabilities,
  sendCopilotTurn,
  synthesizeVoiceAudio,
  VoiceApiError,
  type CopilotCard,
  type CopilotRoleContext,
  type VoiceCapabilities,
} from "@/lib/voice-api";

export interface CopilotTurnEntry {
  id: string;
  role: "user" | "assistant";
  text: string;
  intent?: string;
  domain?: string;
  cards?: CopilotCard[];
  latencyMs?: number;
}

interface SayviaCopilotPanelProps {
  roleContext: CopilotRoleContext;
  hospitalId?: string | null;
  trackingSessionToken?: string | null;
  title?: string;
  subtitle?: string;
  suggestedPrompts?: string[];
  compact?: boolean;
  defaultLanguage?: VoiceLanguage;
}

const DEFAULT_PROMPTS: Record<CopilotRoleContext, string[]> = {
  public: [
    "Which doctors are available tomorrow?",
    "Book an appointment with a cardiologist",
    "What are the hospital visiting hours?",
  ],
  patient: [
    "What is my queue token status?",
    "Is my lab report ready?",
    "What is my pending bill balance?",
  ],
  receptionist: [
    "Which doctors are available tomorrow?",
    "Show cardiology morning slots",
  ],
  doctor: [
    "Summarize released lab reports",
    "Which doctors are available tomorrow?",
  ],
  pharmacist: [
    "How many pharmacy orders are pending?",
  ],
  inventory: [
    "Show low stock and expiring batches",
  ],
  laboratory: [
    "Show pending laboratory orders",
  ],
  billing: [
    "Summarize today's billing collections",
  ],
  admin: [
    "Which department has the longest wait time?",
    "Which doctors are available tomorrow?",
    "Give me today's live hospital summary",
  ],
};

export function SayviaCopilotPanel({
  roleContext,
  hospitalId = null,
  trackingSessionToken = null,
  title = "SAYVIA AI Copilot",
  subtitle = "Multilingual voice & text assistant grounded in live hospital records",
  suggestedPrompts,
  compact = false,
  defaultLanguage = "en-IN",
}: SayviaCopilotPanelProps) {
  const [language, setLanguage] = useState<VoiceLanguage>(defaultLanguage);
  const [input, setInput] = useState("");
  const [entries, setEntries] = useState<CopilotTurnEntry[]>([]);
  const [visualState, setVisualState] = useState<AssistantVisualState>("idle");
  const [copilotContext, setCopilotContext] = useState<Record<string, unknown>>({});
  const [capabilities, setCapabilities] = useState<VoiceCapabilities | null>(null);
  const [selectedVoice, setSelectedVoice] = useState<string>("anushka");
  const [speechSpeed, setSpeechSpeed] = useState<number>(1.0);
  const [muted, setMuted] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    let active = true;
    void fetchVoiceCapabilities().then((caps) => {
      if (active && caps) {
        setCapabilities(caps);
      }
    });
    return () => {
      active = false;
    };
  }, []);

  const stopPlayback = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setVisualState((prev) => (prev === "speaking" ? "idle" : prev));
  }, []);

  useEffect(() => {
    abortControllerRef.current?.abort();
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    const id = requestAnimationFrame(() => {
      setEntries([]);
      setCopilotContext({});
      setErrorMessage(null);
      setVisualState("idle");
    });
    return () => cancelAnimationFrame(id);
  }, [hospitalId, roleContext, trackingSessionToken]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      stopPlayback();
    };
  }, [stopPlayback]);

  const speakText = useCallback(
    async (text: string, lang: VoiceLanguage) => {
      if (muted || !text.trim()) return;
      stopPlayback();
      try {
        setVisualState("speaking");
        const blob = await synthesizeVoiceAudio({ text, language: lang });
        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        audio.playbackRate = speechSpeed;
        audioRef.current = audio;
        audio.onended = () => {
          stopPlayback();
          setVisualState("idle");
        };
        audio.onerror = () => {
          stopPlayback();
          setVisualState("idle");
        };
        await audio.play();
      } catch {
        setVisualState("idle");
      }
    },
    [muted, speechSpeed, stopPlayback],
  );

  const handleSubmit = useCallback(
    async (rawText?: string) => {
      const text = (rawText ?? input).trim();
      if (!text) return;

      // Barge-in: interrupt any active speech or in-flight request
      stopPlayback();
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      setErrorMessage(null);
      setInput("");
      const userEntry: CopilotTurnEntry = {
        id: `u-${Date.now()}`,
        role: "user",
        text,
      };
      setEntries((prev) => [...prev, userEntry]);
      setVisualState("processing");

      try {
        const result = await sendCopilotTurn({
          transcript: text,
          language,
          roleContext,
          hospitalId,
          trackingSessionToken,
          copilotContext,
          signal: controller.signal,
        });

        setCopilotContext(result.copilot_context ?? {});
        const assistantEntry: CopilotTurnEntry = {
          id: `a-${Date.now()}`,
          role: "assistant",
          text: result.response_text,
          intent: result.decision?.intent,
          domain: result.decision?.domain,
          cards: result.cards ?? [],
          latencyMs: result.latency_ms,
        };
        setEntries((prev) => [...prev, assistantEntry]);
        setVisualState(
          result.decision?.response_type === "emergency" ? "error" : "ai_responding",
        );

        if (!muted) {
          await speakText(result.response_text, result.decision?.language ?? language);
        } else {
          setTimeout(() => setVisualState("idle"), 900);
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const msg =
          err instanceof VoiceApiError
            ? err.message
            : "Unable to complete your request right now.";
        setErrorMessage(msg);
        setVisualState("error");
      }
    },
    [
      copilotContext,
      hospitalId,
      input,
      language,
      muted,
      roleContext,
      speakText,
      stopPlayback,
      trackingSessionToken,
    ],
  );

  const lastAssistantText =
    [...entries].reverse().find((e) => e.role === "assistant")?.text ?? "";

  const prompts = suggestedPrompts ?? DEFAULT_PROMPTS[roleContext] ?? DEFAULT_PROMPTS.public;
  const activeVoices =
    capabilities?.languages.find((l) => l.code === language)?.voices ?? [
      "anushka",
      "abhilash",
    ];

  return (
    <section
      aria-label={title}
      className="rounded-2xl border border-slate-200/80 bg-white/95 shadow-sm backdrop-blur-sm overflow-hidden"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 bg-gradient-to-r from-[#0d3b38] to-[#0f524d] px-4 py-3 text-white">
        <div className="flex items-center gap-2.5">
          <Sparkles className="h-4 w-4 text-teal-300" aria-hidden="true" />
          <div>
            <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
            <p className="text-xs text-teal-100/85">{subtitle}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor={`copilot-lang-${roleContext}`}>
            Assistant Language
          </label>
          <select
            id={`copilot-lang-${roleContext}`}
            value={language}
            onChange={(e) => setLanguage(e.target.value as VoiceLanguage)}
            className="rounded-lg border border-white/20 bg-white/10 px-2.5 py-1 text-xs font-medium text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300"
          >
            <option value="en-IN" className="text-slate-900">
              English
            </option>
            <option value="hi-IN" className="text-slate-900">
              हिन्दी
            </option>
            <option value="gu-IN" className="text-slate-900">
              ગુજરાતી
            </option>
          </select>

          <label className="sr-only" htmlFor={`copilot-voice-${roleContext}`}>
            Voice
          </label>
          <select
            id={`copilot-voice-${roleContext}`}
            value={selectedVoice}
            onChange={(e) => setSelectedVoice(e.target.value)}
            className="rounded-lg border border-white/20 bg-white/10 px-2 py-1 text-xs text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300"
          >
            {activeVoices.map((v) => (
              <option key={v} value={v} className="text-slate-900">
                {v}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-1 text-[11px] text-teal-100">
            <span>{speechSpeed.toFixed(2)}x</span>
            <input
              type="range"
              aria-label="Speech playback speed"
              min={capabilities?.speech_speed.min ?? 0.75}
              max={capabilities?.speech_speed.max ?? 1.5}
              step={capabilities?.speech_speed.step ?? 0.05}
              value={speechSpeed}
              onChange={(e) => setSpeechSpeed(Number(e.target.value))}
              className="w-16 accent-teal-300"
            />
          </label>

          <button
            type="button"
            onClick={() => {
              if (!muted) stopPlayback();
              setMuted((m) => !m);
            }}
            aria-label={muted ? "Unmute assistant voice" : "Mute assistant voice"}
            className="rounded-lg border border-white/20 bg-white/10 p-1.5 text-white hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300"
          >
            {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
          </button>

          {visualState === "speaking" && (
            <button
              type="button"
              onClick={stopPlayback}
              aria-label="Stop speaking"
              className="inline-flex items-center gap-1 rounded-lg bg-rose-500/90 px-2 py-1 text-xs font-medium text-white hover:bg-rose-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
            >
              <Square className="h-3 w-3" />
              Stop
            </button>
          )}

          {lastAssistantText && (
            <button
              type="button"
              onClick={() => void speakText(lastAssistantText, language)}
              aria-label="Repeat last response"
              className="rounded-lg border border-white/20 bg-white/10 p-1.5 text-white hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className={`grid gap-4 p-4 ${compact ? "grid-cols-1" : "grid-cols-1 lg:grid-cols-[200px_1fr]"}`}>
        {!compact && (
          <div className="flex flex-col items-center justify-center rounded-xl bg-slate-950 p-3">
            <VoiceSphere3D
              state={visualState}
              size={168}
              ariaLabel={`SAYVIA Copilot status: ${visualState}`}
              onClick={() => {
                if (visualState === "speaking") {
                  stopPlayback();
                }
              }}
            />
          </div>
        )}

        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap gap-1.5">
            {prompts.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => void handleSubmit(prompt)}
                className="rounded-full border border-teal-200 bg-teal-50/70 px-3 py-1 text-xs font-medium text-teal-900 transition-colors hover:bg-teal-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
              >
                {prompt}
              </button>
            ))}
          </div>

          <div
            aria-live="polite"
            className="max-h-64 min-h-[120px] space-y-2.5 overflow-y-auto rounded-xl border border-slate-200/80 bg-slate-50/70 p-3"
          >
            {entries.length === 0 && (
              <p className="text-xs text-slate-500">
                Ask in English, Hindi, or Gujarati. Responses are verified against live hospital data.
              </p>
            )}
            {entries.map((entry) => (
              <div
                key={entry.id}
                className={`flex flex-col gap-1.5 ${
                  entry.role === "user" ? "items-end" : "items-start"
                }`}
              >
                <div
                  className={`max-w-[90%] rounded-xl px-3 py-2 text-sm ${
                    entry.role === "user"
                      ? "bg-[#0d3b38] text-white"
                      : "border border-slate-200 bg-white text-slate-800 shadow-xs"
                  }`}
                >
                  <p className="whitespace-pre-wrap leading-relaxed">{entry.text}</p>
                  {entry.role === "assistant" && entry.intent && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[10px] font-medium uppercase tracking-wider text-slate-400">
                      <span>{entry.domain}</span>
                      <span>•</span>
                      <span>{entry.intent}</span>
                      {typeof entry.latencyMs === "number" && (
                        <>
                          <span>•</span>
                          <span>{entry.latencyMs} ms</span>
                        </>
                      )}
                    </div>
                  )}
                </div>

                {entry.cards && entry.cards.length > 0 && (
                  <div className="grid w-full max-w-[90%] gap-2 sm:grid-cols-2">
                    {entry.cards.map((card, idx) => (
                      <div
                        key={`${entry.id}-card-${idx}`}
                        className="rounded-lg border border-teal-200/80 bg-teal-50/50 p-2.5 text-xs text-slate-700"
                      >
                        <div className="font-semibold uppercase tracking-wide text-teal-900">
                          {String(card.card_type).replace(/_/g, " ")}
                        </div>
                        <pre className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-slate-600">
                          {JSON.stringify(card, null, 2)}
                        </pre>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800"
            >
              {errorMessage}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSubmit();
            }}
            className="flex items-center gap-2"
          >
            <label className="sr-only" htmlFor={`copilot-input-${roleContext}`}>
              Ask SAYVIA AI Copilot
            </label>
            <input
              id={`copilot-input-${roleContext}`}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  stopPlayback();
                }
              }}
              placeholder="Ask SAYVIA AI Copilot..."
              className="flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            />
            <button
              type="button"
              onClick={() =>
                setVisualState((prev) => (prev === "listening" ? "idle" : "listening"))
              }
              aria-label={visualState === "listening" ? "Stop voice input" : "Toggle microphone state"}
              className="rounded-xl border border-slate-300 bg-slate-50 p-2.5 text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            >
              {visualState === "listening" ? (
                <MicOff className="h-4 w-4 text-rose-600" />
              ) : (
                <Mic className="h-4 w-4" />
              )}
            </button>
            <button
              type="submit"
              disabled={!input.trim() || visualState === "processing"}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#0d3b38] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#0f4c48] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            >
              <Send className="h-4 w-4" />
              Send
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}
