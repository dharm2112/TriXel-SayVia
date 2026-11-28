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
