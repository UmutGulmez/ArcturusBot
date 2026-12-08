"""Speech-to-text for the Discord commands, as an optional feature.

The STT stack (sherpa-onnx, numpy, scipy) is imported defensively: if it is broken,
/record keeps working and the transcription features report why they're unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import time
import wave
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from arcturus.messages import MAX_MESSAGE, NO_MENTIONS
from arcturus.storage import UserLanguages
from arcturus.voice.recorder import PerSpeakerWaveSink

log = logging.getLogger(__name__)

try:
    from arcturus.stt import transcriber

    IMPORT_ERROR: BaseException | None = None
except Exception as e:  # keep /record working even if the STT stack is broken
    transcriber = None  # type: ignore[assignment]
    IMPORT_ERROR = e


def available() -> bool:
    return transcriber is not None


def transcribe_wav(path: Path, language: str) -> str:
    """Blocking: read a /record WAV and transcribe it. Run via asyncio.to_thread."""
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        pcm = w.readframes(w.getnframes())
    return transcriber.transcribe(pcm, language, sample_rate=rate, channels=channels)


async def post_transcripts(
    send: Callable[..., Awaitable[object]], sink: PerSpeakerWaveSink, languages: UserLanguages
) -> None:
    """Post one `name (lang): text` message per /record speaker.

    `send` is an interaction followup's send (works even without channel permissions).
    """
    if not sink.tracks:
        return
    if not available():
        await send(f"Transcription unavailable: {IMPORT_ERROR}", allowed_mentions=NO_MENTIONS)
        return
    for track in sink.tracks.values():
        language = languages.get(track.user_id)
        if track.all_silent:
            text = "(only silence received; not transcribed)"
            log.info("transcript %s: skipped, all frames silent", track.path.name)
        else:
            start = time.perf_counter()
            try:
                text = await asyncio.to_thread(transcribe_wav, track.path, language)
            except Exception as e:
                log.exception("transcription failed for %s", track.path.name)
                text = f"(transcription failed: {type(e).__name__}: {e})"
            else:
                log.info(
                    "transcript %s [%s]: %.2fs audio, %.2fs processing, %d chars",
                    track.path.name,
                    language,
                    track.seconds,
                    time.perf_counter() - start,
                    len(text),
                )
                text = text or "(no speech recognized)"
        line = f"{track.display_name} ({language}): {text}"
        await send(line[:MAX_MESSAGE], allowed_mentions=NO_MENTIONS)


async def preload_models(languages: Iterable[str]) -> None:
    """Load the installed models in the background so the first transcript isn't slowed by loading."""
    for language in languages:
        try:
            await asyncio.to_thread(transcriber.get_recognizer, language)
        except Exception as e:
            log.error("could not load the %s model: %s", language, e)
