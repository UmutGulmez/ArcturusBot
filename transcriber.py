"""Speech-to-text with local models on the CPU, through sherpa-onnx.

    transcribe(audio, language) -> text

`audio` is what Discord gives us and what /record saves: 48 kHz, stereo,
16-bit PCM (bytes or an int16 array). It is converted here to 16 kHz mono
float32, which both models need.

- tr: ufakzeka-kulak, int8 TDT files, run exactly as its model card says:
  sherpa-onnx 1.13.8, input gain 8, nemo_transducer, 80 features, greedy search.
- en: Whisper base.en, int8, official sherpa-onnx export. No gain.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from math import gcd
from typing import Dict, Union

import numpy as np
import sherpa_onnx
from scipy.signal import resample_poly

from paths import MODELS_DIR

log = logging.getLogger("transcriber")

LANGUAGES = ("tr", "en")
INPUT_RATE = 48000
INPUT_CHANNELS = 2
MODEL_RATE = 16000

# From the ufakzeka-kulak model card: "The input gain multiplies the samples before
# decoding; it is 8 for the shipped files." Turkish model only.
KULAK_GAIN = np.float32(8.0)

KULAK_DIR = MODELS_DIR / "kulak-tdt-int8"
WHISPER_DIR = MODELS_DIR / "whisper-base.en-int8"

Audio = Union[bytes, bytearray, memoryview, np.ndarray]

_recognizers: Dict[str, sherpa_onnx.OfflineRecognizer] = {}
_load_lock = threading.Lock()
_decode_locks = {lang: threading.Lock() for lang in LANGUAGES}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        log.warning("%s must be a whole number; using %d", name, default)
        return default


def _require(*paths) -> None:
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Model files missing: " + ", ".join(missing)
            + ". Start the bot with --setup (or run download_models.py) to install them."
        )


def _load(language: str) -> sherpa_onnx.OfflineRecognizer:
    threads = max(1, _env_int("STT_THREADS", 2))
    if language == "tr":
        enc, dec, join, tok = (KULAK_DIR / n for n in
                               ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"))
        _require(enc, dec, join, tok)
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(enc), decoder=str(dec), joiner=str(join), tokens=str(tok),
            num_threads=threads, sample_rate=MODEL_RATE, feature_dim=80,
            decoding_method="greedy_search", model_type="nemo_transducer",
        )
    enc, dec, tok = (WHISPER_DIR / n for n in
                     ("base.en-encoder.int8.onnx", "base.en-decoder.int8.onnx", "base.en-tokens.txt"))
    _require(enc, dec, tok)
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(enc), decoder=str(dec), tokens=str(tok),
        language="en", task="transcribe", num_threads=threads,
    )


def get_recognizer(language: str) -> sherpa_onnx.OfflineRecognizer:
    """Load a model once and cache it. Safe to call from any thread."""
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}, got {language!r}")
    with _load_lock:
        rec = _recognizers.get(language)
        if rec is None:
            start = time.perf_counter()
            rec = _load(language)
            _recognizers[language] = rec
            log.info("loaded %s model in %.2fs", language, time.perf_counter() - start)
        return rec


def to_model_input(audio: Audio, sample_rate: int = INPUT_RATE, channels: int = INPUT_CHANNELS) -> np.ndarray:
    """16-bit interleaved PCM -> 16 kHz mono float32 in [-1, 1)."""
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
        # Polyphase resampling with scipy's anti-aliasing FIR (48 kHz -> 16 kHz is exactly 1:3).
        x = resample_poly(x, MODEL_RATE // g, sample_rate // g)
    return np.ascontiguousarray(x, dtype=np.float32)


def transcribe(audio: Audio, language: str, *, sample_rate: int = INPUT_RATE,
               channels: int = INPUT_CHANNELS) -> str:
    """Audio plus language in, text out. Blocking (CPU-bound): call it off the event loop."""
    recognizer = get_recognizer(language)
    samples = to_model_input(audio, sample_rate, channels)
    if samples.size == 0:
        return ""

    pad_ms = max(0, _env_int("STT_PAD_MS", 0))
    if pad_ms:
        pad = np.zeros(MODEL_RATE * pad_ms // 1000, dtype=np.float32)
        samples = np.concatenate([pad, samples, pad])

    if language == "tr":
        samples = (samples * KULAK_GAIN).astype(np.float32)

    with _decode_locks[language]:
        stream = recognizer.create_stream()
        stream.accept_waveform(MODEL_RATE, samples)
        recognizer.decode_stream(stream)
        return stream.result.text.strip()
