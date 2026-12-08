"""Voice recording + speech-to-text bot.

/record joins the caller's voice channel, records 10 seconds, saves one WAV per
speaker (48 kHz, stereo, 16-bit PCM) into recordings/, leaves, replies with the
file names, then posts each speaker's transcript.
/language tr|en sets the language used to transcribe your speech (default tr).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import voice_recv
from discord.opus import Decoder as OpusDecoder
from dotenv import load_dotenv

import voice_recv_dave
from paths import APP_DIR, DATA_DIR, ENV_FILE, LOG_FILE, RECORDINGS_DIR

try:
    import transcriber
    import live
    STT_IMPORT_ERROR: Optional[BaseException] = None
except Exception as e:  # keep /record working even if the STT stack is broken
    transcriber = None  # type: ignore[assignment]
    live = None  # type: ignore[assignment]
    STT_IMPORT_ERROR = e

RECORD_SECONDS = 10
DAVE_READY_TIMEOUT = 10.0
SINK_CLOSE_TIMEOUT = 5.0

# Output format comes straight from discord.py's Opus decoder: 48 kHz, 2 ch, 16-bit.
CHANNELS = OpusDecoder.CHANNELS
SAMPLE_WIDTH = OpusDecoder.SAMPLE_SIZE // OpusDecoder.CHANNELS
SAMPLE_RATE = OpusDecoder.SAMPLING_RATE
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH


DEFAULT_LANGUAGE = "tr"
# Languages whose models are installed on this computer; filled in at start-up (Turkish always).
ENABLED_LANGUAGES: List[str] = ["tr"]
LANGUAGES_FILE = DATA_DIR / "languages.json"
NO_MENTIONS = discord.AllowedMentions.none()
MAX_MESSAGE = 2000

log = logging.getLogger("recorder")


def setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.StreamHandler(), logging.FileHandler(LOG_FILE, encoding="utf-8")):
        handler.setFormatter(fmt)
        root.addHandler(handler)


# --------------------------------------------------------------------------- sink


class _Track:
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


def _safe_name(name: str) -> str:
    """Make a username safe for a Windows file name."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")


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
        self.tracks: Dict[int, _Track] = {}
        self.unattributed_packets = 0
        self.dave_ok = True
        self._lock = threading.Lock()
        self.closed = threading.Event()

    def wants_opus(self) -> bool:
        return False

    def write(self, user: Optional[discord.abc.User], data: voice_recv.VoiceData) -> None:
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

    def _open_track(self, user: discord.abc.User) -> _Track:
        base = _safe_name(user.name) or f"user{user.id}"
        path = self.directory / f"{base}_{self.stamp}.wav"
        if path.exists() or any(t.path == path for t in self.tracks.values()):
            path = self.directory / f"{base}_{user.id}_{self.stamp}.wav"
        display = getattr(user, "display_name", None) or user.name
        track = _Track(path, f"{user.name} ({user.id})", user.id, display)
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


# ------------------------------------------------------------------ DAVE helpers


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
    deadline = asyncio.get_running_loop().time() + DAVE_READY_TIMEOUT
    while True:
        state = dave_state(vc)
        if not state["protocol_version"]:
            log.info("call is not using DAVE (protocol version 0); no E2EE decrypt needed")
            return True
        if state["ready"]:
            log_dave_state(vc, "session ready")
            return True
        if asyncio.get_running_loop().time() >= deadline:
            log.warning("DAVE session not ready after %.0fs; recording anyway", DAVE_READY_TIMEOUT)
            return False
        await asyncio.sleep(0.1)


# --------------------------------------------------------------------- recording


def _after_listening(error: Optional[Exception]) -> None:
    if error:
        log.error("voice receive stopped with an error: %r", error)


async def connect_voice(channel: discord.VoiceChannel) -> voice_recv.VoiceRecvClient:
    """Join a voice channel with a receive-capable client (leaving any leftover connection)."""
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


async def listen(vc: voice_recv.VoiceRecvClient, sink: voice_recv.AudioSink) -> None:
    await voice_recv_dave.listen(vc, sink, after=_after_listening)


async def record_channel(channel: discord.VoiceChannel) -> PerSpeakerWaveSink:
    """Join, record, leave. Returns the closed sink (its tracks are the saved files)."""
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


def report(sink: PerSpeakerWaveSink, dave_ok: bool) -> str:
    summary = voice_recv_dave.summary()
    log.info("voice_recv_dave summary (cumulative): %s", summary)
    if sink.unattributed_packets:
        log.info("%d packet(s) arrived before their speaker was known and were dropped",
                 sink.unattributed_packets)

    if summary.get("fail"):
        log.warning("DAVE decrypt failures so far: %d (ok: %d)", summary["fail"], summary["ok"])
    if summary.get("undecodable"):
        log.warning("undecodable Opus frames so far: %d", summary["undecodable"])

    notes: List[str] = []
    if not dave_ok:
        notes.append("⚠️ The DAVE (E2EE) session never became ready; audio may be silent. See bot.log.")
    if summary.get("fail"):
        notes.append(f"⚠️ {summary['fail']} DAVE decrypt failure(s) (see bot.log).")

    if not sink.tracks:
        log.info("nobody spoke: no audio packets received from any user")
        return "\n".join(["Nobody spoke during the recording, so no files were saved."] + notes)

    lines = [f"Saved {len(sink.tracks)} file(s) in `recordings/`:"]
    for track in sink.tracks.values():
        short = track.seconds < RECORD_SECONDS - 0.5
        log.info(
            "saved %s: %.2fs, %d packets (%d silent) from %s%s",
            track.path.name, track.seconds, track.packets, track.silent_packets, track.label,
            " [shorter than the recording window: Discord sends no packets during silence]" if short else "",
        )
        line = f"• `{track.path.name}`: {track.seconds:.1f}s, {track.packets} packets"
        if track.packets and track.silent_packets == track.packets:
            line += " (all frames silent; likely a decrypt problem, check bot.log)"
        elif short:
            line += " (shorter than 10s because silence isn't transmitted)"
        lines.append(line)
    return "\n".join(lines + notes)


# ------------------------------------------------------------------ speech-to-text


class UserLanguages:
    """Per-user transcription language, persisted in data/languages.json."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._langs: Dict[str, str] = {}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            self._langs = {str(k): v for k, v in loaded.items() if v in ("tr", "en")}
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("could not read %s; starting with defaults", path)

    def get(self, user_id: int) -> str:
        return self._langs.get(str(user_id), DEFAULT_LANGUAGE)

    def set(self, user_id: int, language: str) -> None:
        self._langs[str(user_id)] = language
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._langs, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)


def transcribe_wav(path: Path, language: str) -> str:
    """Blocking: read a /record WAV and transcribe it. Run via asyncio.to_thread."""
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        pcm = w.readframes(w.getnframes())
    return transcriber.transcribe(pcm, language, sample_rate=rate, channels=channels)


async def post_transcripts(send, sink: PerSpeakerWaveSink, languages: UserLanguages) -> None:
    """`send` is an interaction followup's send (works even without channel permissions)."""
    if not sink.tracks:
        return
    if transcriber is None:
        await send(f"Transcription unavailable: {STT_IMPORT_ERROR}", allowed_mentions=NO_MENTIONS)
        return
    for track in sink.tracks.values():
        language = languages.get(track.user_id)
        if track.packets and track.silent_packets == track.packets:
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
                log.info("transcript %s [%s]: %.2fs audio, %.2fs processing, %d chars",
                         track.path.name, language, track.seconds, time.perf_counter() - start, len(text))
                text = text or "(no speech recognized)"
        line = f"{track.display_name} ({language}): {text}"
        await send(line[:MAX_MESSAGE], allowed_mentions=NO_MENTIONS)


async def preload_models() -> None:
    """Load the installed models in the background so the first transcript isn't slowed by loading."""
    for language in ENABLED_LANGUAGES:
        try:
            await asyncio.to_thread(transcriber.get_recognizer, language)
        except Exception as e:
            log.error("could not load the %s model: %s", language, e)


# ---------------------------------------------------------------------- the bot


class RecorderBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)
        # One voice activity at a time: /record or a live session.
        self.voice_lock = asyncio.Lock()
        self.live: Optional["live.LiveSession"] = None
        self.worker: Optional["live.TranscriptionWorker"] = None
        self.languages = UserLanguages(LANGUAGES_FILE)
        self._preload_task: Optional[asyncio.Task] = None
        self._end_tasks: set = set()

    def busy_message(self) -> str:
        if self.live is not None:
            return (f"Live transcription is running in {self.live.voice_channel.mention}. "
                    f"Use `/stop` first.")
        return "A recording is already running. Wait for it to finish, then try again."

    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        session = self.live
        if session is None or session.stopping or member.guild.id != session.voice_channel.guild.id:
            return
        channel_id = session.voice_channel.id
        was_in = before.channel is not None and before.channel.id == channel_id
        still_in = after.channel is not None and after.channel.id == channel_id
        if not was_in or still_in:
            return
        if self.user is not None and member.id == self.user.id:
            # The bot was disconnected or moved by someone else: end the session cleanly.
            log.warning("bot left %s without /stop; ending live session", session.voice_channel.name)
            task = asyncio.create_task(end_live("disconnected"))
            self._end_tasks.add(task)
            task.add_done_callback(self._end_tasks.discard)
        else:
            log.info("%s left the voice channel; flushing their buffer", member.display_name)
            session.sink.flush_user(member.id, "user-left")

    async def setup_hook(self) -> None:
        if transcriber is not None:
            self._preload_task = asyncio.create_task(preload_models())
        guild_id = os.getenv("GUILD_ID", "").strip()
        if guild_id.isdigit():
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("synced %d command(s) to guild %s", len(synced), guild_id)
        else:
            if guild_id:
                log.warning("GUILD_ID in .env is not a number; syncing commands globally instead")
            synced = await self.tree.sync()
            log.info("synced %d global command(s); they can take a while to appear", len(synced))

    async def on_ready(self) -> None:
        log.info("logged in as %s (%s)", self.user, getattr(self.user, "id", "?"))


bot = RecorderBot()


@bot.tree.command(name="record", description=f"Record {RECORD_SECONDS}s of your voice channel to WAV files")
@app_commands.guild_only()
async def record(interaction: discord.Interaction) -> None:
    voice = getattr(interaction.user, "voice", None)
    if voice is None or voice.channel is None:
        await interaction.response.send_message(
            "You're not in a voice channel. Join one, then run `/record` again.", ephemeral=True
        )
        return

    if bot.voice_lock.locked():
        await interaction.response.send_message(bot.busy_message(), ephemeral=True)
        return

    channel = voice.channel
    me = interaction.guild.me if interaction.guild else None
    perms = channel.permissions_for(me) if me else None
    if perms is None or not (perms.view_channel and perms.connect):
        await interaction.response.send_message(
            f"I don't have permission to join {channel.mention} (need View Channel + Connect).",
            ephemeral=True,
        )
        return

    async with bot.voice_lock:
        notice = (f"🔴 **Recording {channel.mention} for {RECORD_SECONDS} seconds.** "
                  f"Audio from everyone in this voice channel will be saved.")
        await interaction.response.send_message(notice)
        if interaction.channel_id != channel.id:
            # Also announce in the voice channel's own text chat so people in the call see it.
            try:
                await channel.send(notice)
            except discord.HTTPException as e:
                log.info("could not post the notice in the voice channel chat: %s", e)

        sink: Optional[PerSpeakerWaveSink] = None
        try:
            sink = await record_channel(channel)
            result = report(sink, sink.dave_ok)
        except asyncio.TimeoutError:
            log.exception("timed out connecting to voice")
            result = "Couldn't connect to the voice channel (timed out). Check bot.log."
        except Exception as e:
            log.exception("recording failed")
            result = f"Recording failed: {type(e).__name__}: {e}"
        await interaction.followup.send(result)

        if sink is not None:
            try:
                await post_transcripts(interaction.followup.send, sink, bot.languages)
            except Exception:
                log.exception("posting transcripts failed")


@bot.tree.command(name="language", description="Set the language used to transcribe your speech")
@app_commands.describe(language="tr = Turkish (default), en = English")
@app_commands.choices(language=[
    app_commands.Choice(name="Türkçe (tr)", value="tr"),
    app_commands.Choice(name="English (en)", value="en"),
])
async def language_cmd(interaction: discord.Interaction, language: app_commands.Choice[str]) -> None:
    if language.value not in ENABLED_LANGUAGES:
        await interaction.response.send_message(
            f"**{language.value}** isn't installed on the computer running this bot. "
            f"Whoever runs it can enable it by starting the bot with `--setup`.", ephemeral=True)
        return
    bot.languages.set(interaction.user.id, language.value)
    log.info("language for user %s set to %s", interaction.user.id, language.value)
    await interaction.response.send_message(
        f"Your speech will be transcribed as **{language.value}**.", ephemeral=True
    )


async def end_live(reason: str) -> Optional["live.LiveSession"]:
    """Stop the live session (idempotent). Returns it once fully drained, or None."""
    session = bot.live
    if session is None:
        return None
    await session.stop(reason)
    if bot.live is session:  # only the first caller releases
        bot.live = None
        bot.voice_lock.release()
        s = session.stats
        summary = (f"⏹️ **Live transcription ended** ({'stopped with /stop' if reason == 'stop' else reason}). "
                   f"{s['lines']} line(s) transcribed. Transcript: `transcripts/{session.transcript_path.name}`")
        if reason != "stop":  # /stop posts its own reply; otherwise tell the channel here
            try:
                await session.text_channel.send(summary, allowed_mentions=NO_MENTIONS)
            except discord.HTTPException as e:
                log.warning("could not post the end-of-session message: %s", e)
        session.summary = summary
    return session


@bot.tree.command(name="start", description="Join your voice channel and transcribe it live")
@app_commands.guild_only()
async def start_cmd(interaction: discord.Interaction) -> None:
    voice = getattr(interaction.user, "voice", None)
    if voice is None or voice.channel is None:
        await interaction.response.send_message(
            "You're not in a voice channel. Join one, then run `/start` again.", ephemeral=True)
        return
    if live is None:
        await interaction.response.send_message(
            f"Speech-to-text is unavailable: {STT_IMPORT_ERROR}", ephemeral=True)
        return
    if bot.voice_lock.locked():
        await interaction.response.send_message(bot.busy_message(), ephemeral=True)
        return

    channel = voice.channel
    me = interaction.guild.me
    vperms = channel.permissions_for(me)
    if not (vperms.view_channel and vperms.connect):
        await interaction.response.send_message(
            f"I don't have permission to join {channel.mention} (need View Channel + Connect).", ephemeral=True)
        return
    text_channel = interaction.channel
    tperms = text_channel.permissions_for(me) if hasattr(text_channel, "permissions_for") else None
    if tperms is None or not (tperms.view_channel and tperms.send_messages):
        await interaction.response.send_message(
            "I can't post in this channel (need View Channel + Send Messages). Run `/start` somewhere I can.",
            ephemeral=True)
        return

    await bot.voice_lock.acquire()
    try:
        notice = (f"🔴 **Live transcription started in {channel.mention}.** Everything said in this voice "
                  f"channel will be transcribed, posted in {text_channel.mention} and saved to a transcript "
                  f"file. Use `/stop` to end it.")
        await interaction.response.send_message(notice, allowed_mentions=NO_MENTIONS)
        if interaction.channel_id != channel.id:
            try:
                await channel.send(notice, allowed_mentions=NO_MENTIONS)
            except discord.HTTPException as e:
                log.info("could not post the notice in the voice channel chat: %s", e)

        if bot.worker is None:
            bot.worker = live.TranscriptionWorker()
        vc = await connect_voice(channel)
        try:
            dave_ok = await wait_for_dave(vc)
            session = live.LiveSession(vc=vc, voice_channel=channel, text_channel=text_channel,
                                       worker=bot.worker, language_of=bot.languages.get,
                                       config=live.LiveConfig.from_env())
            bot.live = session
            await session.start(listen)
        except BaseException:
            bot.live = None
            try:
                await vc.disconnect(force=True)
            except Exception:
                log.exception("error while leaving after a failed start")
            raise
    except Exception as e:
        bot.voice_lock.release()
        log.exception("could not start live transcription")
        msg = ("Couldn't connect to the voice channel (timed out)." if isinstance(e, asyncio.TimeoutError)
               else f"Couldn't start live transcription: {type(e).__name__}: {e}")
        await interaction.followup.send(msg)
        return

    if not dave_ok:
        await interaction.followup.send(
            "⚠️ The DAVE (E2EE) session never became ready; transcripts may be empty. See bot.log.")
    log.info("live transcription running in %s; posting to #%s", channel.name, getattr(text_channel, "name", "?"))


@bot.tree.command(name="stop", description="Stop live transcription and leave the voice channel")
@app_commands.guild_only()
async def stop_cmd(interaction: discord.Interaction) -> None:
    session = bot.live
    if session is None or session.voice_channel.guild.id != interaction.guild_id:
        await interaction.response.send_message("No live transcription is running.", ephemeral=True)
        return
    await interaction.response.send_message("⏹️ Stopping: transcribing what's still buffered, then leaving…")
    finished = await end_live("stop")
    summary = getattr(finished, "summary", None) or "⏹️ Live transcription ended."
    await interaction.followup.send(summary, allowed_mentions=NO_MENTIONS)


def load_opus_on_macos() -> None:
    """discord.py bundles Opus for Windows only. On macOS, ctypes doesn't search
    Homebrew's lib folder (/opt/homebrew/lib on Apple Silicon), so load it explicitly."""
    if sys.platform != "darwin" or discord.opus.is_loaded():
        return
    for path in ("/opt/homebrew/lib/libopus.dylib", "/usr/local/lib/libopus.dylib"):
        if os.path.exists(path):
            discord.opus.load_opus(path)
            log.info("loaded Opus from %s", path)
            return
    log.error("Opus library not found. Install it with: brew install opus")
    sys.exit(1)


def self_test() -> int:
    """Check that a build contains everything it needs (no token, network or models required).
    Used by the GitHub Actions build; also handy after copying the app to a new computer."""
    import numpy as np

    problems: List[str] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            print(f"ok    {name}{': ' + str(detail) if detail else ''}")
        except Exception as e:
            problems.append(name)
            print(f"FAIL  {name}: {type(e).__name__}: {e}")

    def opus() -> str:
        load_opus_on_macos()
        pcm = OpusDecoder().decode(b"\xf8\xff\xfe", fec=False)  # loads the Opus library if needed
        return f"decoded {len(pcm)} bytes"

    def stt() -> str:
        if transcriber is None:
            raise RuntimeError(STT_IMPORT_ERROR)
        x = transcriber.to_model_input(np.zeros(48000 * 2, dtype=np.int16))
        return f"resampled 1 s of 48 kHz stereo to {len(x)} samples"

    def dave() -> str:
        import davey
        if not voice_recv_dave.install():
            raise RuntimeError("davey missing")
        return f"davey {getattr(davey, '__version__', '?')}"

    def credentials() -> str:
        import keyring
        return keyring.get_keyring().name

    check("Opus", opus)
    check("speech-to-text stack (sherpa-onnx, numpy, scipy)", stt)
    check("DAVE receive (davey + voice_recv_dave)", dave)
    check("credential store (keyring)", credentials)
    print(f"app folder: {APP_DIR}")
    if problems:
        print(f"SELF-TEST FAILED: {', '.join(problems)}")
        return 1
    print("SELF-TEST PASSED")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Discord voice recording and transcription bot.")
    parser.add_argument("--reset-token", action="store_true", help="forget the stored bot token and ask again")
    parser.add_argument("--setup", action="store_true", help="ask again whether to install English")
    parser.add_argument("--self-test", action="store_true", help="check that the app is complete, then exit")
    args = parser.parse_args()
    if args.self_test:
        sys.exit(self_test())

    setup_logging()
    load_opus_on_macos()
    load_dotenv(ENV_FILE)  # optional settings only; the token is never read from files
    if os.getenv("DISCORD_TOKEN"):
        log.warning("DISCORD_TOKEN found in .env/environment and ignored. The token is kept in the system "
                    "credential store now; delete that line from .env.")

    import firstrun
    try:
        token = firstrun.get_token(reset=args.reset_token)
        if transcriber is None:
            log.error("speech-to-text disabled (import failed: %r); /record still works", STT_IMPORT_ERROR)
        else:
            ENABLED_LANGUAGES[:] = firstrun.setup_models(ask_again=args.setup)
            log.info("speech-to-text languages installed: %s", ", ".join(ENABLED_LANGUAGES))
    except firstrun.SetupError as e:
        log.error("%s", e)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        sys.exit(1)

    installed = voice_recv_dave.install()
    log.info("voice_recv_dave installed: %s; recordings go to %s", installed, RECORDINGS_DIR)
    if not installed:
        log.error("davey is not installed, so DAVE audio cannot be decrypted. Run: pip install -r requirements.txt")
        sys.exit(1)

    # log_handler=None: keep our logging setup. The token is never logged.
    try:
        bot.run(token, log_handler=None)
    except discord.LoginFailure:
        firstrun.forget_token()
        log.error("Discord rejected the bot token. It was removed; start the bot again to enter a new one.")
        sys.exit(1)


if __name__ == "__main__":
    main()
