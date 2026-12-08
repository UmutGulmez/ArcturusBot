"""/language: choose the language your speech is transcribed in."""

from __future__ import annotations

import logging

import discord
from discord import app_commands

from arcturus.discord_bot.commands._common import bot_of

log = logging.getLogger(__name__)


@app_commands.command(name="language", description="Set the language used to transcribe your speech")
@app_commands.describe(language="tr = Turkish (default), en = English")
@app_commands.choices(
    language=[
        app_commands.Choice(name="Türkçe (tr)", value="tr"),
        app_commands.Choice(name="English (en)", value="en"),
    ]
)
async def language(interaction: discord.Interaction, language: app_commands.Choice[str]) -> None:
    bot = bot_of(interaction)
    if language.value not in bot.enabled_languages:
        await interaction.response.send_message(
            f"**{language.value}** isn't installed on the computer running this bot. "
            f"Whoever runs it can enable it by starting the bot with `--setup`.",
            ephemeral=True,
        )
        return
    bot.languages.set(interaction.user.id, language.value)
    log.info("language for user %s set to %s", interaction.user.id, language.value)
    await interaction.response.send_message(f"Your speech will be transcribed as **{language.value}**.", ephemeral=True)
