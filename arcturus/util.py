"""Small helpers with no Discord or audio dependencies."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

_UNSAFE_ASCII = re.compile(r"[^A-Za-z0-9._-]+")
_UNSAFE_UNICODE = re.compile(r"[^\w.-]+")  # \w keeps letters like ş, ğ, ı, which Windows allows


def safe_filename(name: str, *, unicode: bool = False, fallback: str = "") -> str:
    """Turn a user or channel name into something safe for a Windows file name.

    ASCII mode is used for /record files, Unicode mode for live-mode files.
    """
    pattern = _UNSAFE_UNICODE if unicode else _UNSAFE_ASCII
    return pattern.sub("_", name).strip("._") or fallback


def read_json(path: Path) -> Any:
    """Return the parsed file, or None if it doesn't exist. Other errors propagate."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def write_json_atomic(path: Path, data: Any) -> None:
    """Write JSON so a crash mid-write never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
