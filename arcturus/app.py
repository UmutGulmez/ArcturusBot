"""Start-up: parse arguments, set up logging, run onboarding, start the Discord client."""

from __future__ import annotations

import argparse
import logging
import os
import sys

import discord

from arcturus import __version__, onboarding, selftest, ui
from arcturus.config import ENV_FILE, LOG_FILE, RECORDINGS_DIR, Settings, load_env_file
from arcturus.logging_setup import setup_logging
from arcturus.vendor import voice_recv_dave
from arcturus.voice.connection import load_opus_on_macos

log = logging.getLogger(__name__)

COMMANDS = "/record  /start  /stop  /language"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Discord voice recording and transcription bot.")
    parser.add_argument("--reset-token", action="store_true", help="forget the stored bot token and ask again")
    parser.add_argument("--setup", action="store_true", help="ask again whether to install English")
    parser.add_argument("--self-test", action="store_true", help="check that the app is complete, then exit")
    parser.add_argument("--verbose", action="store_true", help="show the full log in the console (bot.log has it)")
    parser.add_argument("--version", action="version", version=f"ArcturusBot {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.self_test:
        sys.exit(selftest.run())

    ui.init()
    setup_logging(LOG_FILE, verbose=args.verbose)
    ui.banner()
    try:
        code = run(args)
    except (KeyboardInterrupt, EOFError):
        print()
        ui.note("Cancelled.")
        code = 1
    if code:
        ui.pause_if_double_clicked()
    sys.exit(code)


def run(args: argparse.Namespace) -> int:
    """Everything after the banner. Returns the process exit code."""
    load_opus_on_macos()
    load_env_file()  # optional settings only; the token is never read from files
    if os.getenv("DISCORD_TOKEN"):
        log.warning(
            "DISCORD_TOKEN found in %s/environment and ignored. The token is kept in the system "
            "credential store now; delete that line from .env.",
            ENV_FILE.name,
        )
    settings = Settings.from_env()

    # Imported here so a broken speech-to-text stack can't stop /record from working.
    from arcturus.discord_bot import speech

    try:
        token = onboarding.get_token(reset=args.reset_token)
        if speech.available():
            enabled_languages = onboarding.setup_models(ask_again=args.setup)
            speech.transcriber.configure(settings.stt)
            log.info("speech-to-text languages installed: %s", ", ".join(enabled_languages))
        else:
            enabled_languages = ["tr"]
            log.error("speech-to-text disabled (import failed: %r); /record still works", speech.IMPORT_ERROR)
    except onboarding.SetupError as e:
        log.error("%s", e)
        ui.fail(str(e))
        return 1

    installed = voice_recv_dave.install()
    log.info("voice_recv_dave installed: %s; recordings go to %s", installed, RECORDINGS_DIR)
    if not installed:
        ui.fail("davey is not installed, so encrypted voice can't be received. Run: pip install -r requirements.txt")
        return 1

    from arcturus.discord_bot import ArcturusBot

    status = ui.Status("Connecting to Discord")

    def ready(bot: ArcturusBot) -> None:
        status.succeed(f"Online as {ui.bold(str(bot.user))}")
        print()
        print(f"  {ui.bold(ui.green('Ready!'))} In Discord, use {ui.cyan(COMMANDS)}")
        ui.note("Logs are in bot.log. Press Ctrl+C to stop the bot.")
        print()

    bot = ArcturusBot(settings, enabled_languages, on_first_ready=ready)
    with status:
        try:
            # log_handler=None: keep our logging setup. The token is never logged.
            bot.run(token, log_handler=None)
        except discord.LoginFailure:
            onboarding.forget_token()
            log.error("Discord rejected the bot token; it was removed")
            status.failed("Discord rejected the bot token")
            ui.note("It was removed from this computer. Start the bot again to enter a new one.")
            return 1
        except Exception as e:
            log.exception("could not run the bot")
            status.failed(f"Couldn't connect to Discord: {e}")
            return 1
        status.failed("Stopped before connecting")  # no-op if already online
    ui.note("Bot stopped.")
    return 0
