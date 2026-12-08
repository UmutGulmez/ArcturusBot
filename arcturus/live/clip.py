"""Data passed between the voice thread, the event loop and the worker thread."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from arcturus.live.session import LiveSession


class Utterance:
    """Audio collected from one user since their last cut (the sink's per-user buffer)."""

    __slots__ = ("user_id", "name", "pcm", "started_at", "last_packet", "packets")

    def __init__(self, user_id: int, name: str, now: float) -> None:
        self.user_id = user_id
        self.name = name
        self.pcm = bytearray()
        self.started_at = datetime.now()
        self.last_packet = now  # time.monotonic() of the latest packet
        self.packets = 0


@dataclass
class Clip:
    """A finished utterance waiting for (or going through) transcription."""

    session: LiveSession
    user_id: int
    name: str
    language: str
    pcm: bytes
    started_at: datetime
    seconds: float
    reason: str  # why it was cut: silence, max-length, user-left, stop, disconnected
    enqueued: float  # time.monotonic()
