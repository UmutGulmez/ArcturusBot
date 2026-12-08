"""Start-up: parse arguments, set up logging, run onboarding, start the Discord client."""

from __future__ import annotations

import argparse
import logging
import os
import sys

import discord

from arcturus import onboarding, selftest
from arcturus.config import ENV_FILE, LOG_FILE, RECORDINGS_DIR, Settings, load_env_file
from arcturus.logging_setup import setup_logging
from arcturus.vendor import voice_recv_dave
from arcturus.voice.connection import load_opus_on_macos

log = logging.getLogger(__name__)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Discord voice recording and transcription bot.")
    parser.add_argument("--reset-token", action="store_true", help="forget the stored bot token and ask again")
    parser.add_argument("--setup", action="store_true", help="ask again whether to install English")
    parser.add_argument("--self-test", action="store_true", help="check that the app is complete, then exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.self_test:
        sys.exit(selftest.run())

    setup_logging(LOG_FILE)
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
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        sys.exit(1)

    installed = voice_recv_dave.install()
    log.info("voice_recv_dave installed: %s; recordings go to %s", installed, RECORDINGS_DIR)
    if not installed:
        log.error("davey is not installed, so DAVE audio cannot be decrypted. Run: pip install -r requirements.txt")
        sys.exit(1)

    from arcturus.discord_bot import ArcturusBot

    bot = ArcturusBot(settings, enabled_languages)
    try:
        # log_handler=None: keep our logging setup. The token is never logged.
        bot.run(token, log_handler=None)
    except discord.LoginFailure:
        onboarding.forget_token()
        log.error("Discord rejected the bot token. It was removed; start the bot again to enter a new one.")
        sys.exit(1)
