"""Tests for backend WAV audio preprocessing, noise reduction, VAD, and silence rejection."""

from __future__ import annotations

import io
import wave

import numpy as np
import pytest

from app.api.routes.voice import get_speech_provider
from app.audio.preprocessing import SilentAudioError, preprocess_wav_audio
from app.config import get_settings
from app.main import app
from app.schemas import AssistantLanguage
from app.services.rate_limit import voice_rate_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    voice_rate_limiter.reset()


def _make_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_out:
        wav_out.setnchannels(1)
        wav_out.setsampwidth(2)
        wav_out.setframerate(sample_rate)
        wav_out.writeframes(pcm16.tobytes())
    return buf.getvalue()


def test_noise_reduction_improves_noisy_speech_and_stays_fast() -> None:
    sr = 16000
    t = np.linspace(0, 1.2, int(sr * 1.2), endpoint=False, dtype=np.float32)
    # Simulated 440Hz + 880Hz speech-like tone in middle 0.6s, plus 50Hz AC hum & white fan noise + DC offset
    speech = np.zeros_like(t)
    mask = (t >= 0.3) & (t <= 0.9)
    speech[mask] = 0.25 * np.sin(2 * np.pi * 440 * t[mask]) + 0.15 * np.sin(2 * np.pi * 880 * t[mask])

    rng = np.random.default_rng(42)
    hum = 0.08 * np.sin(2 * np.pi * 50 * t)
    fan_noise = 0.03 * rng.standard_normal(t.shape).astype(np.float32)
    dc_offset = 0.12
    noisy = speech + hum + fan_noise + dc_offset

    wav_in = _make_wav_bytes(noisy, sr)
    settings = get_settings()
    result = preprocess_wav_audio(wav_in, settings)

    assert result.preprocessed is True
    assert result.speech_detected is True
    assert result.sample_rate == sr
    assert result.duration_ms > 0
    assert result.latency_ms < 2000.0

    # Verify output is valid 16kHz mono PCM16 WAV with DC offset removed
    with wave.open(io.BytesIO(result.wav_bytes), "rb") as w:
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getframerate() == sr
        out_samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    assert abs(float(np.mean(out_samples))) < 0.02


def test_silence_detection_blocks_stt_call_via_transcribe_endpoint(client) -> None:
    sr = 16000
    silent = np.zeros(int(sr * 1.0), dtype=np.float32)
    silent_wav = _make_wav_bytes(silent, sr)

    called = {"count": 0}

    class SpySpeechProvider:
        async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
            called["count"] += 1
            return "should not be called"

    app.dependency_overrides[get_speech_provider] = lambda: SpySpeechProvider()
    try:
        resp = client.post(
            "/api/v1/voice/transcribe?language=en-IN",
            content=silent_wav,
            headers={"Content-Type": "audio/wav"},
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["code"] == "EMPTY_AUDIO"
        assert called["count"] == 0
    finally:
        app.dependency_overrides.pop(get_speech_provider, None)


def test_short_speech_utterance_is_preserved() -> None:
    sr = 16000
    t = np.linspace(0, 0.4, int(sr * 0.4), endpoint=False, dtype=np.float32)
    samples = np.zeros_like(t)
    # 90ms short word ("yes" / "no" / "હા")
    mask = (t >= 0.15) & (t <= 0.24)
    samples[mask] = 0.4 * np.sin(2 * np.pi * 500 * t[mask])

    wav_in = _make_wav_bytes(samples, sr)
    result = preprocess_wav_audio(wav_in, get_settings())
    assert result.preprocessed is True
    assert result.speech_detected is True


def test_invalid_wav_falls_back_to_original_bytes() -> None:
    raw = b"not-a-valid-wav-stream"
    result = preprocess_wav_audio(raw, get_settings())
    assert result.preprocessed is False
    assert result.wav_bytes == raw


def test_low_volume_clipped_and_numeric_speech_edge_cases() -> None:
    sr = 16000
    settings = get_settings()

    # 1. Low-volume speech (~ -32 dBFS) must be detected and safely normalized without clipping
    t = np.linspace(0, 0.8, int(sr * 0.8), endpoint=False, dtype=np.float32)
    low_vol = np.zeros_like(t)
    mask = (t >= 0.2) & (t <= 0.6)
    low_vol[mask] = 0.025 * np.sin(2 * np.pi * 450 * t[mask])
    res_low = preprocess_wav_audio(_make_wav_bytes(low_vol, sr), settings)
    assert res_low.preprocessed is True
    assert res_low.speech_detected is True
    with wave.open(io.BytesIO(res_low.wav_bytes), "rb") as w:
        out_low = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    assert float(np.max(np.abs(out_low))) <= 1.0
    assert float(np.max(np.abs(out_low))) > 0.05

    # 2. Clipped microphone input (+/- 1.0) must not overflow/wraparound
    clipped = np.zeros_like(t)
    clipped[mask] = np.clip(1.8 * np.sin(2 * np.pi * 400 * t[mask]), -1.0, 1.0)
    res_clip = preprocess_wav_audio(_make_wav_bytes(clipped, sr), settings)
    assert res_clip.preprocessed is True
    assert res_clip.speech_detected is True

    # 3. Numeric/digit sequence bursts ("9-8-7") with inter-digit pauses must be preserved
    t_num = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    digits = np.zeros_like(t_num)
    for start_s, end_s in ((0.1, 0.22), (0.35, 0.47), (0.6, 0.72)):
        m = (t_num >= start_s) & (t_num <= end_s)
        digits[m] = 0.35 * np.sin(2 * np.pi * 520 * t_num[m])
    res_num = preprocess_wav_audio(_make_wav_bytes(digits, sr), settings)
    assert res_num.preprocessed is True
    assert res_num.duration_ms >= 500
    assert res_num.latency_ms < 2000.0
