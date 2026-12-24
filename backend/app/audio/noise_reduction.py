"""Lightweight CPU-based noise reduction primitives (DC removal, high-pass, spectral gating)."""

from __future__ import annotations

from functools import lru_cache

import noisereduce as nr
import numpy as np
from scipy.signal import butter, sosfiltfilt


@lru_cache(maxsize=32)
def _highpass_sos(sample_rate: int, cutoff_hz: int) -> np.ndarray:
    nyquist = 0.5 * sample_rate
    norm_cutoff = min(max(cutoff_hz / nyquist, 0.001), 0.95)
    return butter(2, norm_cutoff, btype="highpass", output="sos")


def remove_dc_offset(samples: np.ndarray) -> np.ndarray:
    """Remove DC bias by subtracting the mean amplitude."""
    if samples.size == 0:
        return samples
    return samples - np.mean(samples, dtype=np.float64)


def apply_highpass_filter(
    samples: np.ndarray,
    sample_rate: int,
    cutoff_hz: int = 80,
) -> np.ndarray:
    """Apply a zero-phase 2nd-order Butterworth high-pass filter to attenuate hum/rumble/AC."""
    if samples.size < 16 or sample_rate <= 0:
        return samples
    sos = _highpass_sos(sample_rate, cutoff_hz)
    return sosfiltfilt(sos, samples).astype(np.float32)


def suppress_background_noise(
    samples: np.ndarray,
    sample_rate: int,
    *,
    prop_decrease: float = 0.75,
) -> np.ndarray:
    """Suppress stationary and non-stationary background noise while preserving speech."""
    # Skip spectral gating on very short clips (< ~32ms at 16kHz) to protect short words.
    if samples.size < 512 or prop_decrease <= 0.0:
        return samples
    # If signal is near-zero everywhere, skip reduction to avoid NaN/divide-by-zero.
    if float(np.max(np.abs(samples))) < 1e-6:
        return samples

    reduced = nr.reduce_noise(
        y=samples,
        sr=sample_rate,
        stationary=False,
        prop_decrease=prop_decrease,
        n_fft=min(512, samples.size),
    )
    return np.nan_to_num(reduced, nan=0.0, posinf=1.0, neginf=-1.0).astype(np.float32)
