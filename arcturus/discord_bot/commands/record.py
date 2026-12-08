"""/record: record the caller's voice channel for 10 seconds, then post transcripts."""

from __future__ import annotations

import logging

import discord
from discord import app_commands

from arcturus.discord_bot import speech
from arcturus.discord_bot.commands._common import announce_in_voice_chat, bot_of
from arcturus.voice.recorder import RECORD_SECONDS, PerSpeakerWaveSink, record_channel, report

log = logging.getLogger(__name__)


@app_commands.command(name="record", description=f"Record {RECORD_SECONDS}s of your voice channel to WAV files")
@app_commands.guild_only()
async def record(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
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
        notice = (
            f"🔴 **Recording {channel.mention} for {RECORD_SECONDS} seconds.** "
            f"Audio from everyone in this voice channel will be saved."
        )
        await interaction.response.send_message(notice)
        await announce_in_voice_chat(interaction, channel, notice)

        sink: PerSpeakerWaveSink | None = None
        try:
            sink = await record_channel(channel)
            result = report(sink)
        except TimeoutError:
            log.exception("timed out connecting to voice")
            result = "Couldn't connect to the voice channel (timed out). Check bot.log."
        except Exception as e:
            log.exception("recording failed")
            result = f"Recording failed: {type(e).__name__}: {e}"
        await interaction.followup.send(result)

        if sink is not None:
            try:
                await speech.post_transcripts(interaction.followup.send, sink, bot.languages)
            except Exception:
                log.exception("posting transcripts failed")
