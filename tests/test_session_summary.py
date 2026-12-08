"""The end-of-session message: transcript file attached when there is one."""

import asyncio
from types import SimpleNamespace

import discord

from arcturus.discord_bot.client import send_session_summary


def fake_session(tmp_path, lines: int):
    path = tmp_path / "General_20261208-120000.txt"
    path.write_text("# Live transcript\n[12:00:01] Ayşe: Merhaba\n", encoding="utf-8")
    return SimpleNamespace(summary="⏹️ ended", transcript_path=path, stats={"lines": lines})


class Recorder:
    def __init__(self, fail_with_file: bool = False) -> None:
        self.calls = []
        self.fail_with_file = fail_with_file

    async def send(self, content, **kwargs):
        if self.fail_with_file and "file" in kwargs:
            response = SimpleNamespace(status=403, reason="Forbidden")
            raise discord.Forbidden(response, {"message": "Missing Permissions", "code": 50013})
        self.calls.append((content, kwargs))


def test_transcript_is_attached(tmp_path):
    rec = Recorder()
    asyncio.run(send_session_summary(rec.send, fake_session(tmp_path, lines=1)))
    ((content, kwargs),) = rec.calls
    assert content == "⏹️ ended"
    assert kwargs["file"].filename == "General_20261208-120000.txt"
    assert not kwargs["allowed_mentions"].users


def test_nothing_attached_when_nothing_was_transcribed(tmp_path):
    rec = Recorder()
    asyncio.run(send_session_summary(rec.send, fake_session(tmp_path, lines=0)))
    ((content, kwargs),) = rec.calls
    assert "file" not in kwargs


def test_summary_still_posted_when_the_attachment_is_refused(tmp_path):
    rec = Recorder(fail_with_file=True)
    asyncio.run(send_session_summary(rec.send, fake_session(tmp_path, lines=3)))
    ((content, kwargs),) = rec.calls
    assert content.startswith("⏹️ ended\n(Couldn't attach the transcript file: Missing Permissions")
    assert "file" not in kwargs
