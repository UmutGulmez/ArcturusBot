"""Friendly console output for start-up: banner, spinners, ✔/✖ lines, progress bars, questions.

No dependencies: plain ANSI escape codes, switched on for Windows consoles at start.
Colors and animation turn off when output isn't a terminal or NO_COLOR is set; everything
still prints as plain text then. Detailed logs go to bot.log (and the console with --verbose).
"""

from __future__ import annotations

import getpass
import itertools
import os
import sys
import threading

from arcturus import __version__

_enabled = False  # colors + animation


def _enable_windows_ansi() -> bool:
    """Turn on ANSI escape handling in the Windows console (Windows 10+)."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        return False


def _can_encode(text: str) -> bool:
    try:
        text.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def init() -> None:
    """Decide whether to use colors and animation. Call once at start-up."""
    global _enabled, OK, FAIL, WARN, ASK, SPINNER, BAR_FULL, BAR_EMPTY
    tty = sys.stdout is not None and sys.stdout.isatty()
    _enabled = tty and not os.getenv("NO_COLOR") and (os.name != "nt" or _enable_windows_ansi())
    if not _can_encode("✔✖⚠?⠋█░"):
        OK, FAIL, WARN, ASK, SPINNER, BAR_FULL, BAR_EMPTY = "+", "x", "!", "?", "|/-\\", "#", "-"


OK, FAIL, WARN, ASK = "✔", "✖", "⚠", "?"
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
BAR_FULL, BAR_EMPTY = "█", "░"


def _style(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _enabled else text


def bold(text: str) -> str:
    return _style(text, "1")


def dim(text: str) -> str:
    return _style(text, "2")


def cyan(text: str) -> str:
    return _style(text, "36")


def green(text: str) -> str:
    return _style(text, "32")


def red(text: str) -> str:
    return _style(text, "31")


def yellow(text: str) -> str:
    return _style(text, "33")


# ------------------------------------------------------------------- one-liners


def banner() -> None:
    print()
    print(f"  {bold(cyan('ArcturusBot'))} {dim('v' + __version__)}")
    print(f"  {dim('Discord voice recording & transcription')}")
    print()


def ok(text: str) -> None:
    print(f"  {green(OK)} {text}")


def fail(text: str) -> None:
    print(f"  {red(FAIL)} {text}")


def warn(text: str) -> None:
    print(f"  {yellow(WARN)} {text}")


def note(text: str) -> None:
    print(f"    {dim(text)}")


def progress_bar(done: int, total: int, width: int = 20) -> str:
    """`[█████░░░░░]  50%  12.0/24.0 MB`"""
    fraction = min(1.0, done / total) if total else 0.0
    filled = round(width * fraction)
    bar = BAR_FULL * filled + BAR_EMPTY * (width - filled)
    return f"{bar} {fraction * 100:3.0f}%  {done / 1e6:.1f}/{total / 1e6:.1f} MB"


# ------------------------------------------------------------------- questions


def ask_yes_no(question: str, default: bool = False, yes=("y", "yes"), no=("n", "no")) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        answer = input(f"  {cyan(ASK)} {bold(question)} {dim(hint)} › ").strip().lower()
        if not answer:
            return default
        if answer in yes:
            return True
        if answer in no:
            return False
        note("Please answer y or n.")


def ask_secret(question: str) -> str:
    return getpass.getpass(f"  {cyan(ASK)} {bold(question)} › ")


def pause_if_double_clicked() -> None:
    """In the packaged app, keep the window open after an error so it can be read."""
    if getattr(sys, "frozen", False) and sys.stdin is not None and sys.stdin.isatty():
        try:
            input(f"\n  {dim('Press Enter to close this window.')}")
        except (EOFError, KeyboardInterrupt):
            pass


# ------------------------------------------------------------------- spinner


class Status:
    """A line with a spinner while something runs, replaced by ✔/✖ when it finishes.

    with ui.Status("Connecting to Discord") as status:
        ...
        status.update("Downloading … 40%")
    # ends with ✔ (or ✖ if an exception escaped); status.succeed("custom text") to change it
    """

    def __init__(self, text: str) -> None:
        self.text = text
        self._final: tuple[str, str] | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> Status:
        if _enabled:
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()
        else:
            print(f"  … {self.text}")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._final is None:
            self._final = ("fail", self.text) if exc_type else ("ok", self.text)
        self.finish()

    def update(self, text: str) -> None:
        with self._lock:
            self.text = text

    def succeed(self, text: str | None = None) -> None:
        if not self.done:
            self._final = ("ok", text or self.text)
            self.finish()

    def failed(self, text: str | None = None) -> None:
        if not self.done:
            self._final = ("fail", text or self.text)
            self.finish()

    @property
    def done(self) -> bool:
        return self._stop.is_set()

    def finish(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            sys.stdout.write("\r\033[2K")
        kind, text = self._final or ("ok", self.text)
        (ok if kind == "ok" else fail)(text)

    def _spin(self) -> None:
        for frame in itertools.cycle(SPINNER):
            if self._stop.wait(0.08):
                return
            with self._lock:
                line = f"\r\033[2K  {cyan(frame)} {self.text}"
            sys.stdout.write(line)
            sys.stdout.flush()
