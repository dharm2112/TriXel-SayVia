import { z } from "zod";

export const VoiceLanguageSchema = z.enum(["gu-IN", "hi-IN", "en-IN"]);
export type VoiceLanguage = z.infer<typeof VoiceLanguageSchema>;

export const AssistantReplySchema = z
  .object({
    kind: z.enum(["answer", "human_help", "staff_assistance", "unavailable"]),
    text: z.string().min(1),
    language: VoiceLanguageSchema,
    source: z.string().nullable(),
  })
  .strict();

export type AssistantReply = z.infer<typeof AssistantReplySchema>;

export const VoiceSessionCreateResponseSchema = z.object({
  session_token: z.string().min(1),
  language: VoiceLanguageSchema,
  expires_at: z.string(),
  idle_timeout_seconds: z.number(),
  max_turns: z.number(),
});

export const SourceReferenceSchema = z.object({
  source_type: z.string(),
  source_id: z.string(),
  title: z.string(),
  version: z.string().nullable().optional(),
});

export type SourceReference = z.infer<typeof SourceReferenceSchema>;

export const AssistantTurnResultSchema = z.object({
  decision: z.object({
    detected_language: VoiceLanguageSchema,
    intent: z.string(),
    action_class: z.enum(["none", "read_only", "transaction", "human_help", "unsupported"]),
    response_text: z.string().min(1),
    safety_flags: z.array(z.string()).default([]),
    human_escalation_required: z.boolean(),
  }),
  source_references: z.array(SourceReferenceSchema).default([]),
  execution_status: z.string(),
  booking_metadata: z.record(z.string(), z.unknown()).nullable().optional(),
});

export type AssistantTurnResult = z.infer<typeof AssistantTurnResultSchema>;

export function toAssistantReply(result: AssistantTurnResult): AssistantReply {
  const { decision } = result;
  let kind: AssistantReply["kind"] = "answer";
  if (
    decision.intent === "emergency" ||
    decision.safety_flags.includes("emergency") ||
    decision.action_class === "human_help"
  ) {
    kind = "human_help";
  } else if (decision.action_class === "unsupported") {
    kind = "unavailable";
  } else if (decision.human_escalation_required) {
    kind = "staff_assistance";
  }
  return {
    kind,
    text: decision.response_text,
    language: decision.detected_language,
    source: result.source_references[0]?.title ?? null,
  };
}

export const VOICE_LANGUAGES: { value: VoiceLanguage; label: string }[] = [
  { value: "gu-IN", label: "ગુજરાતી" },
  { value: "hi-IN", label: "हिन्दी" },
  { value: "en-IN", label: "English (India)" },
];

export function encodeWav(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeAscii(view, 36, "data");
  view.setUint32(40, samples.length * 2, true);

  for (let index = 0; index < samples.length; index += 1) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return buffer;
}

export async function convertRecordingToWav(blob: Blob): Promise<Blob> {
  const AudioContextConstructor = window.AudioContext;
  if (!AudioContextConstructor) {
    throw new Error("Audio conversion is not supported in this browser.");
  }

  const context = new AudioContextConstructor();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const targetSampleRate = 16000;
    const outputLength = Math.floor(decoded.duration * targetSampleRate);
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, index) =>
      decoded.getChannelData(index),
    );
    const samples = new Float32Array(outputLength);
    const step = decoded.sampleRate / targetSampleRate;

    for (let index = 0; index < outputLength; index += 1) {
      const sourcePosition = index * step;
      const lower = Math.floor(sourcePosition);
      const fraction = sourcePosition - lower;
      let sum = 0;
      for (const channel of channels) {
        const first = channel[lower] ?? 0;
        const second = channel[lower + 1] ?? first;
        sum += first + (second - first) * fraction;
      }
      samples[index] = sum / channels.length;
    }

    return new Blob([encodeWav(samples, targetSampleRate)], { type: "audio/wav" });
  } finally {
    await context.close();
  }
}

function writeAscii(view: DataView, offset: number, value: string) {
  for (let index = 0; index < value.length; index += 1) {
    view.setUint8(offset + index, value.charCodeAt(index));
  }
}
