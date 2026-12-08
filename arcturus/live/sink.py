"""LiveSink: per-user audio buffers fed by voice_recv's router thread."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import discord
from discord.ext import voice_recv

from arcturus.live.clip import Utterance

if TYPE_CHECKING:
    from arcturus.live.session import LiveSession


class LiveSink(voice_recv.AudioSink):
    """Appends each user's audio to their buffer and hands finished buffers to the session.

    write() runs on voice_recv's router thread and never blocks: it appends under a
    short lock, and only cuts a buffer itself when it reaches the maximum length.
    Silence cuts come from flush_idle(), called by the session's timer.
    """

    def __init__(self, session: LiveSession) -> None:
        super().__init__()
        self.session = session
        self._buffers: dict[int, Utterance] = {}
        self._lock = threading.Lock()
        self.unattributed_packets = 0
        self.closed = threading.Event()

    def wants_opus(self) -> bool:
        return False

    def write(self, user: discord.abc.User | None, data: voice_recv.VoiceData) -> None:
        pcm = data.pcm
        if not pcm:
            return
        now = time.monotonic()
        full: Utterance | None = None
        with self._lock:
            if self.closed.is_set():
                return
            if user is None:
                self.unattributed_packets += 1
                return
            buf = self._buffers.get(user.id)
            if buf is None:
                name = getattr(user, "display_name", None) or user.name
                buf = self._buffers[user.id] = Utterance(user.id, name, now)
            buf.pcm += pcm
            buf.last_packet = now
            buf.packets += 1
            if len(buf.pcm) >= self.session.max_bytes:
                full = self._buffers.pop(user.id)
        if full is not None:
            self.session.submit(full, "max-length")

    def flush_idle(self, now: float, silence_s: float) -> None:
        """Cut every buffer that has had no packets for `silence_s`."""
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
