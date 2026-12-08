"""Helpers shared by the slash commands."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

import discord

from arcturus.messages import NO_MENTIONS

if TYPE_CHECKING:
    from arcturus.discord_bot.client import ArcturusBot

log = logging.getLogger(__name__)


def bot_of(interaction: discord.Interaction) -> ArcturusBot:
    """The ArcturusBot that received this interaction."""
    return cast("ArcturusBot", interaction.client)


async def announce_in_voice_chat(interaction: discord.Interaction, channel, notice: str) -> None:
    """Also post a notice in the voice channel's own text chat, so people in the call see it."""
    if interaction.channel_id == channel.id:
        return
    try:
        await channel.send(notice, allowed_mentions=NO_MENTIONS)
    except discord.HTTPException as e:
        log.info("could not post the notice in the voice channel chat: %s", e)
