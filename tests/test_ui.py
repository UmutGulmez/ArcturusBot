"""Console helpers in plain mode (no terminal: no colors or animation), as in CI and pipes."""

import pytest

from arcturus import __version__, ui


def test_banner_shows_name_and_version(capsys):
    ui.banner()
    out = capsys.readouterr().out
    assert "ArcturusBot" in out and __version__ in out


def test_progress_bar():
    assert ui.progress_bar(0, 100, width=10).startswith(ui.BAR_EMPTY * 10)
    bar = ui.progress_bar(12_000_000, 24_000_000, width=10)
    assert bar.startswith(ui.BAR_FULL * 5 + ui.BAR_EMPTY * 5)
    assert "50%" in bar and "12.0/24.0 MB" in bar
    assert "0%" in ui.progress_bar(5, 0)  # unknown total doesn't crash


def test_status_success_and_custom_text(capsys):
    with ui.Status("Checking things") as status:
        status.update("Still checking")
        status.succeed("All good")
        status.failed("ignored: already finished")
    out = capsys.readouterr().out.splitlines()
    assert out == ["  … Checking things", f"  {ui.OK} All good"]


def test_status_marks_failure_when_an_exception_escapes(capsys):
    with pytest.raises(RuntimeError), ui.Status("Connecting"):
        raise RuntimeError("boom")
    assert capsys.readouterr().out.splitlines()[-1] == f"  {ui.FAIL} Connecting"


def test_yes_no_question_repeats_until_understood(monkeypatch, capsys):
    replies = iter(["maybe", "evet"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    assert ui.ask_yes_no("Install?", yes=("y", "evet")) is True
    assert "Please answer y or n." in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert ui.ask_yes_no("Install?", default=False) is False
