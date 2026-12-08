"""Live transcription: per-user audio buffers, sentence cuts, one transcription worker.

Threads involved:
- voice_recv's packet-router thread calls LiveSink.write() for every 20 ms frame.
  It only appends bytes under a short lock; nothing slow happens there.
- The asyncio event loop runs a 100 ms "segmenter" task that ends sentences after
  LIVE_SILENCE_MS without packets (Discord sends nothing during silence, so the
  voice callback alone can't notice a sentence ended), and a poster task that
  sends finished lines to Discord in order.
- One TranscriptionWorker thread takes clips from a queue.Queue and runs the
  model, so neither the voice callback nor the event loop ever waits for it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import re
import threading
import time
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import discord
from discord.ext import voice_recv
from discord.opus import Decoder as OpusDecoder

import transcriber
from paths import RECORDINGS_DIR, TRANSCRIPTS_DIR

log = logging.getLogger("live")

CHANNELS = OpusDecoder.CHANNELS
SAMPLE_WIDTH = OpusDecoder.SAMPLE_SIZE // OpusDecoder.CHANNELS
SAMPLE_RATE = OpusDecoder.SAMPLING_RATE
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH
FRAME_BYTES = OpusDecoder.FRAME_SIZE  # 20 ms

NO_MENTIONS = discord.AllowedMentions.none()
MAX_MESSAGE = 2000
SEGMENT_INTERVAL = 0.1
DRAIN_TIMEOUT = 120.0


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number; using %s", name, raw, default)
        return default
    if value < 0:
        log.warning("%s must not be negative; using %s", name, default)
        return default
    return value


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _safe(name: str) -> str:
    # \w keeps Unicode letters (ş, ğ, ı...), which Windows file names allow.
    return re.sub(r"[^\w.-]+", "_", name).strip("._") or "channel"


@dataclass(frozen=True)
class LiveConfig:
    silence_s: float = 0.7    # end a sentence after this long without packets
    max_clip_s: float = 15.0  # force a cut at this length
    min_clip_s: float = 0.5   # drop clips shorter than this
    save_audio: bool = False  # debug: also save each clip as a WAV

    @classmethod
    def from_env(cls) -> "LiveConfig":
        return cls(
            silence_s=_env_float("LIVE_SILENCE_MS", 700) / 1000,
            max_clip_s=max(1.0, _env_float("LIVE_MAX_CLIP_S", 15.0)),
            min_clip_s=_env_float("LIVE_MIN_CLIP_S", 0.5),
            save_audio=_env_bool("LIVE_SAVE_AUDIO"),
        )


@dataclass
class Clip:
    session: "LiveSession"
    user_id: int
    name: str
    language: str
    pcm: bytes
    started_at: datetime
    seconds: float
    reason: str
    enqueued: float  # time.monotonic()


class _Buffer:
    __slots__ = ("user_id", "name", "pcm", "started_at", "last_packet", "packets")

    def __init__(self, user_id: int, name: str, now: float) -> None:
        self.user_id = user_id
        self.name = name
        self.pcm = bytearray()
        self.started_at = datetime.now()
        self.last_packet = now
        self.packets = 0


# ------------------------------------------------------------------------ worker


class TranscriptionWorker:
    """One background thread; transcribes clips in the order they were queued."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[object]" = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._thread.start()

    def qsize(self) -> int:
        return self._queue.qsize()

    def submit(self, clip: Clip) -> None:
        self._queue.put(clip)

    def submit_end(self, session: "LiveSession") -> None:
        """Marker: everything queued for `session` before this has been handled."""
        self._queue.put(("end", session))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if isinstance(item, tuple):
                    item[1].handle_end()
                    continue
                clip: Clip = item  # type: ignore[assignment]
                start = time.monotonic()
                delay = start - clip.enqueued
                try:
                    text = transcriber.transcribe(clip.pcm, clip.language)
                    error = None
                except Exception as e:
                    log.exception("transcription failed for a clip from %s", clip.name)
                    text, error = "", e
                clip.session.handle_result(clip, text, time.monotonic() - start, delay, error)
            except Exception:
                log.exception("transcription worker error")


# -------------------------------------------------------------------------- sink


class LiveSink(voice_recv.AudioSink):
    def __init__(self, session: "LiveSession") -> None:
        super().__init__()
        self.session = session
        self._buffers: Dict[int, _Buffer] = {}
        self._lock = threading.Lock()
        self.unattributed_packets = 0
        self.closed = threading.Event()

    def wants_opus(self) -> bool:
        return False

    def write(self, user: Optional[discord.abc.User], data: voice_recv.VoiceData) -> None:
        # voice_recv's router thread: append and return. Never block here.
        pcm = data.pcm
        if not pcm:
            return
        now = time.monotonic()
        full: Optional[_Buffer] = None
        with self._lock:
            if self.closed.is_set():
                return
            if user is None:
                self.unattributed_packets += 1
                return
            buf = self._buffers.get(user.id)
            if buf is None:
                name = getattr(user, "display_name", None) or user.name
                buf = self._buffers[user.id] = _Buffer(user.id, name, now)
            buf.pcm += pcm
            buf.last_packet = now
            buf.packets += 1
            if len(buf.pcm) >= self.session.max_bytes:
                full = self._buffers.pop(user.id)
        if full is not None:
            self.session.submit(full, "max-length")

    def flush_idle(self, now: float, silence_s: float) -> None:
        with self._lock:
            idle = [uid for uid, b in self._buffers.items() if now - b.last_packet >= silence_s]
            bufs = [self._buffers.pop(uid) for uid in idle]
        for buf in bufs:
            self.session.submit(buf, "silence")

    def flush_user(self, user_id: int, reason: str) -> None:
        with self._lock:
            buf = self._buffers.pop(user_id, None)
        if buf is not None:
            self.session.submit(buf, reason)

    def flush_all(self, reason: str) -> None:
        with self._lock:
            bufs = list(self._buffers.values())
            self._buffers.clear()
        for buf in bufs:
            self.session.submit(buf, reason)

    def cleanup(self) -> None:
        # Called by voice_recv when listening stops. Buffers are kept for the final flush.
        self.closed.set()


# ----------------------------------------------------------------------- session


class LiveSession:
    def __init__(self, *, vc: voice_recv.VoiceRecvClient, voice_channel: discord.abc.GuildChannel,
                 text_channel: discord.abc.Messageable, worker: TranscriptionWorker,
                 language_of: Callable[[int], str], config: LiveConfig) -> None:
        self.loop = asyncio.get_running_loop()
        self.vc = vc
        self.voice_channel = voice_channel
        self.text_channel = text_channel
        self.worker = worker
        self.language_of = language_of
        self.config = config
        self.max_bytes = max(FRAME_BYTES, int(config.max_clip_s * BYTES_PER_SECOND) // FRAME_BYTES * FRAME_BYTES)
        self.min_bytes = int(config.min_clip_s * BYTES_PER_SECOND)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = f"{_safe(voice_channel.name)}_{stamp}"
        self.transcript_path: Path = TRANSCRIPTS_DIR / f"{base}.txt"
        self.audio_dir: Optional[Path] = (RECORDINGS_DIR / "live" / base) if config.save_audio else None

        self.sink = LiveSink(self)
        self._out: "asyncio.Queue[Optional[str]]" = asyncio.Queue()
        self._poster: Optional[asyncio.Task] = None
        self._segmenter: Optional[asyncio.Task] = None
        self._stats_lock = threading.Lock()
        self.stats = {"queued": 0, "skipped": 0, "lines": 0, "empty": 0, "failed": 0}
        self._clip_no = 0
        self.stopping = False
        self.done = asyncio.Event()
        self.stop_reason = ""
        self.summary = ""

    # -- lifecycle (event loop) --

    async def start(self, listen: Callable) -> None:
        log.info("live session config: %s; transcript %s; save audio: %s",
                 self.config, self.transcript_path, self.audio_dir or "off")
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
            except asyncio.TimeoutError:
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
                self.sink.flush_idle(time.monotonic(), self.config.silence_s)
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

    def submit(self, buf: _Buffer, reason: str) -> None:
        seconds = len(buf.pcm) / BYTES_PER_SECOND
        if len(buf.pcm) < self.min_bytes:
            with self._stats_lock:
                self.stats["skipped"] += 1
            log.info("skipped %.2fs clip from %s (< %.2fs, %s)", seconds, buf.name, self.config.min_clip_s, reason)
            return
        clip = Clip(session=self, user_id=buf.user_id, name=buf.name, language=self.language_of(buf.user_id),
                    pcm=bytes(buf.pcm), started_at=buf.started_at, seconds=seconds, reason=reason,
                    enqueued=time.monotonic())
        with self._stats_lock:
            self.stats["queued"] += 1
        self.worker.submit(clip)
        log.info("queued %.2fs clip from %s [%s] (cut: %s, %d packets); queue size %d",
                 seconds, buf.name, clip.language, reason, buf.packets, self.worker.qsize())

    # -- worker thread --

    def handle_result(self, clip: Clip, text: str, processing_s: float, delay_s: float,
                      error: Optional[BaseException]) -> None:
        log.info("sentence from %s [%s]: clip %.2fs, processing %.2fs, queue delay %.2fs, cut %s, %d chars",
                 clip.name, clip.language, clip.seconds, processing_s, delay_s, clip.reason, len(text))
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
        TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
        with open(self.transcript_path, "a", encoding="utf-8") as f:
            f.write(f"# Live transcript of #{self.voice_channel.name} "
                    f"({getattr(self.voice_channel, 'guild', None)}), started {datetime.now():%Y-%m-%d %H:%M:%S}\n")

    def _save_clip(self, clip: Clip) -> None:
        try:
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            with self._stats_lock:
                self._clip_no += 1
                n = self._clip_no
            path = self.audio_dir / f"{n:04d}_{_safe(clip.name)}_{clip.started_at:%H%M%S}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(CHANNELS)
                w.setsampwidth(SAMPLE_WIDTH)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(clip.pcm)
        except Exception:
            log.exception("could not save debug audio for a clip from %s", clip.name)
