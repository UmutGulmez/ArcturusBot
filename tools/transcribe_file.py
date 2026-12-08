"""Transcribe a WAV file (e.g. one from recordings/) and print the result.

python tools/transcribe_file.py recordings/name_20261208-011232.wav --lang tr
python tools/transcribe_file.py name_20261208-011232.wav --lang en   # looks in recordings/ too
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `arcturus` importable

from arcturus.config import RECORDINGS_DIR, SttSettings, load_env_file  # noqa: E402


def resolve(path_arg: str) -> Path:
    path = Path(path_arg)
    if path.is_file():
        return path
    candidate = RECORDINGS_DIR / path_arg
    if candidate.is_file():
        return candidate
    raise SystemExit(f"File not found: {path_arg} (also looked in {RECORDINGS_DIR})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe a WAV file with the local models.")
    parser.add_argument("wav", help="WAV file (16-bit PCM). A bare name is looked up in recordings/.")
    parser.add_argument("--lang", choices=["tr", "en"], default="tr", help="tr (default) or en")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING)
    load_env_file()  # STT_THREADS / STT_PAD_MS, if set
    from arcturus.stt import transcriber

    transcriber.configure(SttSettings.from_env())

    path = resolve(args.wav)
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise SystemExit(f"{path.name}: only 16-bit PCM WAV is supported (got {w.getsampwidth() * 8}-bit)")
        rate, channels = w.getframerate(), w.getnchannels()
        pcm = w.readframes(w.getnframes())
    duration = len(pcm) / (rate * channels * 2)

    start = time.perf_counter()
    transcriber.get_recognizer(args.lang)
    load_s = time.perf_counter() - start

    start = time.perf_counter()
    text = transcriber.transcribe(pcm, args.lang, sample_rate=rate, channels=channels)
    proc_s = time.perf_counter() - start

    print(f"file:            {path}")
    print(f"language:        {args.lang}")
    print(f"audio duration:  {duration:.2f} s ({rate} Hz, {channels} ch)")
    print(f"model load:      {load_s:.2f} s")
    if duration:
        print(f"processing time: {proc_s:.2f} s (real-time factor {proc_s / duration:.3f})")
    else:
        print(f"processing time: {proc_s:.2f} s")
    print(f"text:            {text if text else '(no speech recognized)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
