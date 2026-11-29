/**
 * FE-04: Tests for KioskHome real voice backend API integration & safety defaults.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { KioskHome } from "@/components/kiosk/kiosk-home";
import { MOCK_HOSPITAL_INFO } from "@/lib/mock-data";
import {
  clearVoiceSession,
  createVoiceSession,
  submitVoiceTurn,
  synthesizeVoiceAudio,
  transcribeVoiceAudio,
  VoiceApiError,
} from "./voice-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FE-04: voice-api backend integration", () => {
  it("createVoiceSession posts consent and returns session_token", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          session_token: "sess-abc",
          language: "hi-IN",
          expires_at: "2026-11-29T16:00:00Z",
          idle_timeout_seconds: 300,
          max_turns: 20,
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const token = await createVoiceSession("hi-IN", true);
    expect(token).toBe("sess-abc");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/voice/sessions",
      expect.objectContaining({
        method: "POST",
        signal: expect.any(AbortSignal),
      }),
    );
  });

  it("createVoiceSession returns null without calling fetch if consent is false", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    expect(await createVoiceSession("en-IN", false)).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("submitVoiceTurn maps answer and emergency human_help turns", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            decision: {
              detected_language: "en-IN",
              intent: "hospital_info",
              action_class: "read_only",
              response_text: "OPD hours are 8 AM to 8 PM.",
              safety_flags: [],
              human_escalation_required: false,
            },
            source_references: [
              {
                source_type: "knowledge_document",
                source_id: "doc-1",
                title: "Hospital Hours Policy",
              },
            ],
            execution_status: "completed",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            decision: {
              detected_language: "en-IN",
              intent: "emergency",
              action_class: "human_help",
              response_text: "Call 112 or go to Emergency immediately.",
              safety_flags: ["emergency"],
              human_escalation_required: true,
            },
            source_references: [],
            execution_status: "completed",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const answer = await submitVoiceTurn({
      text: "What are the OPD hours?",
      language: "en-IN",
      sessionToken: "sess-1",
    });
    expect(answer).toEqual({
      kind: "answer",
      text: "OPD hours are 8 AM to 8 PM.",
      language: "en-IN",
      source: "Hospital Hours Policy",
    });

    const emergency = await submitVoiceTurn({
      text: "I have chest pain",
      language: "en-IN",
      sessionToken: "sess-1",
    });
    expect(emergency.kind).toBe("human_help");
  });

  it("submitVoiceTurn rejects malformed responses and surfaces API errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(JSON.stringify({ bad: "shape" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(
      submitVoiceTurn({ text: "hello", language: "en-IN" }),
    ).rejects.toThrow(VoiceApiError);

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response(
          JSON.stringify({ detail: { message: "Rate limit exceeded." } }),
          { status: 429, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    await expect(
      submitVoiceTurn({ text: "hello", language: "en-IN" }),
    ).rejects.toThrow("Rate limit exceeded.");
  });

  it("transcribeVoiceAudio sends audio/wav and validates non-empty transcript", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ text: "Where is cardiology?" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const text = await transcribeVoiceAudio({
      wav: new Blob([new Uint8Array([1, 2, 3])], { type: "audio/wav" }),
      language: "en-IN",
      sessionToken: "sess-1",
    });
    expect(text).toBe("Where is cardiology?");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/voice/transcribe?language=en-IN",
      expect.objectContaining({
        method: "POST",
        headers: {
          "Content-Type": "audio/wav",
          "X-Voice-Session": "sess-1",
        },
      }),
    );
  });

  it("synthesizeVoiceAudio returns audio Blob and clearVoiceSession calls DELETE", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(new Uint8Array([82, 73, 70, 70]), {
          status: 200,
          headers: { "Content-Type": "audio/wav" },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    const blob = await synthesizeVoiceAudio({
      text: "Hello",
      language: "en-IN",
    });
    expect(blob.size).toBe(4);

    await clearVoiceSession("sess-1");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/voice/sessions/current",
      expect.objectContaining({
        method: "DELETE",
        headers: { "X-Voice-Session": "sess-1" },
      }),
    );
  });
});

describe("FE-04: KioskHome safety defaults", () => {
  it("renders microphone consent checkbox unchecked by default", () => {
    const html = renderToStaticMarkup(
      <KioskHome
        hospital={MOCK_HOSPITAL_INFO}
        language="en-IN"
        onNavigateAction={vi.fn()}
        onEmergencyClick={vi.fn()}
      />,
    );

    const consentCheckboxMatch = html.match(/<input[^>]*id="kiosk-voice-consent"[^>]*>/);
    expect(consentCheckboxMatch).not.toBeNull();
    expect(consentCheckboxMatch?.[0]).not.toContain("checked");
  });
});
