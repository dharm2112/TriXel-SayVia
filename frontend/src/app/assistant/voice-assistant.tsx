"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { AudioWaveform } from "@/components/voice/audio-waveform";
import { type AssistantVisualState, VoiceSphere3D } from "@/components/voice/voice-sphere-3d";

import {
  DEFAULT_FETCH_TIMEOUT_MS,
  fetchWithTimeout,
  VOICE_AUDIO_TIMEOUT_MS,
} from "@/lib/fetch-utils";
import {
  AssistantTurnResultSchema,
  convertRecordingToWav,
  toAssistantReply,
  VoiceLanguageSchema,
  VoiceSessionCreateResponseSchema,
  VOICE_LANGUAGES,
  type AssistantReply,
  type VoiceLanguage,
} from "@/lib/voice";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const MAX_RECORDING_MS = 15_000;

const COPY: Record<
  VoiceLanguage,
  {
    title: string;
    intro: string;
    language: string;
    start: string;
    stop: string;
    recording: string;
    processing: string;
    question: string;
    placeholder: string;
    send: string;
    clear: string;
    voiceNotice: string;
    consent: string;
    emergencyTitle: string;
    emergencyText: string;
    emergencyCall: string;
    play: string;
    replay: string;
    stopSpeaking: string;
    mute: string;
    unmute: string;
    consentRequired: string;
    noMicrophone: string;
    recordingError: string;
    emptyTranscript: string;
    textOnly: string;
  }
> = {
  "en-IN": {
    title: "Talk to SayVia",
    intro: "Ask about configured hospital hours, departments, doctors, or contact details.",
    language: "Choose your language",
    start: "Start listening",
    stop: "Stop and transcribe",
    recording: "Listening. Speak clearly, then stop the recording.",
    processing: "Transcribing audio…",
    question: "Your question",
    placeholder: "Type a question if you prefer not to speak.",
    send: "Send question",
    clear: "End this session and clear conversation",
    voiceNotice:
      "Prototype notice: microphone audio and spoken response text are sent to the configured speech service. SayVia does not retain the audio. Do not speak patient names, contact details, or medical information.",
    consent: "I understand and agree to send this recording to the configured speech service for transcription.",
    emergencyTitle: "Need urgent human help?",
    emergencyText:
      "This prototype cannot contact hospital staff. Do not wait for the assistant. Call 112 or go to reception / the nearest staffed desk now.",
    emergencyCall: "Call 112",
    play: "Play response",
    replay: "Replay",
    stopSpeaking: "Stop response",
    mute: "Mute",
    unmute: "Unmute",
    consentRequired: "Please acknowledge the audio notice before starting the microphone.",
    noMicrophone: "Microphone recording is unavailable here. Use the text box below.",
    recordingError: "Could not record audio. Check microphone permission or use text input.",
    emptyTranscript: "No clear speech was recognized. Please try again or type your question.",
    textOnly: "Text is available below. Spoken playback could not be generated.",
  },
  "hi-IN": {
    title: "SayVia से बात करें",
    intro: "दर्ज किए गए अस्पताल के समय, विभाग, डॉक्टर या संपर्क जानकारी पूछें।",
    language: "अपनी भाषा चुनें",
    start: "सुनना शुरू करें",
    stop: "रोकें और लिखित रूप में बदलें",
    recording: "सुन रहा है। स्पष्ट बोलें, फिर रिकॉर्डिंग रोकें।",
    processing: "ऑडियो को लिखित रूप में बदला जा रहा है…",
    question: "आपका सवाल",
    placeholder: "यदि बोलना नहीं चाहते, तो सवाल लिखें।",
    send: "सवाल भेजें",
    clear: "सत्र समाप्त करें और बातचीत मिटाएँ",
    voiceNotice:
      "प्रोटोटाइप सूचना: माइक्रोफ़ोन की रिकॉर्डिंग और बोले जाने वाले जवाब का टेक्स्ट कॉन्फ़िगर की गई स्पीच सेवा को भेजा जाता है। SayVia ऑडियो सहेजता नहीं है। मरीज का नाम, संपर्क या चिकित्सकीय जानकारी न बोलें।",
    consent: "मैं समझता/समझती हूँ और रिकॉर्डिंग कॉन्फ़िगर की गई स्पीच सेवा को भेजने के लिए सहमत हूँ।",
    emergencyTitle: "तत्काल मानवीय सहायता चाहिए?",
    emergencyText:
      "यह प्रोटोटाइप अस्पताल कर्मचारियों से संपर्क नहीं कर सकता। सहायक की प्रतीक्षा न करें। अभी 112 पर कॉल करें या रिसेप्शन / निकटतम कर्मचारी वाले डेस्क पर जाएँ।",
    emergencyCall: "112 पर कॉल करें",
    play: "जवाब सुनें",
    replay: "फिर सुनें",
    stopSpeaking: "जवाब बंद करें",
    mute: "आवाज़ बंद करें",
    unmute: "आवाज़ चालू करें",
    consentRequired: "माइक्रोफ़ोन शुरू करने से पहले ऑडियो सूचना स्वीकार करें।",
    noMicrophone: "यहाँ माइक्रोफ़ोन उपलब्ध नहीं है। नीचे टेक्स्ट का उपयोग करें।",
    recordingError: "ऑडियो रिकॉर्ड नहीं हुआ। माइक्रोफ़ोन अनुमति जाँचें या टेक्स्ट लिखें।",
    emptyTranscript: "स्पष्ट आवाज़ नहीं पहचानी गई। फिर कोशिश करें या सवाल लिखें।",
    textOnly: "जवाब नीचे उपलब्ध है। आवाज़ तैयार नहीं हो सकी।",
  },
  "gu-IN": {
    title: "SayVia સાથે વાત કરો",
    intro: "દર્જ કરેલા હોસ્પિટલના સમય, વિભાગો, ડૉક્ટરો અથવા સંપર્કની માહિતી પૂછો.",
    language: "તમારી ભાષા પસંદ કરો",
    start: "સાંભળવાનું શરૂ કરો",
    stop: "રોકો અને લખાણમાં ફેરવો",
    recording: "સાંભળી રહ્યું છે. સ્પષ્ટ બોલો, પછી રેકોર્ડિંગ રોકો.",
    processing: "ઑડિયો લખાણમાં ફેરવાઈ રહ્યો છે…",
    question: "તમારો પ્રશ્ન",
    placeholder: "જો બોલવું ન હોય તો અહીં પ્રશ્ન લખો.",
    send: "પ્રશ્ન મોકલો",
    clear: "સત્ર સમાપ્ત કરો અને વાતચીત સાફ કરો",
    voiceNotice:
      "પ્રોટોટાઇપ સૂચના: માઇક્રોફોનનું રેકોર્ડિંગ અને બોલાયેલા જવાબનો લખાણ કોન્ફિગર કરેલી સ્પીચ સેવાને મોકલાય છે. SayVia ઑડિયો સાચવતું નથી. દર્દીનું નામ, સંપર્ક અથવા તબીબી માહિતી ન બોલો.",
    consent: "હું સમજું છું અને રેકોર્ડિંગ કોન્ફિગર કરેલી સ્પીચ સેવાને મોકલવા સંમત છું.",
    emergencyTitle: "તાત્કાલિક માનવીય મદદ જોઈએ છે?",
    emergencyText:
      "આ પ્રોટોટાઇપ હોસ્પિટલના કર્મચારીઓનો સંપર્ક કરી શકતું નથી. સહાયકની રાહ ન જુઓ. હમણાં 112 પર કૉલ કરો અથવા રિસેપ્શન / નજીકના સ્ટાફવાળા ડેસ્ક પર જાઓ.",
    emergencyCall: "112 પર કૉલ કરો",
    play: "જવાબ સાંભળો",
    replay: "ફરી સાંભળો",
    stopSpeaking: "જવાબ બંધ કરો",
    mute: "અવાજ બંધ કરો",
    unmute: "અવાજ ચાલુ કરો",
    consentRequired: "માઇક્રોફોન શરૂ કરતાં પહેલાં ઑડિયો સૂચના સ્વીકારો.",
    noMicrophone: "અહીં માઇક્રોફોન રેકોર્ડિંગ ઉપલબ્ધ નથી. નીચે લખાણનો ઉપયોગ કરો.",
    recordingError: "ઑડિયો રેકોર્ડ થઈ શક્યો નથી. માઇક્રોફોનની પરવાનગી તપાસો અથવા લખાણ વાપરો.",
    emptyTranscript: "સ્પષ્ટ અવાજ ઓળખાયો નથી. ફરી પ્રયાસ કરો અથવા પ્રશ્ન લખો.",
    textOnly: "જવાબ નીચે ઉપલબ્ધ છે. બોલાયેલ જવાબ તૈયાર થઈ શક્યો નથી.",
  },
};

type ConversationEntry = {
  id: string;
  speaker: "You" | "SayVia";
  text: string;
};

function errorMessage(body: unknown, fallback: string): string {
  if (typeof body !== "object" || body === null || !("detail" in body)) return fallback;
  const { detail } = body;
  if (typeof detail === "object" && detail !== null && "message" in detail) {
    const { message } = detail;
    if (typeof message === "string") return message;
  }
  return fallback;
}

export function VoiceAssistant() {
  const [language, setLanguage] = useState<VoiceLanguage>("en-IN");
  const [transcript, setTranscript] = useState("");
  const [question, setQuestion] = useState("");
  const [conversation, setConversation] = useState<ConversationEntry[]>([]);
  const [reply, setReply] = useState<AssistantReply | null>(null);
  const [isListening, setIsListening] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [isSynthesizing, setIsSynthesizing] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [hasConsent, setHasConsent] = useState(false);
  const [hasAudio, setHasAudio] = useState(false);
  const [status, setStatus] = useState("");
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
  const transcriptionAbortRef = useRef<AbortController | null>(null);
  const audioRequestAbortRef = useRef<AbortController | null>(null);
  const copy = COPY[language];

  useEffect(
    () => () => {
      discardRecordingRef.current = true;
      recordingGenerationRef.current += 1;
      sessionGenerationRef.current += 1;
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      transcriptionAbortRef.current?.abort();
      audioRequestAbortRef.current?.abort();
      recorderRef.current?.stop();
      streamRef.current?.getTracks().forEach((track) => track.stop());
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    },
    [],
  );

  useEffect(() => {
    const previousLanguage = document.documentElement.lang;
    document.documentElement.lang = language;
    return () => {
      document.documentElement.lang = previousLanguage;
    };
  }, [language]);

  async function ensureVoiceSession(): Promise<string | null> {
    if (!hasConsent) return null;
    if (voiceSessionTokenRef.current) return voiceSessionTokenRef.current;
    try {
      const response = await fetchWithTimeout(
        `${API_BASE_URL}/api/v1/voice/sessions`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ language, consent_acknowledged: true }),
        },
        DEFAULT_FETCH_TIMEOUT_MS,
      );
      if (!response.ok) return null;
      const parsed = VoiceSessionCreateResponseSchema.safeParse(await response.json());
      if (!parsed.success) return null;
      voiceSessionTokenRef.current = parsed.data.session_token;
      return parsed.data.session_token;
    } catch {
      return null;
    }
  }

  async function startRecording() {
    setStatus("");
    if (!hasConsent) {
      setStatus(copy.consentRequired);
      return;
    }
    if (
      !window.isSecureContext ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setStatus(copy.noMicrophone);
      return;
    }
    const recordingGeneration = ++recordingGenerationRef.current;
    discardRecordingRef.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (recordingGeneration !== recordingGenerationRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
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
        setStatus(copy.recordingError);
        setIsListening(false);
        setIsProcessing(false);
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
        setIsListening(false);
        setIsProcessing(true);
        void transcribeRecording(recorder.mimeType, recordingGeneration);
      };
      recorder.start();
      setIsListening(true);
      timeoutRef.current = setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, MAX_RECORDING_MS);
    } catch {
      if (recordingGeneration === recordingGenerationRef.current) {
        setStatus(copy.recordingError);
        setIsListening(false);
        stopStream();
      }
    }
  }

  function stopRecording() {
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = null;
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
  }

  function stopStream() {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }

  async function transcribeRecording(mimeType: string, recordingGeneration: number) {
    const abortController = new AbortController();
    transcriptionAbortRef.current = abortController;
    try {
      const recording = new Blob(chunksRef.current, { type: mimeType });
      chunksRef.current = [];
      stopStream();
      if (recordingGeneration !== recordingGenerationRef.current) return;
      if (!recording.size) {
        setStatus(copy.emptyTranscript);
        return;
      }
      const wav = await convertRecordingToWav(recording);
      if (recordingGeneration !== recordingGenerationRef.current) return;
      const sessionToken = await ensureVoiceSession();
      const headers: Record<string, string> = { "Content-Type": "audio/wav" };
      if (sessionToken) headers["X-Voice-Session"] = sessionToken;
      const response = await fetchWithTimeout(
        `${API_BASE_URL}/api/v1/voice/transcribe?language=${encodeURIComponent(language)}`,
        {
          method: "POST",
          headers,
          body: wav,
          signal: abortController.signal,
        },
        VOICE_AUDIO_TIMEOUT_MS,
      );
      if (response.status === 401) voiceSessionTokenRef.current = null;
      const body: unknown = await response.json();
      if (recordingGeneration !== recordingGenerationRef.current) return;
      if (!response.ok) {
        setStatus(errorMessage(body, copy.recordingError));
        return;
      }
      if (
        typeof body !== "object" ||
        body === null ||
        !("text" in body) ||
        typeof body.text !== "string" ||
        !body.text.trim()
      ) {
        setStatus(copy.emptyTranscript);
        return;
      }
      setTranscript(body.text);
      setQuestion(body.text);
      setStatus("");
    } catch {
      if (recordingGeneration === recordingGenerationRef.current) {
        setStatus(copy.recordingError);
      }
    } finally {
      if (transcriptionAbortRef.current === abortController) {
        transcriptionAbortRef.current = null;
      }
      if (recordingGeneration === recordingGenerationRef.current) {
        setIsProcessing(false);
        stopStream();
      }
    }
  }

  async function sendQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submittedQuestion = question.trim();
    if (!submittedQuestion) {
      setStatus(copy.emptyTranscript);
      return;
    }
    setIsSending(true);
    const sessionGeneration = sessionGenerationRef.current;
    setStatus("");
    setReply(null);
    setConversation((items) => [
      ...items,
      { id: crypto.randomUUID(), speaker: "You", text: submittedQuestion },
    ]);
    setQuestion("");

    try {
      const sessionToken = await ensureVoiceSession();
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (sessionToken) headers["X-Voice-Session"] = sessionToken;
      const response = await fetchWithTimeout(
        `${API_BASE_URL}/api/v1/voice/turns`,
        {
          method: "POST",
          headers,
          body: JSON.stringify({ text: submittedQuestion, language }),
        },
        DEFAULT_FETCH_TIMEOUT_MS,
      );
      if (response.status === 401) voiceSessionTokenRef.current = null;
      const body: unknown = await response.json();
      if (sessionGeneration !== sessionGenerationRef.current) return;
      if (!response.ok) {
        setStatus(errorMessage(body, "The assistant could not answer. Please try again."));
        return;
      }
      const parsed = AssistantTurnResultSchema.safeParse(body);
      if (!parsed.success) {
        setStatus("The assistant returned an invalid response. Please ask reception for help.");
        return;
      }
      const mappedReply = toAssistantReply(parsed.data);
      setReply(mappedReply);
      setConversation((items) => [
        ...items,
        { id: crypto.randomUUID(), speaker: "SayVia", text: mappedReply.text },
      ]);
      if (!isMuted) {
        void playResponse(mappedReply);
      }
    } catch {
      if (sessionGeneration === sessionGenerationRef.current) {
        setStatus("The assistant service is unavailable. Please try again or ask reception.");
      }
    } finally {
      if (sessionGeneration === sessionGenerationRef.current) setIsSending(false);
    }
  }

  async function playResponse(replyOverride?: AssistantReply) {
    const responseReply = replyOverride ?? reply;
    if (!responseReply || isMuted) return;
    const sessionGeneration = sessionGenerationRef.current;
    const abortController = new AbortController();
    audioRequestAbortRef.current?.abort();
    audioRequestAbortRef.current = abortController;
    setIsSynthesizing(true);
    setStatus("");
    try {
      const response = await fetchWithTimeout(
        `${API_BASE_URL}/api/v1/voice/synthesize`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: responseReply.text, language: responseReply.language }),
          signal: abortController.signal,
        },
        VOICE_AUDIO_TIMEOUT_MS,
      );
      if (sessionGeneration !== sessionGenerationRef.current) return;
      if (!response.ok) {
        const body: unknown = await response.json();
        setStatus(errorMessage(body, copy.textOnly));
        return;
      }
      const audioUrl = URL.createObjectURL(await response.blob());
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = audioUrl;
      const audio = new Audio(audioUrl);
      audio.muted = isMuted;
      audio.onplaying = () => setIsSpeaking(true);
      audio.onended = () => setIsSpeaking(false);
      audio.onpause = () => setIsSpeaking(false);
      audio.onerror = () => {
        setIsSpeaking(false);
        setStatus(copy.textOnly);
      };
      audioRef.current = audio;
      setHasAudio(true);
      await audio.play();
    } catch {
      if (sessionGeneration === sessionGenerationRef.current) setStatus(copy.textOnly);
    } finally {
      if (audioRequestAbortRef.current === abortController) {
        audioRequestAbortRef.current = null;
      }
      if (sessionGeneration === sessionGenerationRef.current) setIsSynthesizing(false);
    }
  }

  async function replayResponse() {
    if (!audioRef.current || isMuted) return;
    try {
      audioRef.current.currentTime = 0;
      await audioRef.current.play();
    } catch {
      setStatus(copy.textOnly);
    }
  }

  function stopSpeaking() {
    audioRef.current?.pause();
    if (audioRef.current) audioRef.current.currentTime = 0;
    setIsSpeaking(false);
  }

  function toggleMute() {
    const muted = !isMuted;
    setIsMuted(muted);
    if (audioRef.current) audioRef.current.muted = muted;
  }

  function clearSession() {
    discardRecordingRef.current = true;
    recordingGenerationRef.current += 1;
    sessionGenerationRef.current += 1;
    transcriptionAbortRef.current?.abort();
    transcriptionAbortRef.current = null;
    audioRequestAbortRef.current?.abort();
    audioRequestAbortRef.current = null;
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    stopStream();
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = null;
    chunksRef.current = [];
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
    setHasAudio(false);
    setTranscript("");
    setQuestion("");
    setConversation([]);
    setReply(null);
    setHasConsent(false);
    setIsListening(false);
    setIsProcessing(false);
    setIsSending(false);
    setIsSynthesizing(false);
    setIsSpeaking(false);
    setStatus("");
    const activeToken = voiceSessionTokenRef.current;
    voiceSessionTokenRef.current = null;
    if (activeToken) {
      void fetchWithTimeout(
        `${API_BASE_URL}/api/v1/voice/sessions/current`,
        {
          method: "DELETE",
          headers: { "X-Voice-Session": activeToken },
          cache: "no-store",
        },
        DEFAULT_FETCH_TIMEOUT_MS,
      ).catch(() => undefined);
    }
  }

  return (
    <section
      className="max-w-4xl mx-auto my-6 p-6 sm:p-8 rounded-[20px] bg-white border border-slate-200 space-y-6"
      aria-labelledby="voice-title"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-100">
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 hover:text-[#2A6ACA] transition-colors"
        >
          <span aria-hidden="true">←</span>
          <span>Back to SayVia</span>
        </Link>
        <a
          href="/kiosk"
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#EFF2F5] hover:bg-[#E2E8F0] text-xs font-semibold text-[#0B0706] transition-colors"
        >
          <span>Open Patient Kiosk</span>
        </a>
      </div>

      <div className="space-y-1">
        <p className="text-xs font-bold text-[#0b4f4a]">SayVia · Patient information</p>
        <h1 id="voice-title" className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
          {copy.title}
        </h1>
        <p className="text-sm sm:text-base text-slate-600">{copy.intro}</p>
      </div>

      {/* Signature Dark Acoustic Voice Stage */}
      <div className="sv-stage rounded-[20px] bg-[#071a19] text-white border border-[#14433f] p-6 flex flex-col items-center text-center space-y-3">
        <VoiceSphere3D
          state={
            (isListening
              ? "listening"
              : isProcessing
                ? "processing"
                : isSending || isSynthesizing
                  ? "ai_responding"
                  : isSpeaking
                    ? "speaking"
                    : "idle") as AssistantVisualState
          }
          size={220}
          onClick={() => (isListening ? stopRecording() : void startRecording())}
          ariaLabel={isListening ? copy.stop : copy.start}
          ariaPressed={isListening}
        />
        <AudioWaveform
          active={isListening || isSpeaking}
          mediaStream={isListening ? streamRef.current : null}
          audioElement={isSpeaking ? audioRef.current : null}
          color={isListening ? "#34d399" : "#2dd4bf"}
          barCount={20}
        />
      </div>

      <div className="p-3.5 rounded-[12px] bg-[#e6f3f1] border border-[#b8ded9] text-xs font-medium text-[#073b37]" role="note">
        {copy.voiceNotice}
      </div>
      <label className="flex items-start gap-2.5 text-sm font-medium text-slate-700 cursor-pointer">
        <input
          type="checkbox"
          checked={hasConsent}
          onChange={(event) => setHasConsent(event.target.checked)}
          className="mt-1 rounded text-[#0b4f4a]"
        />
        <span>{copy.consent}</span>
      </label>

      <label className="block text-xs font-bold text-slate-700 space-y-1.5">
        <span>{copy.language}</span>
        <select
          value={language}
          onChange={(event) => {
            const selectedLanguage = VoiceLanguageSchema.safeParse(event.target.value);
            if (selectedLanguage.success) setLanguage(selectedLanguage.data);
          }}
          className="w-full rounded-[12px] border border-slate-300 bg-white px-3.5 py-2.5 text-sm font-semibold text-slate-900 min-h-[44px]"
        >
          {VOICE_LANGUAGES.map((item) => (
            <option key={item.value} value={item.value} lang={item.value}>{item.label}</option>
          ))}
        </select>
      </label>

      <div
        className={`flex items-center gap-2.5 px-4 py-3 rounded-[12px] border text-sm font-semibold ${
          isListening
            ? "bg-emerald-50 border-emerald-200 text-emerald-900"
            : isSpeaking
              ? "bg-[#e6f3f1] border-[#b8ded9] text-[#073b37]"
              : "bg-slate-50 border-slate-200 text-slate-700"
        }`}
        aria-live="polite"
      >
        <span className="voice-pulse" aria-hidden="true" />
        <span>
          {isListening
            ? copy.recording
            : isProcessing
              ? copy.processing
              : isSynthesizing
                ? "Preparing spoken response…"
                : isSending
                  ? "Getting a response…"
                  : isSpeaking
                    ? "SayVia is speaking…"
                    : "Voice and text are available."}
        </span>
      </div>
      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => void startRecording()}
          disabled={isListening || isProcessing}
          className="vc-pressable px-5 py-3 rounded-[12px] bg-[#0b4f4a] hover:bg-[#093e3a] disabled:opacity-50 text-white font-bold text-sm min-h-[48px]"
        >
          {copy.start}
        </button>
        <button
          className="vc-pressable px-5 py-3 rounded-[12px] border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 text-slate-800 font-bold text-sm min-h-[48px]"
          type="button"
          onClick={stopRecording}
          disabled={!isListening}
        >
          {copy.stop}
        </button>
      </div>

      {transcript && (
        <label className="voice-question">
          Recognized speech (edit before sending)
          <textarea value={transcript} onChange={(event) => {
            setTranscript(event.target.value);
            setQuestion(event.target.value);
          }} rows={3} />
        </label>
      )}

      <form className="voice-form" onSubmit={(event) => void sendQuestion(event)}>
        <label htmlFor="voice-question">{copy.question}</label>
        <textarea
          id="voice-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder={copy.placeholder}
          rows={3}
          maxLength={500}
        />
        <button type="submit" disabled={isSending || isProcessing || isListening || !question.trim()}>
          {isSending ? "Sending…" : copy.send}
        </button>
      </form>

      {status && <p className="status-message" role="status">{status}</p>}

      {reply && (
        <section
          className={`voice-reply${reply.kind === "human_help" ? " emergency-reply" : ""}`}
          aria-live="polite"
          role={reply.kind === "human_help" ? "alert" : undefined}
        >
          <h2>{reply.kind === "human_help" ? copy.emergencyTitle : "SayVia response"}</h2>
          <p>{reply.text}</p>
          <div className="voice-actions">
            <button type="button" onClick={() => void playResponse()} disabled={isMuted || isSynthesizing}>
              {copy.play}
            </button>
            <button className="secondary-button" type="button" onClick={() => void replayResponse()} disabled={!hasAudio || isMuted}>
              {copy.replay}
            </button>
            <button className="secondary-button" type="button" onClick={stopSpeaking} disabled={!isSpeaking}>
              {copy.stopSpeaking}
            </button>
            <button className="secondary-button" type="button" onClick={toggleMute}>
              {isMuted ? copy.unmute : copy.mute}
            </button>
          </div>
        </section>
      )}

      {conversation.length > 0 && (
        <section className="voice-history" aria-labelledby="voice-history-title">
          <h2 id="voice-history-title">Conversation in this session</h2>
          <ol>
            {conversation.map((entry) => (
              <li key={entry.id}>
                <strong>{entry.speaker}</strong>
                <p>{entry.text}</p>
              </li>
            ))}
          </ol>
        </section>
      )}

      <aside className="emergency-panel" aria-labelledby="emergency-title">
        <h2 id="emergency-title">{copy.emergencyTitle}</h2>
        <p>{copy.emergencyText}</p>
        <div className="voice-actions">
          <a className="emergency-call" href="tel:112">{copy.emergencyCall}</a>
        </div>
      </aside>

      <button className="secondary-button voice-clear" type="button" onClick={clearSession}>
        {copy.clear}
      </button>
    </section>
  );
}
