/**
 * Shared client for VoiceCare backend voice APIs (/api/v1/voice/*).
 * Uses same-origin relative URLs by default (proxied via FE-01 /api/v1/[...path])
 * and fetchWithTimeout (FE-02) with schema validation via Zod.
 */

import {
  DEFAULT_FETCH_TIMEOUT_MS,
  fetchWithTimeout,
  VOICE_AUDIO_TIMEOUT_MS,
} from "@/lib/fetch-utils";
import {
  AssistantTurnResultSchema,
  toAssistantReply,
  VoiceSessionCreateResponseSchema,
  type AssistantReply,
  type VoiceLanguage,
} from "@/lib/voice";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

export class VoiceApiError extends Error {
  public readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "VoiceApiError";
    this.status = status;
  }
}

function extractDetailMessage(body: unknown, fallback: string): string {
  if (typeof body !== "object" || body === null || !("detail" in body)) {
    return fallback;
  }
  const { detail } = body as { detail?: unknown };
  if (typeof detail === "object" && detail !== null && "message" in detail) {
    const { message } = detail as { message?: unknown };
    if (typeof message === "string" && message.trim()) {
      return message;
    }
  }
  return fallback;
}

export async function createVoiceSession(
  language: VoiceLanguage,
  consentAcknowledged: boolean,
): Promise<string | null> {
  if (!consentAcknowledged) return null;
  try {
    const response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/sessions`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          language,
          consent_acknowledged: true,
        }),
      },
      DEFAULT_FETCH_TIMEOUT_MS,
    );
    if (!response.ok) return null;
    const parsed = VoiceSessionCreateResponseSchema.safeParse(
      await response.json(),
    );
    return parsed.success ? parsed.data.session_token : null;
  } catch {
    return null;
  }
}

export async function clearVoiceSession(sessionToken: string): Promise<void> {
  if (!sessionToken) return;
  await fetchWithTimeout(
    `${API_BASE_URL}/api/v1/voice/sessions/current`,
    {
      method: "DELETE",
      headers: { "X-Voice-Session": sessionToken },
      cache: "no-store",
    },
    DEFAULT_FETCH_TIMEOUT_MS,
  ).catch(() => undefined);
}

export async function transcribeVoiceAudio(params: {
  wav: Blob;
  language: VoiceLanguage;
  sessionToken?: string | null;
  signal?: AbortSignal;
}): Promise<string> {
  const headers: Record<string, string> = { "Content-Type": "audio/wav" };
  if (params.sessionToken) {
    headers["X-Voice-Session"] = params.sessionToken;
  }

  let response: Response;
  try {
    response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/transcribe?language=${encodeURIComponent(params.language)}`,
      {
        method: "POST",
        headers,
        body: params.wav,
        signal: params.signal,
      },
      VOICE_AUDIO_TIMEOUT_MS,
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new VoiceApiError(503, "Speech transcription service is unavailable.");
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new VoiceApiError(
      response.status,
      extractDetailMessage(body, "Could not transcribe audio."),
    );
  }

  if (
    typeof body !== "object" ||
    body === null ||
    !("text" in body) ||
    typeof (body as { text?: unknown }).text !== "string" ||
    !(body as { text: string }).text.trim()
  ) {
    throw new VoiceApiError(422, "No clear speech was recognized.");
  }

  return (body as { text: string }).text.trim();
}

export interface DetailedVoiceTurnResult {
  reply: AssistantReply;
  bookingMetadata: Record<string, unknown> | null;
}

export async function submitVoiceTurnDetailed(params: {
  text: string;
  language: VoiceLanguage;
  sessionToken?: string | null;
  signal?: AbortSignal;
}): Promise<DetailedVoiceTurnResult> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (params.sessionToken) {
    headers["X-Voice-Session"] = params.sessionToken;
  }

  let response: Response;
  try {
    response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/turns`,
      {
        method: "POST",
        headers,
        body: JSON.stringify({
          text: params.text,
          language: params.language,
        }),
        signal: params.signal,
      },
      DEFAULT_FETCH_TIMEOUT_MS,
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new VoiceApiError(
      503,
      "The assistant service is unavailable. Please try again or ask reception.",
    );
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new VoiceApiError(
      response.status,
      extractDetailMessage(
        body,
        "The assistant could not answer. Please try again.",
      ),
    );
  }

  const parsed = AssistantTurnResultSchema.safeParse(body);
  if (!parsed.success) {
    throw new VoiceApiError(
      502,
      "The assistant returned an invalid response. Please ask reception for help.",
    );
  }

  return {
    reply: toAssistantReply(parsed.data),
    bookingMetadata: parsed.data.booking_metadata ?? null,
  };
}

export async function submitVoiceTurn(params: {
  text: string;
  language: VoiceLanguage;
  sessionToken?: string | null;
  signal?: AbortSignal;
}): Promise<AssistantReply> {
  const { reply } = await submitVoiceTurnDetailed(params);
  return reply;
}

export async function synthesizeVoiceAudio(params: {
  text: string;
  language: VoiceLanguage;
  signal?: AbortSignal;
}): Promise<Blob> {
  let response: Response;
  try {
    response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/synthesize`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: params.text,
          language: params.language,
        }),
        signal: params.signal,
      },
      VOICE_AUDIO_TIMEOUT_MS,
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new VoiceApiError(503, "Spoken playback could not be generated.");
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new VoiceApiError(
      response.status,
      extractDetailMessage(body, "Spoken playback could not be generated."),
    );
  }

  return await response.blob();
}

export type CopilotRoleContext =
  | "public"
  | "patient"
  | "receptionist"
  | "doctor"
  | "pharmacist"
  | "inventory"
  | "laboratory"
  | "billing"
  | "admin";

export interface CopilotDecision {
  intent: string;
  domain: string;
  language: VoiceLanguage;
  entities: Record<string, string | null>;
  missing_fields: string[];
  clarification_required: boolean;
  requires_authentication: boolean;
  requires_confirmation: boolean;
  response_type: string;
}

export interface CopilotCard {
  card_type: string;
  [key: string]: unknown;
}

export interface CopilotTurnResponse {
  decision: CopilotDecision;
  response_text: string;
  cards: CopilotCard[];
  copilot_context: Record<string, unknown>;
  updated_booking_state?: Record<string, unknown> | null;
  latency_ms?: number;
}

export interface VoiceCapabilityLanguage {
  code: VoiceLanguage;
  label: string;
  native_label: string;
  voices: string[];
  default_voice: string;
}

export interface VoiceCapabilities {
  languages: VoiceCapabilityLanguage[];
  speech_speed: { min: number; max: number; step: number; default: number };
  features: {
    noise_reduction: boolean;
    unified_copilot: boolean;
    barge_in_interruption: boolean;
    speech_provider: string;
  };
}

export async function fetchVoiceCapabilities(): Promise<VoiceCapabilities | null> {
  try {
    const response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/capabilities`,
      { method: "GET", cache: "no-store" },
      DEFAULT_FETCH_TIMEOUT_MS,
    );
    if (!response.ok) return null;
    return (await response.json()) as VoiceCapabilities;
  } catch {
    return null;
  }
}

export async function sendCopilotTurn(params: {
  transcript: string;
  language: VoiceLanguage;
  roleContext: CopilotRoleContext;
  hospitalId?: string | null;
  trackingSessionToken?: string | null;
  copilotContext?: Record<string, unknown> | null;
  signal?: AbortSignal;
}): Promise<CopilotTurnResponse> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (params.hospitalId) {
    headers["X-Hospital-ID"] = params.hospitalId;
  }
  if (params.trackingSessionToken) {
    headers["X-Tracking-Session"] = params.trackingSessionToken;
  }

  let response: Response;
  try {
    response = await fetchWithTimeout(
      `${API_BASE_URL}/api/v1/voice/copilot`,
      {
        method: "POST",
        headers,
        credentials: "include",
        body: JSON.stringify({
          transcript: params.transcript,
          language: params.language,
          role_context: params.roleContext,
          copilot_context: params.copilotContext ?? null,
        }),
        signal: params.signal,
      },
      DEFAULT_FETCH_TIMEOUT_MS,
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new VoiceApiError(503, "SAYVIA AI Copilot is temporarily unavailable.");
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new VoiceApiError(
      response.status,
      extractDetailMessage(body, "Unable to process copilot request."),
    );
  }

  return (await response.json()) as CopilotTurnResponse;
}
