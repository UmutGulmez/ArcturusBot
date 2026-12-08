"""Slash commands. Each module defines app_commands.Command objects; the client registers ALL_COMMANDS."""

from arcturus.discord_bot.commands import language, live, record

ALL_COMMANDS = [record.record, language.language, live.start, live.stop]
