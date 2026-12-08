"""TranscriptionWorker: one background thread that transcribes clips in queue order."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from arcturus.live.clip import Clip

if TYPE_CHECKING:
    from arcturus.live.session import LiveSession

log = logging.getLogger(__name__)

TranscribeFn = Callable[[bytes, str], str]


class TranscriptionWorker:
    """Runs `transcribe(pcm, language)` for each queued clip on a single daemon thread.

    One thread keeps CPU use predictable; the models are fast enough (well under
    real time) that a single worker keeps up with a voice channel.
    """

    def __init__(self, transcribe: TranscribeFn) -> None:
        self._transcribe = transcribe
        self._queue: queue.Queue[Clip | tuple[str, LiveSession]] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._thread.start()

    def qsize(self) -> int:
        return self._queue.qsize()

    def submit(self, clip: Clip) -> None:
        self._queue.put(clip)

    def submit_end(self, session: LiveSession) -> None:
        """Marker: everything queued for `session` before this has been handled."""
        self._queue.put(("end", session))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if isinstance(item, tuple):
                    item[1].handle_end()
                    continue
                start = time.monotonic()
                delay = start - item.enqueued
                try:
                    text = self._transcribe(item.pcm, item.language)
                    error = None
                except Exception as e:
                    log.exception("transcription failed for a clip from %s", item.name)
                    text, error = "", e
                item.session.handle_result(item, text, time.monotonic() - start, delay, error)
            except Exception:
                log.exception("transcription worker error")
