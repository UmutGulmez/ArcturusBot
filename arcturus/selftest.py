"""--self-test: check that a build contains everything it needs.

No token, network or models are required. The Windows build workflow runs it on the
built .exe; it's also handy after copying the app to a new computer.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from discord.opus import Decoder as OpusDecoder

from arcturus.config import APP_DIR
from arcturus.voice.connection import load_opus_on_macos


def _opus() -> str:
    load_opus_on_macos()
    pcm = OpusDecoder().decode(b"\xf8\xff\xfe", fec=False)  # loads the Opus library if needed
    return f"decoded {len(pcm)} bytes"


def _stt() -> str:
    from arcturus.stt import transcriber

    x = transcriber.to_model_input(np.zeros(48000 * 2, dtype=np.int16))
    return f"resampled 1 s of 48 kHz stereo to {len(x)} samples"


def _dave() -> str:
    import davey

    from arcturus.vendor import voice_recv_dave

    if not voice_recv_dave.install():
        raise RuntimeError("davey missing")
    return f"davey {getattr(davey, '__version__', '?')}"


def _credentials() -> str:
    import keyring

    return keyring.get_keyring().name


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("Opus", _opus),
    ("speech-to-text stack (sherpa-onnx, numpy, scipy)", _stt),
    ("DAVE receive (davey + voice_recv_dave)", _dave),
    ("credential store (keyring)", _credentials),
]


def run() -> int:
    """Print one line per check; return the process exit code."""
    problems: list[str] = []
    for name, check in CHECKS:
        try:
            detail = check()
            print(f"ok    {name}{': ' + detail if detail else ''}")
        except Exception as e:
            problems.append(name)
            print(f"FAIL  {name}: {type(e).__name__}: {e}")
    print(f"app folder: {APP_DIR}")
    if problems:
        print(f"SELF-TEST FAILED: {', '.join(problems)}")
        return 1
    print("SELF-TEST PASSED")
    return 0
