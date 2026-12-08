"""Folders the app uses, resolved relative to the app folder (not the working directory).

When packaged as an .exe (PyInstaller sets sys.frozen), the app folder is the one
holding the .exe; otherwise it's the folder holding these .py files.
"""

from __future__ import annotations

import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = app_dir()
RECORDINGS_DIR = APP_DIR / "recordings"
MODELS_DIR = APP_DIR / "models"
DATA_DIR = APP_DIR / "data"
TRANSCRIPTS_DIR = APP_DIR / "transcripts"
LOG_FILE = APP_DIR / "bot.log"
ENV_FILE = APP_DIR / ".env"
