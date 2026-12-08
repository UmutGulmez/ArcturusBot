"""First-start questions: the bot token and whether to install English.

- The token is stored in the operating system's credential store through `keyring`
  (Windows Credential Manager, macOS Keychain), never in the program folder.
- The English choice is stored in data/settings.json. The Turkish model is always
  installed; English (~160 MB) only if the person running the bot says yes.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from arcturus import ui
from arcturus.config import DATA_DIR
from arcturus.stt import models
from arcturus.util import read_json, write_json_atomic

log = logging.getLogger(__name__)

KEYRING_SERVICE = "ArcturusBot"
KEYRING_USER = "discord-bot-token"
SETTINGS_FILE = DATA_DIR / "settings.json"

YES = ("y", "yes", "e", "evet")
NO = ("n", "no", "h", "hayir", "hayır")


class SetupError(Exception):
    """Start-up can't continue; the message says what to do."""


def interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


# --------------------------------------------------------------------------- token


def stored_token() -> str:
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER) or ""
    except KeyringError as e:
        raise SetupError(f"Can't read the system credential store: {e}") from e


def forget_token() -> None:
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
        log.info("stored bot token removed from the credential store")
    except PasswordDeleteError:
        pass  # nothing stored
    except KeyringError as e:
        log.warning("could not remove the stored token: %s", e)


def looks_like_token(token: str) -> bool:
    """Discord bot tokens are three dot-separated parts, well over 50 characters."""
    return len(token) >= 50 and token.count(".") == 2 and " " not in token


def get_token(reset: bool = False) -> str:
    """Return the stored token, asking for it (hidden input) if there is none."""
    if reset:
        forget_token()
    token = stored_token()
    store = keyring.get_keyring().name
    if token:
        log.info("using the bot token from the %s credential store", store)
        ui.ok(f"Bot token found {ui.dim('(' + store + ')')}")
        return token
    if not interactive():
        raise SetupError("No bot token is stored yet. Start the bot once in a terminal window to enter it.")

    ui.warn("No Discord bot token is stored on this computer yet.")
    ui.note("Developer Portal -> your app -> Bot -> Reset Token, then paste it below.")
    ui.note("Nothing appears while you paste; that's normal.")
    for _ in range(3):
        token = ui.ask_secret("Bot token").strip().strip('"').strip("'")
        if looks_like_token(token):
            break
        ui.fail("That doesn't look like a bot token (three parts separated by dots). Try again.")
    else:
        raise SetupError("No valid token entered.")
    try:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, token)
    except KeyringError as e:
        raise SetupError(f"Can't save the token to the system credential store: {e}") from e
    ui.ok(f"Token saved in the {store} credential store {ui.dim('(not in the program folder)')}")
    return token


# ------------------------------------------------------------------------- models


def _load_settings() -> dict[str, Any]:
    try:
        return read_json(SETTINGS_FILE) or {}
    except Exception:
        log.exception("could not read %s; asking again", SETTINGS_FILE)
        return {}


LANGUAGE_NAMES = {"tr": "Turkish", "en": "English"}


def _install(language: str) -> bool:
    """Check (and if needed download) one language's model, with a status line."""
    name = LANGUAGE_NAMES[language]
    with ui.Status(f"Checking the {name} speech model") as status:

        def progress(f: models.ModelFile, done: int, total: int) -> None:
            status.update(f"Downloading the {name} model {ui.dim(f.name)}  {ui.progress_bar(done, total or f.size)}")

        if models.ensure([language], on_progress=progress):
            status.succeed(f"{name} speech model ready")
            return True
        status.failed(f"{name} speech model could not be downloaded {ui.dim('(details in bot.log)')}")
        return False


def setup_models(ask_again: bool = False) -> list[str]:
    """Install the models and return the enabled languages ("tr" always first)."""
    settings = _load_settings()
    if ask_again or "english" not in settings:
        if interactive():
            size = models.download_size_mb("en")
            ui.note("Turkish speech-to-text is always installed.")
            settings["english"] = ui.ask_yes_no(
                f"Also install English speech-to-text? ({size} MB download)", yes=YES, no=NO
            )
            write_json_atomic(SETTINGS_FILE, settings)
        else:
            settings.setdefault("english", False)
            log.info("not asking about English (no terminal); English stays off. Use --setup to change.")

    languages = ["tr"] + (["en"] if settings.get("english") else [])
    log.info("checking model files for: %s", ", ".join(languages))
    if not _install("tr"):
        raise SetupError("The Turkish model could not be downloaded. Check the internet connection and start again.")
    if "en" in languages and not _install("en"):
        log.error("the English model could not be downloaded; English is disabled for this run")
        languages = ["tr"]
    return languages
