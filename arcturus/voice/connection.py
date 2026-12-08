"""Joining a voice channel with a receive-capable client, and DAVE (end-to-end encryption).

voice_recv can't decrypt DAVE audio by itself; the vendored voice_recv_dave adds that,
using discord.py's own DAVE session. listen() goes through it so stale audio is dropped
and the previous reader is fully stopped first.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys

import discord
from discord.ext import voice_recv

from arcturus.vendor import voice_recv_dave

log = logging.getLogger(__name__)

DAVE_READY_TIMEOUT = 10.0


def load_opus_on_macos() -> None:
    """discord.py bundles Opus for Windows only. On macOS, ctypes doesn't search
    Homebrew's lib folder (/opt/homebrew/lib on Apple Silicon), so load it explicitly.
    Exits with a clear message if Opus isn't installed."""
    if sys.platform != "darwin" or discord.opus.is_loaded():
        return
    for path in ("/opt/homebrew/lib/libopus.dylib", "/usr/local/lib/libopus.dylib"):
        if os.path.exists(path):
            discord.opus.load_opus(path)
            log.info("loaded Opus from %s", path)
            return
    log.error("Opus library not found. Install it with: brew install opus")
    sys.exit(1)


def dave_state(vc: voice_recv.VoiceRecvClient) -> dict:
    conn = getattr(vc, "_connection", None)
    session = getattr(conn, "dave_session", None)
    return {
        "protocol_version": getattr(conn, "dave_protocol_version", None),
        "session": session is not None,
        "ready": bool(session is not None and getattr(session, "ready", False)),
        "privacy_code": getattr(vc, "voice_privacy_code", None),
        "voice_mode": getattr(vc, "mode", None),
    }


def log_dave_state(vc: voice_recv.VoiceRecvClient, when: str) -> dict:
    state = dave_state(vc)
    log.info("DAVE state (%s): %s", when, state)
    return state


async def wait_for_dave(vc: voice_recv.VoiceRecvClient) -> bool:
    """If the call is end-to-end encrypted, wait until the DAVE session is ready.

    Returns False only if DAVE is in use and never became ready.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + DAVE_READY_TIMEOUT
    while True:
        state = dave_state(vc)
        if not state["protocol_version"]:
            log.info("call is not using DAVE (protocol version 0); no E2EE decrypt needed")
            return True
        if state["ready"]:
            log_dave_state(vc, "session ready")
            return True
        if loop.time() >= deadline:
            log.warning("DAVE session not ready after %.0fs; recording anyway", DAVE_READY_TIMEOUT)
            return False
        await asyncio.sleep(0.1)


async def connect_voice(channel: discord.VoiceChannel) -> voice_recv.VoiceRecvClient:
    """Join a voice channel (leaving any leftover connection in that server first)."""
    guild = channel.guild
    if guild.voice_client is not None:
        log.info("disconnecting leftover voice client in guild %s", guild.id)
        await guild.voice_client.disconnect(force=True)
    log.info("connecting to voice channel %s (%s)", channel.name, channel.id)
    vc: voice_recv.VoiceRecvClient = await channel.connect(
        cls=voice_recv.VoiceRecvClient, timeout=30.0, self_deaf=False
    )
    log_dave_state(vc, "after connect")
    return vc


def _after_listening(error: Exception | None) -> None:
    if error:
        log.error("voice receive stopped with an error: %r", error)


async def listen(vc: voice_recv.VoiceRecvClient, sink: voice_recv.AudioSink) -> None:
    await voice_recv_dave.listen(vc, sink, after=_after_listening)
