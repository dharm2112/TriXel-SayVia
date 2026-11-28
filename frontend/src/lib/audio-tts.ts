import { type VoiceLanguage } from "./voice";

class SpeechAudioService {
  private currentUtterance: SpeechSynthesisUtterance | null = null;
  private isSpeaking = false;

  public speak(
    text: string,
    lang: VoiceLanguage,
    onStart?: () => void,
    onEnd?: () => void,
    onError?: (err: unknown) => void,
  ): boolean {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      return false;
    }

    try {
      window.speechSynthesis.cancel();

      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = lang; // 'en-IN', 'hi-IN', or 'gu-IN'
      utterance.rate = 0.95; // Clearer pacing for hospital instruction
      utterance.pitch = 1.0;

      // Try selecting a native voice if available
      const voices = window.speechSynthesis.getVoices();
      const matchedVoice = voices.find(
        (v) => v.lang === lang || v.lang.replace("_", "-").startsWith(lang.slice(0, 2)),
      );
      if (matchedVoice) {
        utterance.voice = matchedVoice;
      }

      utterance.onstart = () => {
        this.isSpeaking = true;
        onStart?.();
      };

      utterance.onend = () => {
        this.isSpeaking = false;
        this.currentUtterance = null;
        onEnd?.();
      };

      utterance.onerror = (e) => {
        this.isSpeaking = false;
        this.currentUtterance = null;
        onError?.(e);
      };

      this.currentUtterance = utterance;
      window.speechSynthesis.speak(utterance);
      return true;
    } catch (err) {
      onError?.(err);
      return false;
    }
  }

  public stop(): void {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      this.isSpeaking = false;
      this.currentUtterance = null;
    }
  }

  public getSpeaking(): boolean {
    return this.isSpeaking;
  }
}

export const speechAudio = new SpeechAudioService();
