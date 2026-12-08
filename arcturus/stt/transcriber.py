"""Speech-to-text with local models on the CPU, through sherpa-onnx.

    transcribe(audio, language) -> text

`audio` is what Discord gives us and what /record saves: 48 kHz, stereo, 16-bit
PCM (bytes or an int16 array). arcturus.stt.audio converts it to 16 kHz mono
float32, which both models need.

- tr: ufakzeka-kulak, int8 TDT files, run exactly as its model card says:
  sherpa-onnx 1.13.8, input gain 8, nemo_transducer, 80 features, greedy search.
- en: Whisper base.en, int8, official sherpa-onnx export. No gain.

Models load once, on first use (thread-safe), and each language decodes one clip
at a time. Call configure() at start-up to apply .env settings.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import numpy as np
import sherpa_onnx

from arcturus.config import MODELS_DIR, SttSettings
from arcturus.stt import LANGUAGES
from arcturus.stt.audio import INPUT_CHANNELS, INPUT_RATE, MODEL_RATE, Audio, to_model_input

log = logging.getLogger(__name__)

# From the ufakzeka-kulak model card: "The input gain multiplies the samples before
# decoding; it is 8 for the shipped files." Turkish model only.
KULAK_GAIN = np.float32(8.0)

KULAK_DIR = MODELS_DIR / "kulak-tdt-int8"
KULAK_FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
WHISPER_DIR = MODELS_DIR / "whisper-base.en-int8"
WHISPER_FILES = ("base.en-encoder.int8.onnx", "base.en-decoder.int8.onnx", "base.en-tokens.txt")

_settings = SttSettings()
_recognizers: dict[str, sherpa_onnx.OfflineRecognizer] = {}
_load_lock = threading.Lock()
_decode_locks = {lang: threading.Lock() for lang in LANGUAGES}


def configure(settings: SttSettings) -> None:
    """Apply settings (threads, padding). Call before the first model loads."""
    global _settings
    _settings = settings


def _require(*paths: Path) -> None:
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Model files missing: "
            + ", ".join(missing)
            + ". Start the bot with --setup (or run tools/download_models.py) to install them."
        )


def _load(language: str) -> sherpa_onnx.OfflineRecognizer:
    if language == "tr":
        enc, dec, join, tok = (KULAK_DIR / name for name in KULAK_FILES)
        _require(enc, dec, join, tok)
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(enc),
            decoder=str(dec),
            joiner=str(join),
            tokens=str(tok),
            num_threads=_settings.threads,
            sample_rate=MODEL_RATE,
            feature_dim=80,
            decoding_method="greedy_search",
            model_type="nemo_transducer",
        )
    enc, dec, tok = (WHISPER_DIR / name for name in WHISPER_FILES)
    _require(enc, dec, tok)
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(enc),
        decoder=str(dec),
        tokens=str(tok),
        language="en",
        task="transcribe",
        num_threads=_settings.threads,
    )


def get_recognizer(language: str) -> sherpa_onnx.OfflineRecognizer:
    """Load a model once and cache it. Safe to call from any thread."""
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}, got {language!r}")
    with _load_lock:
        recognizer = _recognizers.get(language)
        if recognizer is None:
            start = time.perf_counter()
            recognizer = _load(language)
            _recognizers[language] = recognizer
            log.info("loaded %s model in %.2fs", language, time.perf_counter() - start)
        return recognizer


def transcribe(audio: Audio, language: str, *, sample_rate: int = INPUT_RATE, channels: int = INPUT_CHANNELS) -> str:
    """Audio plus language in, text out. Blocking (CPU-bound): call it off the event loop."""
    recognizer = get_recognizer(language)
    samples = to_model_input(audio, sample_rate, channels)
    if samples.size == 0:
        return ""

    if _settings.pad_ms:
        pad = np.zeros(MODEL_RATE * _settings.pad_ms // 1000, dtype=np.float32)
        samples = np.concatenate([pad, samples, pad])

    if language == "tr":
        samples = (samples * KULAK_GAIN).astype(np.float32)

    with _decode_locks[language]:
        stream = recognizer.create_stream()
        stream.accept_waveform(MODEL_RATE, samples)
        recognizer.decode_stream(stream)
        return stream.result.text.strip()
