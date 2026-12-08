"""/start and /stop: live transcription of the caller's voice channel."""

from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands

from arcturus.discord_bot import speech
from arcturus.discord_bot.client import send_session_summary
from arcturus.discord_bot.commands._common import announce_in_voice_chat, bot_of
from arcturus.live import LiveSession
from arcturus.messages import NO_MENTIONS
from arcturus.voice.connection import connect_voice, listen, wait_for_dave

log = logging.getLogger(__name__)


@app_commands.command(name="start", description="Join your voice channel and transcribe it live")
@app_commands.guild_only()
async def start(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    voice = getattr(interaction.user, "voice", None)
    if voice is None or voice.channel is None:
        await interaction.response.send_message(
            "You're not in a voice channel. Join one, then run `/start` again.", ephemeral=True
        )
        return
    if not speech.available():
        await interaction.response.send_message(f"Speech-to-text is unavailable: {speech.IMPORT_ERROR}", ephemeral=True)
        return
    if bot.voice_lock.locked():
        await interaction.response.send_message(bot.busy_message(), ephemeral=True)
        return

    channel = voice.channel
    me = interaction.guild.me
    vperms = channel.permissions_for(me)
    if not (vperms.view_channel and vperms.connect):
        await interaction.response.send_message(
            f"I don't have permission to join {channel.mention} (need View Channel + Connect).", ephemeral=True
        )
        return
    text_channel = interaction.channel
    tperms = text_channel.permissions_for(me) if hasattr(text_channel, "permissions_for") else None
    if tperms is None or not (tperms.view_channel and tperms.send_messages):
        await interaction.response.send_message(
            "I can't post in this channel (need View Channel + Send Messages). Run `/start` somewhere I can.",
            ephemeral=True,
        )
        return

    await bot.voice_lock.acquire()
    try:
        notice = (
            f"🔴 **Live transcription started in {channel.mention}.** Everything said in this voice "
            f"channel will be transcribed, posted in {text_channel.mention} and saved to a transcript "
            f"file. Use `/stop` to end it."
        )
        await interaction.response.send_message(notice, allowed_mentions=NO_MENTIONS)
        await announce_in_voice_chat(interaction, channel, notice)

        vc = await connect_voice(channel)
        try:
            dave_ok = await wait_for_dave(vc)
            session = LiveSession(
                vc=vc,
                voice_channel=channel,
                text_channel=text_channel,
                worker=bot.worker,
                language_of=bot.languages.get,
                settings=bot.settings.live,
            )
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
        if isinstance(e, asyncio.TimeoutError):
            msg = "Couldn't connect to the voice channel (timed out)."
        else:
            msg = f"Couldn't start live transcription: {type(e).__name__}: {e}"
        await interaction.followup.send(msg)
        return

    if not dave_ok:
        await interaction.followup.send(
            "⚠️ The DAVE (E2EE) session never became ready; transcripts may be empty. See bot.log."
        )
    log.info("live transcription running in %s; posting to #%s", channel.name, getattr(text_channel, "name", "?"))


@app_commands.command(name="stop", description="Stop live transcription and leave the voice channel")
@app_commands.guild_only()
async def stop(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    session = bot.live
    if session is None or session.voice_channel.guild.id != interaction.guild_id:
        await interaction.response.send_message("No live transcription is running.", ephemeral=True)
        return
    await interaction.response.send_message("⏹️ Stopping: transcribing what's still buffered, then leaving…")
    finished = await bot.end_live("stop")
    if finished is None or not finished.summary:
        await interaction.followup.send("⏹️ Live transcription ended.", allowed_mentions=NO_MENTIONS)
        return
    await send_session_summary(interaction.followup.send, finished)
