"""Convert Discord audio (48 kHz, stereo, 16-bit PCM) to model input (16 kHz, mono, float32)."""

from __future__ import annotations

from math import gcd

import numpy as np
from scipy.signal import resample_poly

INPUT_RATE = 48000
INPUT_CHANNELS = 2
MODEL_RATE = 16000

Audio = bytes | bytearray | memoryview | np.ndarray


def to_model_input(audio: Audio, sample_rate: int = INPUT_RATE, channels: int = INPUT_CHANNELS) -> np.ndarray:
    """16-bit interleaved PCM -> 16 kHz mono float32 in [-1, 1).

    int16 -> float32 (/32768), average the channels, then polyphase resampling with
    scipy's anti-aliasing FIR (48 kHz -> 16 kHz is exactly 1:3).
    """
    if isinstance(audio, (bytes, bytearray, memoryview)):
        x = np.frombuffer(audio, dtype="<i2")
    else:
        x = np.asarray(audio)
    if x.dtype == np.int16:
        x = x.astype(np.float32) / np.float32(32768.0)
    else:
        x = x.astype(np.float32, copy=False)
    if channels > 1:
        x = x[: len(x) - len(x) % channels].reshape(-1, channels).mean(axis=1)
    if sample_rate != MODEL_RATE:
        g = gcd(MODEL_RATE, sample_rate)
        x = resample_poly(x, MODEL_RATE // g, sample_rate // g)
    return np.ascontiguousarray(x, dtype=np.float32)
