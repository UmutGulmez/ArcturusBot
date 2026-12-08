"""/record: record a voice channel for a fixed time into one WAV per speaker."""

from __future__ import annotations

import asyncio
import logging
import threading
import wave
from datetime import datetime
from pathlib import Path

import discord
from discord.ext import voice_recv

from arcturus.config import RECORDINGS_DIR
from arcturus.util import safe_filename
from arcturus.vendor import voice_recv_dave
from arcturus.voice.connection import connect_voice, listen, log_dave_state, wait_for_dave
from arcturus.voice.pcm import BYTES_PER_SECOND, CHANNELS, SAMPLE_RATE, SAMPLE_WIDTH

log = logging.getLogger(__name__)

RECORD_SECONDS = 10
SINK_CLOSE_TIMEOUT = 5.0


class Track:
    """One speaker's WAV file plus counters."""

    def __init__(self, path: Path, label: str, user_id: int, display_name: str) -> None:
        self.path = path
        self.label = label
        self.user_id = user_id
        self.display_name = display_name
        self.packets = 0
        self.silent_packets = 0
        self.pcm_bytes = 0
        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(CHANNELS)
        self._wav.setsampwidth(SAMPLE_WIDTH)
        self._wav.setframerate(SAMPLE_RATE)

    def write(self, pcm: bytes) -> None:
        self._wav.writeframes(pcm)
        self.packets += 1
        self.pcm_bytes += len(pcm)
        if not pcm.strip(b"\x00"):
            self.silent_packets += 1

    def close(self) -> None:
        self._wav.close()

    @property
    def seconds(self) -> float:
        return self.pcm_bytes / BYTES_PER_SECOND

    @property
    def all_silent(self) -> bool:
        return bool(self.packets) and self.silent_packets == self.packets


class PerSpeakerWaveSink(voice_recv.AudioSink):
    """Writes each speaker's decoded PCM, as received, into its own WAV file.

    No silence padding: Discord sends nothing while someone is quiet, so a file
    holds only the audio that actually arrived and can be shorter than the
    recording window.
    """

    def __init__(self, directory: Path, stamp: str) -> None:
        super().__init__()
        self.directory = directory
        self.stamp = stamp
        self.tracks: dict[int, Track] = {}
        self.unattributed_packets = 0
        self.dave_ok = True
        self._lock = threading.Lock()
        self.closed = threading.Event()

    def wants_opus(self) -> bool:
        return False

    def write(self, user: discord.abc.User | None, data: voice_recv.VoiceData) -> None:
        # Runs on voice_recv's packet-router thread, not the event loop.
        pcm = data.pcm
        if not pcm:
            return
        with self._lock:
            if self.closed.is_set():
                return
            if user is None:
                # Audio arrived before Discord told us whose SSRC it is.
                self.unattributed_packets += 1
                return
            track = self.tracks.get(user.id)
            if track is None:
                track = self._open_track(user)
            track.write(pcm)

    def _open_track(self, user: discord.abc.User) -> Track:
        base = safe_filename(user.name) or f"user{user.id}"
        path = self.directory / f"{base}_{self.stamp}.wav"
        if path.exists() or any(t.path == path for t in self.tracks.values()):
            path = self.directory / f"{base}_{user.id}_{self.stamp}.wav"
        display = getattr(user, "display_name", None) or user.name
        track = Track(path, f"{user.name} ({user.id})", user.id, display)
        self.tracks[user.id] = track
        log.info("first audio packet from %s -> %s", track.label, path.name)
        return track

    def cleanup(self) -> None:
        with self._lock:
            if self.closed.is_set():
                return
            for track in self.tracks.values():
                try:
                    track.close()
                except Exception:
                    log.exception("could not close %s", track.path.name)
            self.closed.set()


async def record_channel(channel: discord.VoiceChannel) -> PerSpeakerWaveSink:
    """Join, record for RECORD_SECONDS, leave. Returns the closed sink (its tracks are the saved files)."""
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    sink = PerSpeakerWaveSink(RECORDINGS_DIR, stamp)

    vc = await connect_voice(channel)
    try:
        sink.dave_ok = await wait_for_dave(vc)
        await listen(vc, sink)
        log.info("recording for %ds into %s", RECORD_SECONDS, RECORDINGS_DIR)
        await asyncio.sleep(RECORD_SECONDS)
        log_dave_state(vc, "end of recording")
    finally:
        if vc.is_listening():
            vc.stop_listening()
        # voice_recv closes sinks on a background thread; wait for the files to be finalised.
        if not await asyncio.to_thread(sink.closed.wait, SINK_CLOSE_TIMEOUT):
            log.warning("sink did not close within %.0fs; closing it directly", SINK_CLOSE_TIMEOUT)
            sink.cleanup()
        try:
            await vc.disconnect(force=True)
        except Exception:
            log.exception("error while leaving the voice channel")
        log.info("left voice channel")

    return sink


def report(sink: PerSpeakerWaveSink) -> str:
    """Log what was recorded and return the reply text for /record."""
    summary = voice_recv_dave.summary()
    log.info("voice_recv_dave summary (cumulative): %s", summary)
    if sink.unattributed_packets:
        log.info("%d packet(s) arrived before their speaker was known and were dropped", sink.unattributed_packets)

    if summary.get("fail"):
        log.warning("DAVE decrypt failures so far: %d (ok: %d)", summary["fail"], summary["ok"])
    if summary.get("undecodable"):
        log.warning("undecodable Opus frames so far: %d", summary["undecodable"])

    notes: list[str] = []
    if not sink.dave_ok:
        notes.append("⚠️ The DAVE (E2EE) session never became ready; audio may be silent. See bot.log.")
    if summary.get("fail"):
        notes.append(f"⚠️ {summary['fail']} DAVE decrypt failure(s) (see bot.log).")

    if not sink.tracks:
        log.info("nobody spoke: no audio packets received from any user")
        return "\n".join(["Nobody spoke during the recording, so no files were saved.", *notes])

    lines = [f"Saved {len(sink.tracks)} file(s) in `recordings/`:"]
    for track in sink.tracks.values():
        short = track.seconds < RECORD_SECONDS - 0.5
        log.info(
            "saved %s: %.2fs, %d packets (%d silent) from %s%s",
            track.path.name,
            track.seconds,
            track.packets,
            track.silent_packets,
            track.label,
            " [shorter than the recording window: Discord sends no packets during silence]" if short else "",
        )
        line = f"• `{track.path.name}`: {track.seconds:.1f}s, {track.packets} packets"
        if track.all_silent:
            line += " (all frames silent; likely a decrypt problem, check bot.log)"
        elif short:
            line += " (shorter than 10s because silence isn't transmitted)"
        lines.append(line)
    return "\n".join(lines + notes)
