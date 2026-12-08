"""Every path and setting the app uses, in one place.

Paths are relative to the app folder, never the working directory: next to the
.exe when packaged (PyInstaller sets sys.frozen), otherwise the repository root
(the folder holding bot.py).

Settings come from the optional .env file next to the app. The bot token is
never read from here; see arcturus.onboarding.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger(__name__)


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_DIR = _app_dir()
RECORDINGS_DIR = APP_DIR / "recordings"
MODELS_DIR = APP_DIR / "models"
DATA_DIR = APP_DIR / "data"
TRANSCRIPTS_DIR = APP_DIR / "transcripts"
LOG_FILE = APP_DIR / "bot.log"
ENV_FILE = APP_DIR / ".env"


def load_env_file() -> None:
    """Load optional settings from .env into the environment (existing variables win)."""
    load_dotenv(ENV_FILE)


# ----------------------------------------------------------------- env parsing


def env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        log.warning("%s must be a whole number; using %d", name, default)
        return default
    return value if minimum is None else max(minimum, value)


def env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number; using %s", name, raw, default)
        return default
    if value < 0:
        log.warning("%s must not be negative; using %s", name, default)
        return default
    return value


def env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


# -------------------------------------------------------------------- settings


@dataclass(frozen=True)
class SttSettings:
    threads: int = 2  # CPU threads per model (STT_THREADS)
    pad_ms: int = 0  # silence added around each clip, for experiments (STT_PAD_MS)

    @classmethod
    def from_env(cls) -> SttSettings:
        return cls(
            threads=env_int("STT_THREADS", 2, minimum=1),
            pad_ms=env_int("STT_PAD_MS", 0, minimum=0),
        )


@dataclass(frozen=True)
class LiveSettings:
    silence_s: float = 0.7  # end a sentence after this long without packets (LIVE_SILENCE_MS)
    max_clip_s: float = 15.0  # force a cut at this length (LIVE_MAX_CLIP_S)
    min_clip_s: float = 0.5  # drop clips shorter than this (LIVE_MIN_CLIP_S)
    save_audio: bool = False  # debug: also save each clip as a WAV (LIVE_SAVE_AUDIO)

    @classmethod
    def from_env(cls) -> LiveSettings:
        return cls(
            silence_s=env_float("LIVE_SILENCE_MS", 700) / 1000,
            max_clip_s=max(1.0, env_float("LIVE_MAX_CLIP_S", 15.0)),
            min_clip_s=env_float("LIVE_MIN_CLIP_S", 0.5),
            save_audio=env_bool("LIVE_SAVE_AUDIO"),
        )


@dataclass(frozen=True)
class Settings:
    guild_id: int | None = None  # sync commands to this server only, for instant updates (GUILD_ID)
    stt: SttSettings = field(default_factory=SttSettings)
    live: LiveSettings = field(default_factory=LiveSettings)

    @classmethod
    def from_env(cls) -> Settings:
        raw = os.getenv("GUILD_ID", "").strip()
        guild_id = int(raw) if raw.isdigit() else None
        if raw and guild_id is None:
            log.warning("GUILD_ID in .env is not a number; syncing commands globally instead")
        return cls(guild_id=guild_id, stt=SttSettings.from_env(), live=LiveSettings.from_env())
