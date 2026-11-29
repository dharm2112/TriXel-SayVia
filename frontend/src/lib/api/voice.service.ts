/**
 * Voice Assistant API Service
 */

import { apiFetch, getApiBaseUrl } from "./client";
import { type AssistantReply, type VoiceLanguage } from "@/lib/voice";

export interface VoiceTranscriptionResult {
  text: string;
  language: VoiceLanguage;
}

/**
 * Transcribes audio (WAV) via the backend voice service.
 * Supports gu-IN, hi-IN, en-IN.
 */
export async function transcribeAudio(
  wavBlob: Blob,
  language: VoiceLanguage,
  signal?: AbortSignal,
): Promise<VoiceTranscriptionResult> {
  const base = getApiBaseUrl();
  const url = `${base}/api/v1/voice/transcribe?language=${encodeURIComponent(language)}`;

  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "audio/wav" },
    body: wavBlob,
    signal,
  });

  if (!response.ok) {
    const errorJson = await response.json().catch(() => ({}));
    const message = errorJson?.detail?.message || `Transcription failed with status ${response.status}`;
    throw new Error(message);
  }

  return (await response.json()) as VoiceTranscriptionResult;
}

/**
 * Responds to a user voice/text query turn.
 */
export async function respondVoiceTurn(
  text: string,
  language: VoiceLanguage,
  sessionId?: string,
): Promise<AssistantReply> {
  return apiFetch<AssistantReply>("/api/v1/voice/respond", {
    method: "POST",
    body: JSON.stringify({
      text,
      language,
      ...(sessionId ? { session_id: sessionId } : {}),
    }),
  });
}

/**
 * Synthesizes speech audio from text using Azure Speech backend.
 * Returns raw audio/wav ArrayBuffer if supported.
 */
export async function synthesizeSpeech(
  text: string,
  language: VoiceLanguage,
  signal?: AbortSignal,
): Promise<ArrayBuffer> {
  const base = getApiBaseUrl();
  const response = await fetch(`${base}/api/v1/voice/synthesize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, language }),
    signal,
  });

  if (!response.ok) {
    const errorJson = await response.json().catch(() => ({}));
    const message = errorJson?.detail?.message || `Synthesis failed with status ${response.status}`;
    throw new Error(message);
  }

  return await response.arrayBuffer();
}

/**
 * Clears backend conversation session memory.
 */
export async function endVoiceSession(sessionId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/voice/session/${sessionId}`, {
    method: "DELETE",
  });
}
