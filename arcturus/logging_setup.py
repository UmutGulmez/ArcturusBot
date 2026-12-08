"""Log everything to bot.log next to the app; keep the console readable.

The console shows warnings and errors only (the friendly start-up lines come from
arcturus.ui). With --verbose it shows the full log, as bot.log does.
"""

from __future__ import annotations

import logging
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
CONSOLE_FORMAT = "  %(levelname)s: %(message)s"


def setup_logging(log_file: Path, verbose: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setLevel(logging.INFO if verbose else logging.WARNING)
    console.setFormatter(logging.Formatter(FORMAT if verbose else CONSOLE_FORMAT))
    root.addHandler(console)
