import numpy as np
import pytest

from arcturus.stt.audio import MODEL_RATE, to_model_input


def stereo_pcm(left: np.ndarray, right: np.ndarray) -> bytes:
    return np.stack([left, right], axis=1).astype("<i2").tobytes()


def test_one_second_of_48k_stereo_becomes_16k_mono_float32():
    pcm = stereo_pcm(np.zeros(48000), np.zeros(48000))
    out = to_model_input(pcm)
    assert out.dtype == np.float32
    assert out.shape == (MODEL_RATE,)


def test_int16_is_scaled_to_minus_one_one():
    full = np.full(4800, -32768)
    out = to_model_input(stereo_pcm(full, full), sample_rate=16000)  # no resampling
    assert out.min() == pytest.approx(-1.0)


def test_channels_are_averaged():
    left = np.full(4800, 16384)
    right = np.full(4800, -16384)
    out = to_model_input(stereo_pcm(left, right), sample_rate=16000)
    assert np.abs(out).max() == pytest.approx(0.0)


def test_resampling_keeps_the_tone_frequency():
    t = np.arange(48000) / 48000
    tone = (10000 * np.sin(2 * np.pi * 1000 * t)).astype(np.int16)
    out = to_model_input(stereo_pcm(tone, tone))
    spectrum = np.abs(np.fft.rfft(out))
    peak_hz = np.argmax(spectrum) * MODEL_RATE / len(out)
    assert peak_hz == pytest.approx(1000, abs=2)


def test_accepts_int16_array_and_empty_input():
    assert to_model_input(np.zeros(96000, dtype=np.int16)).shape == (MODEL_RATE,)
    assert to_model_input(b"").size == 0
