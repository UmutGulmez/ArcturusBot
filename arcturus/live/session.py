"""LiveSession: one /start ... /stop run in one voice channel."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import wave
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import discord
from discord.ext import voice_recv

from arcturus.config import RECORDINGS_DIR, TRANSCRIPTS_DIR, LiveSettings
from arcturus.live.clip import Clip, Utterance
from arcturus.live.sink import LiveSink
from arcturus.live.worker import TranscriptionWorker
from arcturus.messages import MAX_MESSAGE, NO_MENTIONS
from arcturus.util import safe_filename
from arcturus.voice.pcm import BYTES_PER_SECOND, CHANNELS, FRAME_BYTES, SAMPLE_RATE, SAMPLE_WIDTH

log = logging.getLogger(__name__)

SEGMENT_INTERVAL = 0.1  # how often the silence timer checks the buffers
DRAIN_TIMEOUT = 120.0  # how long /stop waits for queued clips

ListenFn = Callable[[voice_recv.VoiceRecvClient, voice_recv.AudioSink], Awaitable[None]]


class LiveSession:
    """Owns the sink, the silence timer and the poster for one live run.

    Lifecycle (event loop): start() -> ... -> stop(reason).
    submit() may be called from any thread; handle_result()/handle_end() run on the worker thread.
    """

    def __init__(
        self,
        *,
        vc: voice_recv.VoiceRecvClient,
        voice_channel: Any,
        text_channel: discord.abc.Messageable,
        worker: TranscriptionWorker,
        language_of: Callable[[int], str],
        settings: LiveSettings,
        transcripts_dir: Path = TRANSCRIPTS_DIR,
        recordings_dir: Path = RECORDINGS_DIR,
    ) -> None:
        self.loop = asyncio.get_running_loop()
        self.vc = vc
        self.voice_channel = voice_channel
        self.text_channel = text_channel
        self.worker = worker
        self.language_of = language_of
        self.settings = settings
        self.max_bytes = max(FRAME_BYTES, int(settings.max_clip_s * BYTES_PER_SECOND) // FRAME_BYTES * FRAME_BYTES)
        self.min_bytes = int(settings.min_clip_s * BYTES_PER_SECOND)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = f"{safe_filename(voice_channel.name, unicode=True, fallback='channel')}_{stamp}"
        self.transcripts_dir = transcripts_dir
        self.transcript_path = transcripts_dir / f"{base}.txt"
        self.audio_dir: Path | None = (recordings_dir / "live" / base) if settings.save_audio else None

        self.sink = LiveSink(self)
        self._out: asyncio.Queue[str | None] = asyncio.Queue()
        self._poster: asyncio.Task | None = None
        self._segmenter: asyncio.Task | None = None
        self._stats_lock = threading.Lock()
        self.stats = {"queued": 0, "skipped": 0, "lines": 0, "empty": 0, "failed": 0}
        self._clip_no = 0
        self.stopping = False
        self.done = asyncio.Event()
        self.stop_reason = ""
        self.summary = ""

    # -- lifecycle (event loop) --

    async def start(self, listen: ListenFn) -> None:
        log.info(
            "live session config: %s; transcript %s; save audio: %s",
            self.settings,
            self.transcript_path,
            self.audio_dir or "off",
        )
        await asyncio.to_thread(self._write_header)
        # Listen first: if it fails, no background task has been created yet.
        # Clips that arrive before the poster exists just wait in self._out.
        await listen(self.vc, self.sink)
        self._poster = asyncio.create_task(self._post_loop())
        self._segmenter = asyncio.create_task(self._segment_loop())

    async def stop(self, reason: str) -> None:
        """Stop listening, flush buffers, leave, and wait for queued clips to be posted."""
        if self.stopping:
            await self.done.wait()
            return
        self.stopping = True
        self.stop_reason = reason
        log.info("stopping live session (%s)", reason)
        if self._segmenter:
            self._segmenter.cancel()
        try:
            if self.vc.is_listening():
                self.vc.stop_listening()
        except Exception:
            log.exception("stop_listening failed")
        # Wait until voice_recv's router has stopped writing, then process what's left.
        if not await asyncio.to_thread(self.sink.closed.wait, 5.0):
            log.warning("sink did not close within 5s; flushing anyway")
            self.sink.closed.set()
        self.sink.flush_all(reason)
        try:
            if self.vc.is_connected():
                await self.vc.disconnect(force=True)
        except Exception:
            log.exception("error while leaving the voice channel")
        log.info("left voice channel; waiting for %d queued clip(s)", self.worker.qsize())
        self.worker.submit_end(self)
        if self._poster:
            try:
                await asyncio.wait_for(asyncio.shield(self._poster), timeout=DRAIN_TIMEOUT)
            except TimeoutError:
                log.warning("transcripts still pending after %.0fs; giving up on the rest", DRAIN_TIMEOUT)
                self._poster.cancel()
        if self.sink.unattributed_packets:
            log.info("%d packet(s) had no known speaker and were dropped", self.sink.unattributed_packets)
        log.info("live session ended: %s", self.stats)
        self.done.set()

    async def _segment_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(SEGMENT_INTERVAL)
                self.sink.flush_idle(time.monotonic(), self.settings.silence_s)
        except asyncio.CancelledError:
            pass

    async def _post_loop(self) -> None:
        while True:
            line = await self._out.get()
            if line is None:
                return
            try:
                await self.text_channel.send(line[:MAX_MESSAGE], allowed_mentions=NO_MENTIONS)
            except discord.HTTPException as e:
                log.warning("could not post a transcript line: %s", e)

    # -- any thread --

    def submit(self, buf: Utterance, reason: str) -> None:
        """Queue a finished utterance for transcription (or drop it if too short)."""
        seconds = len(buf.pcm) / BYTES_PER_SECOND
        if len(buf.pcm) < self.min_bytes:
            with self._stats_lock:
                self.stats["skipped"] += 1
            log.info("skipped %.2fs clip from %s (< %.2fs, %s)", seconds, buf.name, self.settings.min_clip_s, reason)
            return
        clip = Clip(
            session=self,
            user_id=buf.user_id,
            name=buf.name,
            language=self.language_of(buf.user_id),
            pcm=bytes(buf.pcm),
            started_at=buf.started_at,
            seconds=seconds,
            reason=reason,
            enqueued=time.monotonic(),
        )
        with self._stats_lock:
            self.stats["queued"] += 1
        self.worker.submit(clip)
        log.info(
            "queued %.2fs clip from %s [%s] (cut: %s, %d packets); queue size %d",
            seconds,
            buf.name,
            clip.language,
            reason,
            buf.packets,
            self.worker.qsize(),
        )

    # -- worker thread --

    def handle_result(
        self, clip: Clip, text: str, processing_s: float, delay_s: float, error: BaseException | None
    ) -> None:
        log.info(
            "sentence from %s [%s]: clip %.2fs, processing %.2fs, queue delay %.2fs, cut %s, %d chars",
            clip.name,
            clip.language,
            clip.seconds,
            processing_s,
            delay_s,
            clip.reason,
            len(text),
        )
        if self.audio_dir is not None:
            self._save_clip(clip)
        with self._stats_lock:
            if error is not None:
                self.stats["failed"] += 1
                return
            if not text:
                self.stats["empty"] += 1
                return
            self.stats["lines"] += 1
        line = f"{clip.name}: {text}"
        try:
            with open(self.transcript_path, "a", encoding="utf-8") as f:
                f.write(f"[{clip.started_at:%H:%M:%S}] {line}\n")
        except OSError:
            log.exception("could not append to %s", self.transcript_path)
        self.loop.call_soon_threadsafe(self._out.put_nowait, line)

    def handle_end(self) -> None:
        self.loop.call_soon_threadsafe(self._out.put_nowait, None)

    def _write_header(self) -> None:
        self.transcripts_dir.mkdir(parents=True, exist_ok=True)
        with open(self.transcript_path, "a", encoding="utf-8") as f:
            f.write(
                f"# Live transcript of #{self.voice_channel.name} "
                f"({getattr(self.voice_channel, 'guild', None)}), started {datetime.now():%Y-%m-%d %H:%M:%S}\n"
            )

    def _save_clip(self, clip: Clip) -> None:
        assert self.audio_dir is not None
        try:
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            with self._stats_lock:
                self._clip_no += 1
                n = self._clip_no
            name = safe_filename(clip.name, unicode=True, fallback="channel")
            path = self.audio_dir / f"{n:04d}_{name}_{clip.started_at:%H%M%S}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(CHANNELS)
                w.setsampwidth(SAMPLE_WIDTH)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(clip.pcm)
        except Exception:
            log.exception("could not save debug audio for a clip from %s", clip.name)
