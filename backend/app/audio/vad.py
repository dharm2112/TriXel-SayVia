"""Lightweight energy-based Voice Activity Detection (VAD) and silence trimming."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class VadAnalysis:
    has_speech: bool
    start_sample: int
    end_sample: int
    speech_duration_ms: float


def analyze_voice_activity(
    samples: np.ndarray,
    sample_rate: int,
    *,
    silence_threshold_db: float = -45.0,
    min_speech_ms: int = 120,
    pad_ms: int = 120,
) -> VadAnalysis:
    """Detect active speech frames and compute padded trim boundaries.

    Preserves short utterances (yes, no, numbers, names) using a high-SNR short-burst
    criterion alongside adaptive noise-floor thresholding.
    """
    if samples.size == 0 or sample_rate <= 0:
        return VadAnalysis(has_speech=False, start_sample=0, end_sample=0, speech_duration_ms=0.0)

    frame_len = max(1, int(sample_rate * 0.02))  # 20 ms
    hop_len = max(1, int(sample_rate * 0.01))    # 10 ms

    if samples.size < frame_len:
        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        db = 20.0 * np.log10(rms + 1e-10)
        has_speech = db >= silence_threshold_db
        dur_ms = (samples.size / sample_rate) * 1000.0
        return VadAnalysis(
            has_speech=has_speech,
            start_sample=0,
            end_sample=samples.size,
            speech_duration_ms=dur_ms if has_speech else 0.0,
        )

    num_frames = 1 + (samples.size - frame_len) // hop_len
    frame_dbs = np.empty(num_frames, dtype=np.float64)
    for idx in range(num_frames):
        start = idx * hop_len
        frame = samples[start : start + frame_len].astype(np.float64)
        rms = float(np.sqrt(np.mean(frame * frame)))
        frame_dbs[idx] = 20.0 * np.log10(rms + 1e-10)

    # Estimate noise floor from the quietest 20% of frames; require speech to exceed both
    # the absolute silence_threshold_db and noise_floor + 8 dB (if noise floor is audible).
    noise_floor_db = float(np.percentile(frame_dbs, 20))
    adaptive_threshold_db = max(silence_threshold_db, noise_floor_db + 8.0)

    active = frame_dbs >= adaptive_threshold_db
    active_count = int(np.sum(active))
    hop_ms = (hop_len / sample_rate) * 1000.0
    speech_duration_ms = active_count * hop_ms

    # Allow short high-SNR utterances (>= 60 ms at >= adaptive_threshold_db + 8 dB)
    high_snr_count = int(np.sum(frame_dbs >= (adaptive_threshold_db + 8.0)))
    has_speech = (speech_duration_ms >= min_speech_ms) or (high_snr_count * hop_ms >= 60.0)

    if not has_speech:
        return VadAnalysis(
            has_speech=False,
            start_sample=0,
            end_sample=0,
            speech_duration_ms=0.0,
        )

    active_indices = np.flatnonzero(active)
    pad_samples = int((pad_ms / 1000.0) * sample_rate)
    first_sample = max(0, int(active_indices[0]) * hop_len - pad_samples)
    last_sample = min(samples.size, int(active_indices[-1]) * hop_len + frame_len + pad_samples)

    return VadAnalysis(
        has_speech=True,
        start_sample=first_sample,
        end_sample=last_sample,
        speech_duration_ms=speech_duration_ms,
    )
