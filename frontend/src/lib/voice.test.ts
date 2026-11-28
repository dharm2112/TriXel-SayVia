import { describe, expect, it } from "vitest";

import { encodeWav, VOICE_LANGUAGES } from "./voice";

describe("voice helpers", () => {
  it("offers manually selectable Gujarati, Hindi, and Indian English locales", () => {
    expect(VOICE_LANGUAGES.map((language) => language.value)).toEqual([
      "gu-IN",
      "hi-IN",
      "en-IN",
    ]);
  });

  it("encodes mono PCM samples as a 16-bit WAV payload", () => {
    const wav = encodeWav(new Float32Array([-1, 0, 1]), 16000);
    const view = new DataView(wav);

    expect(new TextDecoder().decode(wav.slice(0, 4))).toBe("RIFF");
    expect(new TextDecoder().decode(wav.slice(8, 12))).toBe("WAVE");
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint16(22, true)).toBe(1);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getInt16(44, true)).toBe(-32768);
    expect(view.getInt16(46, true)).toBe(0);
    expect(view.getInt16(48, true)).toBe(32767);
  });
});
