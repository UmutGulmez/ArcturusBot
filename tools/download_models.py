"""Download and verify the speech-to-text models into models/.

The bot does this itself at start-up; this script is for doing it by hand.

    python tools/download_models.py              # Turkish + English
    python tools/download_models.py --lang tr    # one language
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # make `arcturus` importable

from arcturus.config import MODELS_DIR  # noqa: E402
from arcturus.stt import models  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify the speech-to-text models.")
    parser.add_argument("--lang", choices=["tr", "en", "all"], default="all")
    args = parser.parse_args()
    languages = ["tr", "en"] if args.lang == "all" else [args.lang]
    print(f"Models folder: {MODELS_DIR}")
    if not models.ensure(languages):
        print("Some files failed. Run the script again.", file=sys.stderr)
        return 1
    print("All requested model files are present and verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
