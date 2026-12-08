"""Discord message constants shared by the commands and live mode."""

import discord

# Transcripts contain user-generated text: never let it ping anyone.
NO_MENTIONS = discord.AllowedMentions.none()

# Discord's limit for a message's content.
MAX_MESSAGE = 2000
