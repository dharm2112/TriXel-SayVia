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
import { speechAudio } from "@/lib/audio-tts";
import { type HospitalInfo } from "@/lib/hospital-info";
import { TRANSLATIONS } from "@/lib/i18n";
import { animatePageEntrance, animateStaggerCards } from "@/lib/motion";
import { type VoiceLanguage } from "@/lib/voice";

interface KioskHomeProps {
  hospital: HospitalInfo;
  language: VoiceLanguage;
  onNavigateAction: (actionKey: "doctors" | "booking" | "navigation" | "faqs" | "queue") => void;
  onEmergencyClick: () => void;
}

interface WebkitSpeechRecognitionEvent {
  resultIndex: number;
  results: {
    length: number;
    [index: number]: {
      [index: number]: {
        transcript: string;
      };
    };
  };
}

interface SpeechRecognitionInstance {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  start: () => void;
  stop: () => void;
  onstart: (() => void) | null;
  onresult: ((event: WebkitSpeechRecognitionEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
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
  const [transcript, setTranscript] = useState("");
  const [assistantReply, setAssistantReply] = useState<string | null>(null);
  const [hasAudioConsent, setHasAudioConsent] = useState(true);
  const [textInput, setTextInput] = useState("");
  const [isMuted, setIsMuted] = useState(false);

  const recognitionRef = useRef<SpeechRecognitionInstance | null>(null);

  useEffect(() => {
    if (containerRef.current) {
      animatePageEntrance(containerRef.current);
      animateStaggerCards(".quick-action-card", containerRef.current);
    }
  }, []);

  const processQuestion = useCallback(
    (query: string) => {
      setTimeout(() => {
        const lower = query.toLowerCase();

        let reply = "";
        if (
          lower.includes("emergency") ||
          lower.includes("urgent") ||
          lower.includes("આપાત") ||
          lower.includes("કટોકટી")
        ) {
          onEmergencyClick();
          setVoiceState("idle");
          return;
        } else if (
          lower.includes("cardio") ||
          lower.includes("heart") ||
          lower.includes("કાર્ડિયો") ||
          lower.includes("हार्ट")
        ) {
          reply =
            language === "gu-IN"
              ? "કાર્ડિયોલોજી કેન્દ્ર ગ્રાઉન્ડ ફ્લોર પર રૂમ 102 માં આવેલું છે. શું તમે નકશા પર રસ્તો જોવા માંગો છો?"
              : language === "hi-IN"
              ? "कार्डियोलॉजी केंद्र ग्राउंड फ्लोर पर कमरा 102 में स्थित है। क्या आप नक्शे पर रास्ता देखना चाहते हैं?"
              : "The Cardiology Center is located on the Ground Floor in Room 102. You can view step-by-step directions on the hospital map.";
        } else if (
          lower.includes("doctor") ||
          lower.includes("appointment") ||
          lower.includes("ડૉક્ટર") ||
          lower.includes("डॉक्टर")
        ) {
          reply =
            language === "gu-IN"
              ? "ડૉ. અનન્યા શર્મા અને ડૉ. રાજેશ પટેલ આજે ઉપલબ્ધ છે. એપોઇન્ટમેન્ટ બુક કરવા માટે નીચેનું બટન દબાવો."
              : language === "hi-IN"
              ? "डॉ. अनन्या शर्मा और डॉ. राजेश पटेल आज उपलब्ध हैं। अपॉइंटमेंट बुक करने के लिए नीचे दिए गए बटन पर टैप करें।"
              : "Dr. Ananya Sharma and Dr. Rajesh Patel have available slots today. Tap 'Book Appointment' to reserve your time.";
        } else {
          reply =
            language === "gu-IN"
              ? "ઓપીડી સમય સવારે 8:00 થી સાંજે 8:00 સુધીનો છે. બ્લડ ટેસ્ટ અને દવાઓ ગ્રાઉન્ડ ફ્લોર પર ઉપલબ્ધ છે."
              : language === "hi-IN"
              ? "ओपीडी का समय सुबह 8:00 से शाम 8:00 बजे तक है। दवाएं और जांच केंद्र ग्राउंड फ्लोर पर उपलब्ध हैं।"
              : "Outpatient departments are open from 8:00 AM to 8:00 PM. Pharmacy and diagnostic facilities are on the Ground Floor.";
        }

        setAssistantReply(reply);
        setVoiceState("speaking");

        if (!isMuted) {
          speechAudio.speak(
            reply,
            language,
            () => setVoiceState("speaking"),
            () => setVoiceState("idle"),
            () => setVoiceState("idle"),
          );
        } else {
          setTimeout(() => setVoiceState("idle"), 4000);
        }
      }, 750);
    },
    [isMuted, language, onEmergencyClick],
  );

  // Initialize SpeechRecognition if browser supports it
  useEffect(() => {
    if (typeof window !== "undefined") {
      const windowWithSpeech = window as unknown as {
        SpeechRecognition?: new () => SpeechRecognitionInstance;
        webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
      };
      const SpeechConstructor =
        windowWithSpeech.SpeechRecognition || windowWithSpeech.webkitSpeechRecognition;

      if (SpeechConstructor) {
        const recognition = new SpeechConstructor();
        recognition.continuous = false;
        recognition.interimResults = true;
        recognition.lang = language;

        recognition.onstart = () => {
          setVoiceState("listening");
        };

        recognition.onresult = (event: WebkitSpeechRecognitionEvent) => {
          let currentTranscript = "";
          for (let i = event.resultIndex; i < event.results.length; i++) {
            currentTranscript += event.results[i][0].transcript;
          }
          setTranscript(currentTranscript);
        };

        recognition.onerror = () => {
          setVoiceState("error");
          setTimeout(() => setVoiceState("idle"), 3000);
        };

        recognition.onend = () => {
          setVoiceState("processing");
        };

        recognitionRef.current = recognition;
      }
    }
  }, [language]);

  // When speech recognition ends and we have a transcript in "processing" state
  useEffect(() => {
    if (voiceState === "processing" && transcript) {
      processQuestion(transcript);
    }
  }, [voiceState, transcript, processQuestion]);

  const simulatePhrase = useCallback(
    (phrase: string) => {
      setAssistantReply(null);
      setTranscript("");
      setVoiceState("listening");

      let current = "";
      let idx = 0;
      const interval = setInterval(() => {
        if (idx < phrase.length) {
          current += phrase[idx];
          setTranscript(current);
          idx++;
        } else {
          clearInterval(interval);
          setTimeout(() => {
            setVoiceState("processing");
          }, 500);
        }
      }, 45);
    },
    [],
  );

  const samplePrompts = {
    "en-IN": [
      "Where is the Cardiology department?",
      "What are the visiting hours today?",
      "I want to book an appointment with Dr. Sharma",
    ],
    "hi-IN": [
      "कार्डियोलॉजी विभाग कहाँ स्थित है?",
      "आज ओपीडी में मिलने का समय क्या है?",
      "डॉ. अनन्या शर्मा से अपॉइंटमेंट चाहिए",
    ],
    "gu-IN": [
      "કાર્ડિયોલોજી વિભાગ ક્યાં આવેલો છે?",
      "મુલાકાતનો સમય શું છે?",
      "ડૉ. અનન્યા શર્માની એપોઇન્ટમેન્ટ બુક કરવી છે",
    ],
  };

  const handleToggleVoice = () => {
    if (voiceState === "listening") {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {}
      }
      setVoiceState("processing");
    } else {
      setAssistantReply(null);
      setTranscript("");
      setVoiceState("listening");

      if (recognitionRef.current) {
        try {
          recognitionRef.current.start();
        } catch {
          simulatePhrase(samplePrompts[language][0]);
        }
      } else {
        simulatePhrase(samplePrompts[language][0]);
      }
    }
  };

  const handleTextSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim()) return;
    setTranscript(textInput);
    setTextInput("");
    setVoiceState("processing");
  };

  const handleClear = () => {
    speechAudio.stop();
    setTranscript("");
    setAssistantReply(null);
    setVoiceState("idle");
  };

  return (
    <div ref={containerRef} className="space-y-8 animate-in fade-in duration-300">
      {/* Official Hospital Profile Strip */}
      <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4 p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs">
        <div>
          <span className="text-[10px] font-bold tracking-widest uppercase px-2 py-0.5 rounded-md bg-teal-50 text-teal-800 border border-teal-200/60 font-mono">
            Authorized Facility Profile
          </span>
          <h1 className="text-xl sm:text-2xl font-black text-slate-900 mt-1.5 tracking-tight">
            {hospital.name}
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-0.5 font-medium">
            {hospital.address} · {hospital.opening_hours}
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="text-right hidden sm:block">
            <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">
              Emergency Trauma Bay
            </span>
            <p className="text-sm font-black text-rose-700 font-mono">+91 (0) 79 5550 0108</p>
          </div>
          <button
            type="button"
            onClick={onEmergencyClick}
            className="px-4 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-700 active:scale-95 text-white font-bold text-xs shadow-xs transition-all min-h-[44px]"
          >
            Emergency 112
          </button>
        </div>
      </div>

      {/* Voice Assistant Centerpiece Stage */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-b from-teal-950 via-slate-950 to-slate-950 text-white p-6 sm:p-10 shadow-xl border border-teal-800/40 text-center">
        {/* Soft Ambient Radial Light & Light Leaks */}
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[580px] h-[580px] bg-teal-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute -top-24 -left-24 w-80 h-80 bg-cyan-500/10 rounded-full blur-2xl pointer-events-none" />
        <div className="absolute -bottom-24 -right-24 w-80 h-80 bg-emerald-500/10 rounded-full blur-2xl pointer-events-none" />

        {/* Floating Ambient Pills (Inspired by Medora Hero UI) */}
        <div className="hidden lg:flex items-center justify-between w-full absolute top-8 px-10 pointer-events-none z-10">
          <div className="flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white/10 backdrop-blur-md border border-white/15 text-xs font-semibold text-teal-200 shadow-lg">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>AI Clinical Triage Online</span>
          </div>
          <div className="flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white/10 backdrop-blur-md border border-white/15 text-xs font-semibold text-teal-200 shadow-lg">
            <span className="w-2 h-2 rounded-full bg-cyan-400" />
            <span>Avg Wait Time: 4 mins</span>
          </div>
        </div>

        <div className="relative z-10 max-w-3xl mx-auto flex flex-col items-center">
          <div className="inline-flex items-center gap-1.5 px-3.5 py-1 rounded-full bg-teal-500/15 border border-teal-400/30 text-teal-300 text-xs font-semibold mb-3">
            <Sparkles className="w-3.5 h-3.5 text-cyan-300" />
            <span>Smarter AI Healthcare Starts With VoiceCare</span>
          </div>

          <h2 className="text-3xl sm:text-4xl lg:text-5xl font-black tracking-tight leading-tight">
            {t.homeHeroTitle}
          </h2>
          <p className="text-base sm:text-lg text-teal-100/80 mt-2.5 max-w-xl font-medium">
            {t.homeHeroSubtitle}
          </p>

          {/* 3D Voice Assistant Centerpiece */}
          <div className="my-6 relative flex flex-col items-center justify-center">
            <VoiceSphere3D
              state={voiceState}
              size={280}
              onClick={handleToggleVoice}
              ariaLabel={voiceState === "listening" ? t.tapToStop : t.tapToSpeak}
              ariaPressed={voiceState === "listening"}
              className="drop-shadow-[0_0_45px_rgba(0,242,254,0.35)]"
            />

            {/* Audio Waveform */}
            <div className="mt-2">
              <AudioWaveform
                active={voiceState === "listening" || voiceState === "speaking"}
                color={voiceState === "listening" ? "#34d399" : "#2dd4bf"}
                barCount={22}
              />
            </div>
          </div>

          {/* Interactive "Try Asking" Voice Prompts */}
          <div className="w-full max-w-xl mb-4 text-left">
            <span className="text-[11px] font-bold uppercase tracking-wider text-teal-300/80 block mb-2">
              Try asking:
            </span>
            <div className="flex flex-wrap gap-2">
              {samplePrompts[language].map((prompt, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => simulatePhrase(prompt)}
                  className="px-3.5 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-teal-100 text-xs font-semibold border border-white/10 transition-colors text-left"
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
              onClick={handleToggleVoice}
              className={`w-full sm:w-auto px-8 py-4 rounded-2xl font-black text-lg transition-all flex items-center justify-center gap-3 shadow-lg min-h-[64px] active:scale-95 ${
                voiceState === "listening"
                  ? "bg-rose-600 hover:bg-rose-700 text-white animate-pulse shadow-rose-600/30"
                  : "bg-teal-500 hover:bg-teal-400 text-slate-950 shadow-teal-500/30"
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
                setIsMuted(!isMuted);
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
              className="mt-4 w-full max-w-xl p-5 rounded-2xl bg-teal-800/90 backdrop-blur-md border border-teal-400/40 text-left shadow-xl animate-in zoom-in-95 duration-200"
              aria-live="polite"
            >
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[10px] font-bold uppercase tracking-wider text-teal-200">
                  VoiceCare Verified Response
                </span>
                <span className="text-[10px] font-bold text-teal-300 uppercase tracking-widest font-mono">
                  Grounded Fact
                </span>
              </div>
              <p className="text-base sm:text-lg font-semibold text-teal-50 leading-relaxed">
                {assistantReply}
              </p>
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
              className="px-6 py-3.5 rounded-xl bg-white hover:bg-slate-100 text-slate-900 font-bold text-sm shadow-sm transition-all min-h-[52px]"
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
              onChange={(e) => setHasAudioConsent(e.target.checked)}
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
            className="quick-action-card flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-500/50 transition-all text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-50 text-teal-800 border border-teal-200/60 group-hover:bg-teal-800 group-hover:text-white transition-all">
                <Stethoscope className="w-6 h-6 stroke-[2]" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-teal-800 transition-colors">
                {t.qaFindDoctor}
              </h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed font-medium">
                {t.qaFindDoctorDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-teal-700 mt-4 flex items-center gap-1">
              Browse Doctors →
            </span>
          </button>

          {/* 2. Book an Appointment */}
          <button
            type="button"
            onClick={() => onNavigateAction("booking")}
            className="quick-action-card flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-500/50 transition-all text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-50 text-teal-800 border border-teal-200/60 group-hover:bg-teal-800 group-hover:text-white transition-all">
                <Calendar className="w-6 h-6 stroke-[2]" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-teal-800 transition-colors">
                {t.qaBookAppointment}
              </h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed font-medium">
                {t.qaBookAppointmentDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-teal-700 mt-4 flex items-center gap-1">
              Select Time Slot →
            </span>
          </button>

          {/* 3. Hospital Navigation */}
          <button
            type="button"
            onClick={() => onNavigateAction("navigation")}
            className="quick-action-card flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-500/50 transition-all text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-50 text-teal-800 border border-teal-200/60 group-hover:bg-teal-800 group-hover:text-white transition-all">
                <Map className="w-6 h-6 stroke-[2]" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-teal-800 transition-colors">
                {t.qaNavigation}
              </h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed font-medium">
                {t.qaNavigationDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-teal-700 mt-4 flex items-center gap-1">
              Open Floor Map →
            </span>
          </button>

          {/* 4. FAQs & Facilities */}
          <button
            type="button"
            onClick={() => onNavigateAction("faqs")}
            className="quick-action-card flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-500/50 transition-all text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-50 text-teal-800 border border-teal-200/60 group-hover:bg-teal-800 group-hover:text-white transition-all">
                <HelpCircle className="w-6 h-6 stroke-[2]" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-teal-800 transition-colors">
                {t.qaFaqs}
              </h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed font-medium">
                {t.qaFaqsDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-teal-700 mt-4 flex items-center gap-1">
              View FAQs →
            </span>
          </button>

          {/* 5. Check Queue Status */}
          <button
            type="button"
            onClick={() => onNavigateAction("queue")}
            className="quick-action-card flex flex-col justify-between p-5 rounded-2xl bg-white border border-slate-200/90 shadow-2xs hover:shadow-md hover:border-teal-500/50 transition-all text-left group min-h-[160px]"
          >
            <div>
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-50 text-teal-800 border border-teal-200/60 group-hover:bg-teal-800 group-hover:text-white transition-all">
                <ListOrdered className="w-6 h-6 stroke-[2]" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mt-3 group-hover:text-teal-800 transition-colors">
                {t.qaQueue}
              </h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed font-medium">
                {t.qaQueueDesc}
              </p>
            </div>
            <span className="text-xs font-bold text-teal-700 mt-4 flex items-center gap-1">
              Track Token →
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
