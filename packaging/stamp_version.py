"""Write a version number into arcturus/__init__.py (used by the build workflow).

    python packaging/stamp_version.py 0.2.0

The banner, `--version` and the release all show this number.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / "arcturus" / "__init__.py"
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
LINE = re.compile(r'^__version__ = "[^"]*"$', re.MULTILINE)


def stamp(version: str, init: Path = INIT) -> None:
    if not VERSION.match(version):
        raise SystemExit(f"Version must look like 1.2.3 (got {version!r})")
    text = init.read_text(encoding="utf-8")
    new, count = LINE.subn(f'__version__ = "{version}"', text)
    if count != 1:
        raise SystemExit(f"Expected exactly one __version__ line in {init}, found {count}")
    init.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python packaging/stamp_version.py 1.2.3")
    stamp(sys.argv[1])
    print(f"version set to {sys.argv[1]}")
