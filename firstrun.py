"""Start-up questions: the bot token and whether to install English.

- The token is stored in the operating system's credential store through `keyring`
  (Windows Credential Manager, macOS Keychain), never in the program folder.
- The English choice is stored in data/settings.json. The Turkish model is always
  installed; English (~160 MB) only if the person running the bot says yes.
"""

from __future__ import annotations

import getpass
import json
import logging
import os
import sys
from typing import Dict, List

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

import download_models
from paths import DATA_DIR

log = logging.getLogger("setup")

KEYRING_SERVICE = "ArcturusBot"
KEYRING_USER = "discord-bot-token"
SETTINGS_FILE = DATA_DIR / "settings.json"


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


def _looks_like_token(token: str) -> bool:
    return len(token) >= 50 and token.count(".") == 2 and " " not in token


def get_token(reset: bool = False) -> str:
    """Return the stored token, asking for it (hidden input) if there is none."""
    if reset:
        forget_token()
    token = stored_token()
    if token:
        log.info("using the bot token from the %s credential store", keyring.get_keyring().name)
        return token
    if not interactive():
        raise SetupError("No bot token is stored yet. Start the bot once in a terminal window to enter it.")

    print("\nNo Discord bot token is stored on this computer yet.")
    print("Paste it below (Developer Portal -> your app -> Bot -> Reset Token).")
    print("Nothing will appear while you paste; that's normal.\n")
    for _ in range(3):
        token = getpass.getpass("Bot token: ").strip().strip('"').strip("'")
        if _looks_like_token(token):
            break
        print("That doesn't look like a bot token (three parts separated by dots). Try again.")
    else:
        raise SetupError("No valid token entered.")
    try:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, token)
    except KeyringError as e:
        raise SetupError(f"Can't save the token to the system credential store: {e}") from e
    print(f"Token saved in the {keyring.get_keyring().name} credential store (not in the program folder).\n")
    return token


# ------------------------------------------------------------------------- models


def _load_settings() -> Dict:
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception:
        log.exception("could not read %s; asking again", SETTINGS_FILE)
        return {}


def _save_settings(settings: Dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=1, sort_keys=True)
    os.replace(tmp, SETTINGS_FILE)


def _ask_yes_no(question: str, default: bool = False) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        answer = input(f"{question} {hint} ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes", "e", "evet"):
            return True
        if answer in ("n", "no", "h", "hayir", "hayır"):
            return False
        print("Please answer y or n.")


def setup_models(ask_again: bool = False) -> List[str]:
    """Install the models and return the enabled languages ("tr" always first)."""
    settings = _load_settings()
    if ask_again or "english" not in settings:
        if interactive():
            size = download_models.download_size_mb("en")
            print("\nTurkish speech-to-text is always installed.")
            settings["english"] = _ask_yes_no(
                f"Also install English speech-to-text? (downloads about {size} MB)")
            _save_settings(settings)
        else:
            settings.setdefault("english", False)
            log.info("not asking about English (no terminal); English stays off. Use --setup to change.")

    languages = ["tr"] + (["en"] if settings.get("english") else [])
    log.info("checking model files for: %s", ", ".join(languages))
    if not download_models.ensure(["tr"]):
        raise SetupError("The Turkish model could not be downloaded. Check the internet connection and start again.")
    if "en" in languages and not download_models.ensure(["en"]):
        log.error("the English model could not be downloaded; English is disabled for this run")
        languages = ["tr"]
    return languages
