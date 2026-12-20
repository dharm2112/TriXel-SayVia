"""In-memory WAV audio preprocessing pipeline before STT transcription."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import io
import time
import wave

import numpy as np

from app.audio.noise_reduction import (
    apply_highpass_filter,
    remove_dc_offset,
    suppress_background_noise,
)
from app.audio.vad import analyze_voice_activity
from app.config import Settings


class SilentAudioError(Exception):
    """Raised when VAD confidently determines the recording contains only silence or noise."""


@dataclass(frozen=True)
class AudioPreprocessingResult:
    wav_bytes: bytes
    sample_rate: int
    duration_ms: int
    speech_detected: bool
    preprocessed: bool
    latency_ms: float


def _decode_pcm16_wav(audio_bytes: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(audio_bytes), "rb") as wav_in:
        channels = wav_in.getnchannels()
        sampwidth = wav_in.getsampwidth()
        sample_rate = wav_in.getframerate()
        comptype = wav_in.getcomptype()
        nframes = wav_in.getnframes()
        if comptype != "NONE" or sampwidth != 2 or channels < 1 or sample_rate <= 0 or nframes <= 0:
            raise ValueError("Unsupported WAV PCM parameters.")
        raw_frames = wav_in.readframes(nframes)

    pcm = np.frombuffer(raw_frames, dtype=np.int16)
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    samples = (pcm.astype(np.float32)) / 32768.0
    return samples, sample_rate


def _encode_pcm16_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_out:
        wav_out.setnchannels(1)
        wav_out.setsampwidth(2)
        wav_out.setframerate(sample_rate)
        wav_out.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _safe_peak_normalize(samples: np.ndarray, target_peak_dbfs: float = -3.0) -> np.ndarray:
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak < 1e-6:
        return samples
    target_linear = 10.0 ** (target_peak_dbfs / 20.0)
    # Cap gain at 4x (+12 dB) so quiet noise floors are never aggressively amplified.
    gain = min(target_linear / peak, 4.0)
    return np.clip(samples * gain, -1.0, 1.0).astype(np.float32)


def preprocess_wav_audio(audio_bytes: bytes, settings: Settings) -> AudioPreprocessingResult:
    """Run in-memory DC removal, high-pass, noise reduction, VAD trimming, and safe normalization.

    Falls back to the original validated audio bytes if optional preprocessing fails or
    the input is not a standard PCM16 WAV stream. Raises SilentAudioError when VAD
    confidently detects silence/noise-only audio.
    """
    started = time.perf_counter()

    if not getattr(settings, "audio_preprocessing_enabled", True):
        return AudioPreprocessingResult(
            wav_bytes=audio_bytes,
            sample_rate=16000,
            duration_ms=0,
            speech_detected=True,
            preprocessed=False,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )

    try:
        samples, sample_rate = _decode_pcm16_wav(audio_bytes)
    except Exception:
        return AudioPreprocessingResult(
            wav_bytes=audio_bytes,
            sample_rate=16000,
            duration_ms=0,
            speech_detected=True,
            preprocessed=False,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )

    try:
        cleaned = remove_dc_offset(samples)
        cleaned = apply_highpass_filter(
            cleaned,
            sample_rate=sample_rate,
            cutoff_hz=getattr(settings, "audio_highpass_cutoff_hz", 80),
        )
        if getattr(settings, "audio_noise_reduction_enabled", True):
            cleaned = suppress_background_noise(
                cleaned,
                sample_rate=sample_rate,
                prop_decrease=getattr(settings, "audio_noise_reduction_prop_decrease", 0.75),
            )

        if getattr(settings, "audio_vad_enabled", True):
            vad = analyze_voice_activity(
                cleaned,
                sample_rate=sample_rate,
                silence_threshold_db=getattr(settings, "audio_vad_silence_threshold_db", -45.0),
                min_speech_ms=getattr(settings, "audio_vad_min_speech_ms", 120),
            )
            if not vad.has_speech:
                raise SilentAudioError("No clear speech detected in recording.")
            cleaned = cleaned[vad.start_sample : vad.end_sample]

        normalized = _safe_peak_normalize(
            cleaned,
            target_peak_dbfs=getattr(settings, "audio_target_peak_dbfs", -3.0),
        )
        encoded = _encode_pcm16_wav(normalized, sample_rate)
        duration_ms = int((normalized.size / sample_rate) * 1000.0)
        return AudioPreprocessingResult(
            wav_bytes=encoded,
            sample_rate=sample_rate,
            duration_ms=duration_ms,
            speech_detected=True,
            preprocessed=True,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )
    except SilentAudioError:
        raise
    except Exception:
        return AudioPreprocessingResult(
            wav_bytes=audio_bytes,
            sample_rate=sample_rate,
            duration_ms=int((samples.size / sample_rate) * 1000.0),
            speech_detected=True,
            preprocessed=False,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )


async def preprocess_wav_audio_async(
    audio_bytes: bytes,
    settings: Settings,
) -> AudioPreprocessingResult:
    """Offload CPU-bound audio preprocessing to a worker thread so FastAPI's event loop stays free."""
    return await asyncio.to_thread(preprocess_wav_audio, audio_bytes, settings)
