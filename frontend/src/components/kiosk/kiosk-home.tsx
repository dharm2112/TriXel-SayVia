"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Calendar,
  HelpCircle,
  ListOrdered,
  Map,
  Mic,
  Search,
  Sparkles,
  Square,
  Stethoscope,
  Trash2,
  Volume2,
  VolumeX,
} from "lucide-react";
import { AudioWaveform } from "@/components/voice/audio-waveform";
import { type AssistantVisualState, VoiceSphere3D } from "@/components/voice/voice-sphere-3d";
import { DigitalReceipt } from "@/components/tracking/digital-receipt";
import { speechAudio } from "@/lib/audio-tts";
import { type HospitalInfo } from "@/lib/hospital-info";
import { TRANSLATIONS } from "@/lib/i18n";
import { animatePageEntrance, animateStaggerCards } from "@/lib/motion";
import {
  clearVoiceSession,
  createVoiceSession,
  submitVoiceTurnDetailed,
  synthesizeVoiceAudio,
  transcribeVoiceAudio,
  VoiceApiError,
} from "@/lib/voice-api";
import { connectQueueWebSocket, fetchPublicQueueStatus, type PublicQueueStatus } from "@/lib/queue-api";
import {
  convertRecordingToWav,
  type AssistantReply,
  type VoiceLanguage,
} from "@/lib/voice";

const MAX_RECORDING_MS = 15_000;

interface KioskHomeProps {
  hospital: HospitalInfo;
  language: VoiceLanguage;
  onNavigateAction: (actionKey: "doctors" | "booking" | "navigation" | "faqs" | "queue") => void;
  onEmergencyClick: () => void;
}

export function KioskHome({
  hospital,
  language,
  onNavigateAction,
  onEmergencyClick,
}: KioskHomeProps) {
  const t = TRANSLATIONS[language];
  const containerRef = useRef<HTMLDivElement>(null);

  // Voice State Machine
  const [voiceState, setVoiceState] = useState<AssistantVisualState>("idle");
  const [activeStream, setActiveStream] = useState<MediaStream | null>(null);
  const [activeAudioEl, setActiveAudioEl] = useState<HTMLAudioElement | null>(null);
  const [transcript, setTranscript] = useState("");
  const [assistantReply, setAssistantReply] = useState<AssistantReply | null>(null);
  const [hasAudioConsent, setHasAudioConsent] = useState(false);
  const [bookingMeta, setBookingMeta] = useState<Record<string, unknown> | null>(null);
  const [confirmedQueue, setConfirmedQueue] = useState<PublicQueueStatus | null>(null);
  const [liveServingToken, setLiveServingToken] = useState<string | null>(null);
  const [textInput, setTextInput] = useState("");
  const [isMuted, setIsMuted] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");

  const voiceSessionTokenRef = useRef<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const discardRecordingRef = useRef(false);
  const recordingGenerationRef = useRef(0);
  const sessionGenerationRef = useRef(0);
  const requestAbortRef = useRef<AbortController | null>(null);
  const audioAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
      animateStaggerCards(".quick-action-card", containerRef.current);
    }
  }, []);

  const stopStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setActiveStream(null);
  }, []);

  useEffect(
    () => () => {
      discardRecordingRef.current = true;
      recordingGenerationRef.current += 1;
      sessionGenerationRef.current += 1;
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      requestAbortRef.current?.abort();
      audioAbortRef.current?.abort();
      if (recorderRef.current?.state === "recording") {
        recorderRef.current.stop();
      }
      stopStream();
      audioRef.current?.pause();
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      speechAudio.stop();
    },
    [stopStream],
  );

  const ensureSessionToken = useCallback(async (): Promise<string | null> => {
    if (!hasAudioConsent) return null;
    if (voiceSessionTokenRef.current) return voiceSessionTokenRef.current;
    const token = await createVoiceSession(language, hasAudioConsent);
    if (token) voiceSessionTokenRef.current = token;
    return token;
  }, [hasAudioConsent, language]);

  const playSynthesizedReply = useCallback(
    async (replyToPlay: AssistantReply, sessionGeneration: number) => {
      if (isMuted) {
        setVoiceState("idle");
        return;
      }

      const abortController = new AbortController();
      audioAbortRef.current?.abort();
      audioAbortRef.current = abortController;

      try {
        const audioBlob = await synthesizeVoiceAudio({
          text: replyToPlay.text,
          language: replyToPlay.language,
          signal: abortController.signal,
        });
        if (sessionGeneration !== sessionGenerationRef.current) return;

        const audioUrl = URL.createObjectURL(audioBlob);
        if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
        audioUrlRef.current = audioUrl;

        const audio = new Audio(audioUrl);
        audio.muted = isMuted;
        audio.onplaying = () => setVoiceState("speaking");
        audio.onended = () => {
          setActiveAudioEl(null);
          setVoiceState("idle");
        };
        audio.onpause = () => {
          setActiveAudioEl(null);
          setVoiceState("idle");
        };
        audio.onerror = () => {
          setActiveAudioEl(null);
          setVoiceState("idle");
        };
        audioRef.current = audio;
        setActiveAudioEl(audio);
        setVoiceState("speaking");
        await audio.play();
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (sessionGeneration === sessionGenerationRef.current) {
          setVoiceState("idle");
        }
      } finally {
        if (audioAbortRef.current === abortController) {
          audioAbortRef.current = null;
        }
      }
    },
    [isMuted],
  );

  const processBackendQuestion = useCallback(
    async (queryText: string) => {
      const cleanQuery = queryText.trim();
      if (!cleanQuery) return;

      const sessionGeneration = sessionGenerationRef.current;
      const abortController = new AbortController();
      requestAbortRef.current?.abort();
      requestAbortRef.current = abortController;

      setTranscript(cleanQuery);
      setAssistantReply(null);
      setStatusMessage("");
      setVoiceState("ai_responding");

      try {
        const sessionToken = await ensureSessionToken();
        const { reply, bookingMetadata } = await submitVoiceTurnDetailed({
          text: cleanQuery,
          language,
          sessionToken,
          signal: abortController.signal,
        });
        if (sessionGeneration !== sessionGenerationRef.current) return;

        setAssistantReply(reply);
        if (bookingMetadata) {
          setBookingMeta(bookingMetadata);
          if (typeof bookingMetadata.last_token_number === "string") {
            const token = bookingMetadata.last_token_number;
            try {
              window.sessionStorage.setItem("voicecare.last_token", token);
            } catch {
              // ignore storage errors
            }
            void fetchPublicQueueStatus({ tokenNumber: token })
              .then((q) => {
                setConfirmedQueue(q);
                if (q.current_serving_token) setLiveServingToken(q.current_serving_token);
              })
              .catch(() => {});
          }
        }
        if (reply.kind === "human_help") {
          onEmergencyClick();
        }
        await playSynthesizedReply(reply, sessionGeneration);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof VoiceApiError && err.status === 401) {
          voiceSessionTokenRef.current = null;
        }
        if (sessionGeneration === sessionGenerationRef.current) {
          setVoiceState("error");
          setStatusMessage(
            err instanceof Error
              ? err.message
              : "The assistant service is unavailable. Please try again or ask reception.",
          );
        }
      } finally {
        if (requestAbortRef.current === abortController) {
          requestAbortRef.current = null;
        }
      }
    },
    [ensureSessionToken, language, onEmergencyClick, playSynthesizedReply],
  );

  const transcribeAndAsk = useCallback(
    async (mimeType: string, recordingGeneration: number) => {
      const abortController = new AbortController();
      requestAbortRef.current?.abort();
      requestAbortRef.current = abortController;

      try {
        const recording = new Blob(chunksRef.current, { type: mimeType });
        chunksRef.current = [];
        stopStream();
        if (recordingGeneration !== recordingGenerationRef.current) return;

        if (!recording.size) {
          setVoiceState("error");
          setStatusMessage("No clear speech was recognized. Please try again or type your question.");
          return;
        }

        const wav = await convertRecordingToWav(recording);
        if (recordingGeneration !== recordingGenerationRef.current) return;

        const sessionToken = await ensureSessionToken();
        const recognizedText = await transcribeVoiceAudio({
          wav,
          language,
          sessionToken,
          signal: abortController.signal,
        });
        if (recordingGeneration !== recordingGenerationRef.current) return;

        await processBackendQuestion(recognizedText);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof VoiceApiError && err.status === 401) {
          voiceSessionTokenRef.current = null;
        }
        if (recordingGeneration === recordingGenerationRef.current) {
          setVoiceState("error");
          setStatusMessage(
            err instanceof Error
              ? err.message
              : "Could not transcribe audio. Check microphone permission or use text input.",
          );
        }
      } finally {
        if (requestAbortRef.current === abortController) {
          requestAbortRef.current = null;
        }
        stopStream();
      }
    },
    [ensureSessionToken, language, processBackendQuestion, stopStream],
  );

  const samplePrompts = {
    "en-IN": [
      "Where is the Cardiology department?",
      "What are the visiting hours today?",
      "Which doctors are available?",
    ],
    "hi-IN": [
      "कार्डियोलॉजी विभाग कहाँ स्थित है?",
      "आज ओपीडी में मिलने का समय क्या है?",
      "कौन-कौन से डॉक्टर उपलब्ध हैं?",
    ],
    "gu-IN": [
      "કાર્ડિયોલોજી વિભાગ ક્યાં આવેલો છે?",
      "મુલાકાતનો સમય શું છે?",
      "કયા ડૉક્ટરો ઉપલબ્ધ છે?",
    ],
  };

  useEffect(() => {
    let active = true;
    const refreshSavedToken = () => {
      try {
        const savedToken = window.sessionStorage.getItem("voicecare.last_token");
        if (!savedToken) return;
        void fetchPublicQueueStatus({ tokenNumber: savedToken })
          .then((q) => {
            if (!active) return;
            setConfirmedQueue(q);
            if (q.current_serving_token) setLiveServingToken(q.current_serving_token);
          })
          .catch(() => {});
      } catch {
        // ignore storage errors
      }
    };

    refreshSavedToken();
    const disconnect = connectQueueWebSocket((snapshot) => {
      setLiveServingToken(snapshot.current_serving_token);
      refreshSavedToken();
    });
    return () => {
      active = false;
      disconnect();
    };
  }, []);

  const triggerWelcomeGreeting = () => {
    if (assistantReply || transcript) return;
    const welcomeText =
      language === "hi-IN"
        ? "नमस्ते! हमारे अस्पताल में आपका स्वागत है। आज मैं आपकी क्या मदद कर सकता हूँ?"
        : language === "gu-IN"
          ? "નમસ્તે! અમારી હોસ્પિટલમાં તમારું સ્વાગત છે. આજે હું તમને કેવી રીતે મદદ કરી શકું?"
          : "Hello! Welcome to our hospital. How can I help you today?";
    const welcomeReply: AssistantReply = {
      kind: "answer",
      text: welcomeText,
      language,
      source: "SayVia Welcome",
    };
    setAssistantReply(welcomeReply);
    void playSynthesizedReply(welcomeReply, sessionGenerationRef.current);
  };

  const handleToggleVoice = async () => {
    // Barge-in: interrupt current TTS playback if user taps mic while speaking
    if (voiceState === "speaking") {
      audioAbortRef.current?.abort();
      audioRef.current?.pause();
      speechAudio.stop();
      setVoiceState("idle");
    }

    if (voiceState === "listening") {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
      if (recorderRef.current?.state === "recording") {
        recorderRef.current.stop();
      }
      return;
    }

    setStatusMessage("");
    if (!hasAudioConsent) {
      setVoiceState("error");
      setStatusMessage("Please check the audio transcription consent box before starting the microphone.");
      return;
    }

    if (
      typeof window === "undefined" ||
      !window.isSecureContext ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setVoiceState("error");
      setStatusMessage(
        "Microphone access is required for voice-only appointment booking. Please allow microphone permission in your browser.",
      );
      return;
    }

    const recordingGeneration = ++recordingGenerationRef.current;
    discardRecordingRef.current = false;
    setAssistantReply(null);
    setTranscript("");

    try {
      setVoiceState("mic_activated");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (recordingGeneration !== recordingGenerationRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      setActiveStream(stream);
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        if (recordingGeneration !== recordingGenerationRef.current) return;
        discardRecordingRef.current = true;
        chunksRef.current = [];
        setVoiceState("error");
        setStatusMessage("Could not record audio. Check microphone permission or use text input.");
        stopStream();
      };
      recorder.onstop = () => {
        if (
          discardRecordingRef.current ||
          recordingGeneration !== recordingGenerationRef.current
        ) {
          chunksRef.current = [];
          if (recordingGeneration === recordingGenerationRef.current) stopStream();
          return;
        }
        setVoiceState("processing");
        void transcribeAndAsk(recorder.mimeType, recordingGeneration);
      };

      recorder.start();
      setVoiceState("listening");
      timeoutRef.current = setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, MAX_RECORDING_MS);
    } catch {
      if (recordingGeneration === recordingGenerationRef.current) {
        setVoiceState("error");
        setStatusMessage(
          "Microphone access was denied or unavailable. Voice-only appointment booking requires microphone access.",
        );
        stopStream();
      }
    }
  };

  const handleTextSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim()) return;
    const submitted = textInput;
    setTextInput("");
    void processBackendQuestion(submitted);
  };

  const handleClear = () => {
    discardRecordingRef.current = true;
    recordingGenerationRef.current += 1;
    sessionGenerationRef.current += 1;
    requestAbortRef.current?.abort();
    audioAbortRef.current?.abort();
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = null;
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    stopStream();
    chunksRef.current = [];
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
    speechAudio.stop();
    setTranscript("");
    setAssistantReply(null);
    setBookingMeta(null);
    setConfirmedQueue(null);
    try {
      window.sessionStorage.removeItem("voicecare.last_token");
    } catch {
      // ignore
    }
    setStatusMessage("");
    setHasAudioConsent(false);
    setVoiceState("idle");

    const activeToken = voiceSessionTokenRef.current;
    voiceSessionTokenRef.current = null;
    if (activeToken) {
      void clearVoiceSession(activeToken);
    }
  };

  return (
    <div ref={containerRef} className="space-y-8 animate-in fade-in duration-300">
      {/* Official Hospital Profile Strip */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4 p-5 rounded-[16px] bg-white border border-slate-200">
        <div>
          <span className="inline-block text-xs font-bold px-2.5 py-0.5 rounded-full bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9]">
            Verified Hospital Desk
          </span>
          <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 mt-1.5 tracking-tight">
            {hospital.name}
          </h1>
          <p className="text-xs sm:text-sm text-slate-600 mt-0.5 font-medium">
            {hospital.address} · {hospital.opening_hours}
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="text-right hidden sm:block">
            <span className="text-xs font-bold text-slate-500 block">
              Hospital Contact
            </span>
            <p className="text-sm font-bold text-slate-900 font-mono tabular-nums">{hospital.phone}</p>
          </div>
          <button
            type="button"
            onClick={onEmergencyClick}
            className="vc-pressable px-4 py-2.5 rounded-[12px] bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs min-h-[44px]"
          >
            Emergency 112
          </button>
        </div>
      </div>

      {/* Voice Assistant Centerpiece Stage */}
      <div className="relative overflow-hidden rounded-[20px] bg-[#071a19] text-white p-6 sm:p-10 border border-[#14433f] text-center">
        <div
          className="absolute inset-x-0 top-0 h-64 pointer-events-none"
          style={{
            background:
              "radial-gradient(circle at 50% 0%, rgba(20, 184, 166, 0.16) 0%, transparent 70%)",
          }}
        />

        <div className="relative z-10 max-w-3xl mx-auto flex flex-col items-center">
          <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-[#0d2927] border border-[#1a4d48] text-teal-200 text-xs font-semibold mb-3">
            <Sparkles className="w-3.5 h-3.5 text-teal-300" aria-hidden="true" />
            <span>SayVia Multilingual Assistant · English · हिन्दी · ગુજરાતી</span>
          </div>

          <h2 className="text-3xl sm:text-4xl lg:text-5xl font-extrabold tracking-tight leading-tight">
            {t.homeHeroTitle}
          </h2>
          <p className="text-base sm:text-lg text-teal-100/85 mt-2.5 max-w-xl font-medium">
            {t.homeHeroSubtitle}
          </p>

          {/* 3D Voice Assistant Centerpiece */}
          <div className="my-6 relative flex flex-col items-center justify-center">
            <VoiceSphere3D
              state={voiceState}
              size={280}
              onClick={() => void handleToggleVoice()}
              ariaLabel={voiceState === "listening" ? t.tapToStop : t.tapToSpeak}
              ariaPressed={voiceState === "listening"}
            />

            {/* Audio Waveform */}
            <div className="mt-2">
              <AudioWaveform
                active={voiceState === "listening" || voiceState === "speaking"}
                mediaStream={voiceState === "listening" ? activeStream : null}
                audioElement={voiceState === "speaking" ? activeAudioEl : null}
                color={voiceState === "listening" ? "#34d399" : "#2dd4bf"}
                barCount={22}
              />
            </div>
          </div>

          {/* Interactive "Try Asking" Voice Prompts */}
          <div className="w-full max-w-xl mb-4 text-left">
            <span className="text-xs font-bold text-teal-200/90 block mb-2">
              Try asking:
            </span>
            <div className="flex flex-wrap gap-2">
              {samplePrompts[language].map((prompt, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => void processBackendQuestion(prompt)}
                  className="vc-pressable px-3.5 py-2 rounded-[10px] bg-[#0d2927] hover:bg-[#133835] text-teal-100 text-xs font-semibold border border-[#1f544f] text-left min-h-[40px]"
                >
                  &ldquo;{prompt}&rdquo;
                </button>
              ))}
            </div>
          </div>

          {/* Primary Voice Action Bar */}
          <div className="flex flex-col sm:flex-row items-center gap-3 w-full sm:w-auto">
            <button
              type="button"
              onClick={() => void handleToggleVoice()}
              disabled={voiceState === "processing"}
              className={`vc-pressable w-full sm:w-auto px-8 py-4 rounded-[14px] font-extrabold text-lg flex items-center justify-center gap-3 min-h-[60px] ${
                voiceState === "listening"
                  ? "bg-rose-600 hover:bg-rose-700 text-white"
                  : "bg-teal-400 hover:bg-teal-300 text-[#071a19]"
              }`}
            >
              {voiceState === "listening" ? (
                <Square className="w-6 h-6 stroke-[2.5]" />
              ) : (
                <Mic className="w-6 h-6 stroke-[2.5]" />
              )}
              <span>{voiceState === "listening" ? t.tapToStop : t.tapToSpeak}</span>
            </button>

            {transcript && (
              <button
                type="button"
                onClick={handleClear}
                className="px-5 py-4 rounded-2xl bg-white/10 hover:bg-white/20 text-white text-sm font-bold border border-white/20 min-h-[64px] flex items-center gap-2"
              >
                <Trash2 className="w-4 h-4 text-slate-300" />
                <span>{t.clear}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => {
                const nextMuted = !isMuted;
                setIsMuted(nextMuted);
                if (nextMuted) {
                  audioRef.current?.pause();
                }
                speechAudio.stop();
              }}
              className="px-4 py-4 rounded-2xl bg-white/10 hover:bg-white/20 text-white text-sm font-bold border border-white/20 min-h-[64px] flex items-center gap-2"
              title={isMuted ? "Unmute Spoken Playback" : "Mute Spoken Playback"}
            >
              {isMuted ? (
                <>
                  <VolumeX className="w-4 h-4 text-rose-300" />
                  <span>Muted</span>
                </>
              ) : (
                <>
                  <Volume2 className="w-4 h-4 text-teal-300" />
                  <span>Sound On</span>
                </>
              )}
            </button>
          </div>

          {statusMessage && (
            <div
              role="alert"
              className="mt-4 w-full max-w-xl p-3.5 rounded-xl bg-amber-950/70 border border-amber-400/50 text-amber-100 text-sm font-semibold text-left"
            >
              {statusMessage}
            </div>
          )}

          {/* Live Transcript Display */}
          {transcript && (
            <div
              className="mt-6 w-full max-w-xl p-4 rounded-2xl bg-white/10 backdrop-blur-md border border-white/20 text-left animate-in fade-in duration-150"
              aria-live="polite"
            >
              <span className="text-[10px] font-bold uppercase tracking-wider text-teal-300 block mb-1">
                You asked:
              </span>
              <p className="text-lg font-bold text-white">{transcript}</p>
            </div>
          )}

          {/* Spoken Verified Reply */}
          {assistantReply && (
            <div
              className={`mt-4 w-full max-w-xl p-5 rounded-2xl backdrop-blur-md border text-left shadow-xl animate-in zoom-in-95 duration-200 ${
                assistantReply.kind === "human_help"
                  ? "bg-rose-900/90 border-rose-400/60"
                  : "bg-teal-800/90 border-teal-400/40"
              }`}
              role={assistantReply.kind === "human_help" ? "alert" : undefined}
              aria-live="polite"
            >
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[10px] font-bold uppercase tracking-wider text-teal-200">
                  {assistantReply.kind === "human_help"
                    ? "Urgent Human Assistance"
                    : "SayVia Response"}
                </span>
                {assistantReply.source && (
                  <span className="text-[10px] font-bold text-teal-300 uppercase tracking-widest font-mono">
                    {assistantReply.source}
                  </span>
                )}
              </div>
              <p className="text-base sm:text-lg font-semibold text-teal-50 leading-relaxed">
                {assistantReply.text}
              </p>
              {bookingMeta &&
                typeof bookingMeta.doctor_location === "object" &&
                bookingMeta.doctor_location !== null && (() => {
                  const loc = bookingMeta.doctor_location as {
                    display_name?: string;
                    specialty?: string;
                    department_name?: string;
                    room_number?: string | null;
                    floor_number?: string | null;
                    building_name?: string | null;
                    wing?: string | null;
                    location_description?: string | null;
                    navigation_route?: {
                      total_distance_meters?: number;
                      steps?: Array<{ location_name: string; floor_name: string }>;
                    } | null;
                  };
                  return (
                    <div
                      className="mt-3 rounded-xl bg-white/95 text-slate-900 border border-teal-200 p-4 space-y-2 shadow-sm"
                      aria-label="Doctor Location Card"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="text-base font-black text-slate-900">{loc.display_name}</div>
                          <div className="text-xs font-bold text-teal-700">
                            {loc.specialty} · {loc.department_name}
                          </div>
                        </div>
                        <span className="px-3 py-1 rounded-lg bg-teal-900 text-white font-mono text-sm font-black">
                          {loc.room_number || "Room Unavailable"}
                        </span>
                      </div>
                      {(loc.floor_number || loc.building_name || loc.wing) && (
                        <div className="text-xs font-semibold text-slate-700">
                          {[loc.floor_number, loc.building_name, loc.wing].filter(Boolean).join(" · ")}
                        </div>
                      )}
                      {loc.location_description && (
                        <p className="text-xs text-slate-600 leading-relaxed">{loc.location_description}</p>
                      )}
                      {loc.navigation_route?.steps && loc.navigation_route.steps.length > 0 && (
                        <div className="text-xs font-semibold text-teal-900 bg-teal-50 rounded-lg p-2">
                          Route ({loc.navigation_route.total_distance_meters}m):{" "}
                          {loc.navigation_route.steps.map((s) => s.location_name).join(" → ")}
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={() => onNavigateAction("navigation")}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold"
                      >
                        <Map className="w-3.5 h-3.5" />
                        <span>Open Hospital Map</span>
                      </button>
                    </div>
                  );
                })()}
              {(confirmedQueue || typeof bookingMeta?.last_token_number === "string") && (
                <div className="mt-3 space-y-3">
                  {typeof bookingMeta?.tracking_reference === "string" && (
                    <DigitalReceipt
                      hospitalName={
                        typeof bookingMeta.hospital_name === "string"
                          ? bookingMeta.hospital_name
                          : "SayVia Hospital"
                      }
                      tokenNumber={
                        confirmedQueue?.token_number ?? String(bookingMeta?.last_token_number ?? "")
                      }
                      doctorName={
                        confirmedQueue?.doctor_name ??
                        (typeof bookingMeta?.doctor_name === "string" ? bookingMeta.doctor_name : "Doctor")
                      }
                      departmentName={
                        confirmedQueue?.department_name ??
                        (typeof bookingMeta?.department_name === "string" ? bookingMeta.department_name : undefined)
                      }
                      slotLabel={
                        typeof bookingMeta?.slot_label === "string" ? bookingMeta.slot_label : "Scheduled"
                      }
                      trackingReference={bookingMeta.tracking_reference}
                      trackingSecret={
                        typeof bookingMeta.tracking_secret === "string"
                          ? bookingMeta.tracking_secret
                          : null
                      }
                    />
                  )}
                  <div className="rounded-xl bg-emerald-500/15 border border-emerald-300/30 p-3.5 text-xs text-emerald-50 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-sm font-black">
                      Token {confirmedQueue?.token_number ?? String(bookingMeta?.last_token_number ?? "")}
                    </span>
                    <span className="uppercase font-bold px-2 py-0.5 rounded bg-emerald-950/60 text-emerald-200">
                      {confirmedQueue?.status ?? "waiting"}
                    </span>
                  </div>
                  <div className="text-emerald-100/90">
                    {confirmedQueue?.doctor_name ?? (typeof bookingMeta?.doctor_name === "string" ? bookingMeta.doctor_name : "")}
                    {confirmedQueue?.doctor_specialty ? ` (${confirmedQueue.doctor_specialty})` : ""}
                    {confirmedQueue?.department_name ? ` · ${confirmedQueue.department_name}` : ""}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-emerald-100/80 pt-1 border-t border-emerald-300/20">
                    <span>
                      Now Serving: <strong>{liveServingToken ?? confirmedQueue?.current_serving_token ?? "—"}</strong>
                    </span>
                    {confirmedQueue && (
                      <span>
                        Ahead: <strong>{confirmedQueue.patients_ahead}</strong> · Est. Wait:{" "}
                        <strong>~{confirmedQueue.estimated_wait_minutes} min (estimate)</strong>
                      </span>
                    )}
                  </div>
                </div>
                </div>
              )}
              {assistantReply.kind === "human_help" && (
                <div className="mt-3">
                  <a
                    href="tel:112"
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-black uppercase tracking-wider"
                  >
                    Call 112
                  </a>
                </div>
              )}
            </div>
          )}

          {/* Tactile Text Input Fallback */}
          <form
            onSubmit={handleTextSubmit}
            className="mt-6 w-full max-w-xl flex items-center gap-2"
          >
            <div className="relative flex-1">
              <label htmlFor="kiosk-text-input" className="sr-only">
                {t.typeQuestionPlaceholder}
              </label>
              <Search className="w-4 h-4 absolute left-4 top-1/2 -translate-y-1/2 text-teal-300/60" aria-hidden="true" />
              <input
                id="kiosk-text-input"
                type="text"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder={t.typeQuestionPlaceholder}
                className="w-full pl-11 pr-4 py-3.5 rounded-xl bg-white/10 border border-white/20 text-white placeholder-teal-200/50 font-medium text-sm focus:outline-hidden focus:ring-2 focus:ring-teal-400 min-h-[52px]"
              />
            </div>
            <button
              type="submit"
              className="px-6 py-3.5 rounded-xl bg-white hover:bg-slate-100 text-slate-900 font-bold text-sm shadow-sm vc-pressable min-h-[52px]"
            >
              {t.send}
            </button>
          </form>

          {/* Consent Checkbox */}
          <label
            htmlFor="kiosk-voice-consent"
            className="mt-4 flex items-center gap-2 text-xs text-teal-200/80 font-medium cursor-pointer select-none"
          >
            <input
              id="kiosk-voice-consent"
              type="checkbox"
              checked={hasAudioConsent}
              onChange={(e) => {
                const checked = e.target.checked;
                setHasAudioConsent(checked);
                if (checked) triggerWelcomeGreeting();
              }}
              className="rounded text-teal-500 focus:ring-teal-400"
            />
            <span>{t.consentCheckbox}</span>
          </label>
        </div>
      </div>

      {/* Quick-Action Services Grid */}
      <div className="space-y-4">
        <h3 className="text-xl font-black text-slate-900 tracking-tight">
          {t.quickActionsTitle}
        </h3>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {/* 1. Find a Doctor */}
          <button
            type="button"
            onClick={() => onNavigateAction("doctors")}
            className="quick-action-card vc-pressable flex flex-col justify-between p-5 rounded-[16px] bg-white border border-slate-200 hover:border-[#0b4f4a] text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9] group-hover:bg-[#0b4f4a] group-hover:text-white transition-colors duration-150">
                <Stethoscope className="w-5 h-5 stroke-[2]" aria-hidden="true" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-[#0b4f4a] transition-colors duration-150">
                {t.qaFindDoctor}
              </h4>
              <p className="text-xs text-slate-600 mt-1 leading-relaxed font-medium">
                {t.qaFindDoctorDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-[#0b4f4a] mt-4">
              Browse Doctors
            </span>
          </button>

          {/* 2. Book an Appointment */}
          <button
            type="button"
            onClick={() => onNavigateAction("booking")}
            className="quick-action-card vc-pressable flex flex-col justify-between p-5 rounded-[16px] bg-white border border-slate-200 hover:border-[#0b4f4a] text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9] group-hover:bg-[#0b4f4a] group-hover:text-white transition-colors duration-150">
                <Calendar className="w-5 h-5 stroke-[2]" aria-hidden="true" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-[#0b4f4a] transition-colors duration-150">
                {t.qaBookAppointment}
              </h4>
              <p className="text-xs text-slate-600 mt-1 leading-relaxed font-medium">
                {t.qaBookAppointmentDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-[#0b4f4a] mt-4">
              Select Time Slot
            </span>
          </button>

          {/* 3. Hospital Navigation */}
          <button
            type="button"
            onClick={() => onNavigateAction("navigation")}
            className="quick-action-card vc-pressable flex flex-col justify-between p-5 rounded-[16px] bg-white border border-slate-200 hover:border-[#0b4f4a] text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9] group-hover:bg-[#0b4f4a] group-hover:text-white transition-colors duration-150">
                <Map className="w-5 h-5 stroke-[2]" aria-hidden="true" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-[#0b4f4a] transition-colors duration-150">
                {t.qaNavigation}
              </h4>
              <p className="text-xs text-slate-600 mt-1 leading-relaxed font-medium">
                {t.qaNavigationDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-[#0b4f4a] mt-4">
              Open Floor Map
            </span>
          </button>

          {/* 4. FAQs & Facilities */}
          <button
            type="button"
            onClick={() => onNavigateAction("faqs")}
            className="quick-action-card vc-pressable flex flex-col justify-between p-5 rounded-[16px] bg-white border border-slate-200 hover:border-[#0b4f4a] text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9] group-hover:bg-[#0b4f4a] group-hover:text-white transition-colors duration-150">
                <HelpCircle className="w-5 h-5 stroke-[2]" aria-hidden="true" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-[#0b4f4a] transition-colors duration-150">
                {t.qaFaqs}
              </h4>
              <p className="text-xs text-slate-600 mt-1 leading-relaxed font-medium">
                {t.qaFaqsDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-[#0b4f4a] mt-4">
              View FAQs
            </span>
          </button>

          {/* 5. Check Queue Status */}
          <button
            type="button"
            onClick={() => onNavigateAction("queue")}
            className="quick-action-card vc-pressable flex flex-col justify-between p-5 rounded-[16px] bg-white border border-slate-200 hover:border-[#0b4f4a] text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-11 w-11 items-center justify-center rounded-[12px] bg-[#e6f3f1] text-[#0b4f4a] border border-[#b8ded9] group-hover:bg-[#0b4f4a] group-hover:text-white transition-colors duration-150">
                <ListOrdered className="w-5 h-5 stroke-[2]" aria-hidden="true" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-[#0b4f4a] transition-colors duration-150">
                {t.qaQueue}
              </h4>
              <p className="text-xs text-slate-600 mt-1 leading-relaxed font-medium">
                {t.qaQueueDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-[#0b4f4a] mt-4">
              Track Token
            </span>
          </button>
        </div>
      </div>

      {/* How SayVia Works & Privacy (Grounded in real capabilities) */}
      <section aria-label="Hospital Voice Assistant Capabilities" className="grid md:grid-cols-3 gap-4">
        <div className="p-5 rounded-[16px] bg-white border border-slate-200 space-y-1.5">
          <h3 className="text-base font-extrabold text-slate-900">1. Speak in Your Language</h3>
          <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">
            Describe symptoms, share your name, age, and mobile number, and confirm your slot in English, Hindi, or Gujarati without typing.
          </p>
        </div>
        <div className="p-5 rounded-[16px] bg-white border border-slate-200 space-y-1.5">
          <h3 className="text-base font-extrabold text-slate-900">2. Real Database &amp; Queue Token</h3>
          <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">
            Appointments reserve real slots in PostgreSQL, allocate a sequential queue token, and sync live with the staff desk.
          </p>
        </div>
        <div className="p-5 rounded-[16px] bg-white border border-slate-200 space-y-1.5">
          <h3 className="text-base font-extrabold text-slate-900">3. Doctor Room &amp; Safety First</h3>
          <p className="text-xs sm:text-sm text-slate-600 leading-relaxed">
            Ask for any doctor&apos;s room or directions, or trigger emergency 112 guidance immediately. SayVia never diagnoses or stores raw audio.
          </p>
        </div>
      </section>
    </div>
  );
}
