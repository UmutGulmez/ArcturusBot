"""Small persistent stores in data/ (JSON files)."""

from __future__ import annotations

import logging
from pathlib import Path

from arcturus.stt import DEFAULT_LANGUAGE, LANGUAGES
from arcturus.util import read_json, write_json_atomic

log = logging.getLogger(__name__)


class UserLanguages:
    """Each user's transcription language (default Turkish), kept in data/languages.json."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._langs: dict[str, str] = {}
        try:
            loaded = read_json(path) or {}
            self._langs = {str(k): v for k, v in loaded.items() if v in LANGUAGES}
        except Exception:
            log.exception("could not read %s; starting with defaults", path)

    def get(self, user_id: int) -> str:
        return self._langs.get(str(user_id), DEFAULT_LANGUAGE)

    def set(self, user_id: int, language: str) -> None:
        self._langs[str(user_id)] = language
        write_json_atomic(self.path, self._langs)
