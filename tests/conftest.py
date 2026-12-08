"""Shared test helpers. Tests need no network, Discord connection, token or downloaded models."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from arcturus.voice.pcm import FRAME_BYTES, SAMPLE_RATE


def make_user(user_id: int, name: str, display_name: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=user_id, name=name, display_name=display_name or name)


def voice_data(pcm: bytes) -> SimpleNamespace:
    """What voice_recv passes to AudioSink.write()."""
    return SimpleNamespace(pcm=pcm)


def tone_frame(freq: float = 440.0, amplitude: int = 8000) -> bytes:
    """One 20 ms stereo 48 kHz int16 frame of a sine tone."""
    n = FRAME_BYTES // 4
    t = np.arange(n) / SAMPLE_RATE
    mono = (amplitude * np.sin(2 * np.pi * freq * t)).astype("<i2")
    return np.repeat(mono, 2).tobytes()


@pytest.fixture
def frame() -> bytes:
    return tone_frame()
