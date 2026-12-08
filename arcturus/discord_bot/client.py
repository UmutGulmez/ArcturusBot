"""ArcturusBot: the Discord client, its shared state and voice-state handling."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

import discord
from discord import app_commands

from arcturus.config import DATA_DIR, Settings
from arcturus.discord_bot import speech
from arcturus.live import LiveSession, TranscriptionWorker
from arcturus.messages import NO_MENTIONS
from arcturus.storage import UserLanguages

log = logging.getLogger(__name__)

LANGUAGES_FILE = DATA_DIR / "languages.json"


async def send_session_summary(send: Callable[..., Awaitable[object]], session: LiveSession) -> None:
    """Post the end-of-session summary with the transcript file attached (if anything was transcribed).

    If Discord refuses the attachment (e.g. no Attach Files permission), the summary is
    still posted, with a note.
    """
    path = session.transcript_path
    if not (session.stats["lines"] and path.is_file()):
        await send(session.summary, allowed_mentions=NO_MENTIONS)
        return
    try:
        await send(session.summary, file=discord.File(path, filename=path.name), allowed_mentions=NO_MENTIONS)
    except discord.HTTPException as e:
        log.warning("could not attach %s: %s", path.name, e)
        await send(
            f"{session.summary}\n(Couldn't attach the transcript file: {e.text or e})", allowed_mentions=NO_MENTIONS
        )


class ArcturusBot(discord.Client):
    """Holds what the commands share.

    Only one voice activity runs at a time (/record or a live session), guarded by
    `voice_lock`. `enabled_languages` lists the models installed on this computer.
    """

    def __init__(
        self,
        settings: Settings,
        enabled_languages: list[str],
        on_first_ready: Callable[[ArcturusBot], None] | None = None,
    ) -> None:
        super().__init__(intents=discord.Intents.default())
        self._on_first_ready = on_first_ready
        self.settings = settings
        self.enabled_languages = enabled_languages
        self.tree = app_commands.CommandTree(self)
        self.voice_lock = asyncio.Lock()
        self.live: LiveSession | None = None
        self.languages = UserLanguages(LANGUAGES_FILE)
        self._worker: TranscriptionWorker | None = None
        self._background: set[asyncio.Task] = set()

    # -- start-up --

    async def setup_hook(self) -> None:
        from arcturus.discord_bot.commands import ALL_COMMANDS

        for command in ALL_COMMANDS:
            self.tree.add_command(command)
        if speech.available():
            self._spawn(speech.preload_models(self.enabled_languages))

        if self.settings.guild_id is not None:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("synced %d command(s) to guild %s", len(synced), self.settings.guild_id)
        else:
            synced = await self.tree.sync()
            log.info("synced %d global command(s); they can take a while to appear", len(synced))

    async def on_ready(self) -> None:
        log.info("logged in as %s (%s)", self.user, getattr(self.user, "id", "?"))
        if self._on_first_ready is not None:  # on_ready also fires after reconnects; report once
            callback, self._on_first_ready = self._on_first_ready, None
            callback(self)

    # -- shared helpers for the commands --

    @property
    def worker(self) -> TranscriptionWorker:
        """The single transcription thread, started on first use."""
        if self._worker is None:
            self._worker = TranscriptionWorker(speech.transcriber.transcribe)
        return self._worker

    def busy_message(self) -> str:
        if self.live is not None:
            return f"Live transcription is running in {self.live.voice_channel.mention}. Use `/stop` first."
        return "A recording is already running. Wait for it to finish, then try again."

    async def end_live(self, reason: str) -> LiveSession | None:
        """Stop the live session (idempotent). Returns it once fully drained, or None."""
        session = self.live
        if session is None:
            return None
        await session.stop(reason)
        if self.live is session:  # only the first caller releases
            self.live = None
            self.voice_lock.release()
            stats = session.stats
            how = "stopped with /stop" if reason == "stop" else reason
            session.summary = (
                f"⏹️ **Live transcription ended** ({how}). {stats['lines']} line(s) transcribed. "
                f"Transcript: `transcripts/{session.transcript_path.name}`"
            )
            if reason != "stop":  # /stop posts its own reply; otherwise tell the channel here
                try:
                    await send_session_summary(session.text_channel.send, session)
                except discord.HTTPException as e:
                    log.warning("could not post the end-of-session message: %s", e)
        return session

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    # -- events --

    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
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
            self._spawn(self.end_live("disconnected"))
        else:
            log.info("%s left the voice channel; flushing their buffer", member.display_name)
            session.sink.flush_user(member.id, "user-left")
