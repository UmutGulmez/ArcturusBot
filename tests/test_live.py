"""Live mode: sentence cuts, the worker thread and the session, with a fake transcriber and fake Discord."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from arcturus.config import LiveSettings
from arcturus.live import LiveSession, TranscriptionWorker
from arcturus.voice.pcm import BYTES_PER_SECOND, FRAME_BYTES
from tests.conftest import make_user, voice_data

FRAMES_PER_SECOND = BYTES_PER_SECOND // FRAME_BYTES  # 50


class FakeVC:
    def __init__(self) -> None:
        self.listening = False
        self.sink = None
        self.connected = True

    def is_listening(self) -> bool:
        return self.listening

    def is_connected(self) -> bool:
        return self.connected

    def stop_listening(self) -> None:
        self.listening = False
        threading.Thread(target=self.sink.cleanup).start()  # voice_recv cleans up on another thread

    async def disconnect(self, force: bool = False) -> None:
        self.connected = False


class FakeChannel:
    name = "Genel Sohbet"
    guild = "TestGuild"
    id = 1

    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []

    async def send(self, content: str, allowed_mentions=None) -> None:
        self.sent.append((content, allowed_mentions))


async def fake_listen(vc, sink) -> None:
    vc.sink, vc.listening = sink, True


def fake_transcribe(pcm: bytes, language: str) -> str:
    return f"{language}:{len(pcm) // FRAME_BYTES} frames"


async def make_session(tmp_path, settings: LiveSettings, transcribe=fake_transcribe):
    channel = FakeChannel()
    session = LiveSession(
        vc=FakeVC(),
        voice_channel=channel,
        text_channel=channel,
        worker=TranscriptionWorker(transcribe),
        language_of={1: "tr", 2: "en"}.get,
        settings=settings,
        transcripts_dir=tmp_path / "transcripts",
        recordings_dir=tmp_path / "recordings",
    )
    await session.start(fake_listen)
    return session, channel


def speak(session: LiveSession, user, frames: int, frame: bytes) -> None:
    for _ in range(frames):
        session.sink.write(user, voice_data(frame))


def run(coro):
    return asyncio.run(coro)


def test_silence_ends_a_sentence_and_lines_are_posted_without_mentions(tmp_path, frame):
    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(silence_s=0.2))
        speak(session, make_user(1, "ayse", "Ayşe <@123>"), FRAMES_PER_SECOND, frame)
        await asyncio.sleep(0.5)  # longer than the silence gap -> cut by the timer
        assert session.stats["queued"] == 1
        await session.stop("stop")
        return session, channel

    session, channel = run(scenario())
    assert [c for c, _ in channel.sent] == ["Ayşe <@123>: tr:50 frames"]
    am = channel.sent[0][1]
    assert not (am.users or am.roles or am.everyone)
    lines = session.transcript_path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("# Live transcript of #Genel Sohbet")
    assert lines[1].endswith("] Ayşe <@123>: tr:50 frames")
    assert session.transcript_path.name.startswith("Genel_Sohbet_")


def test_max_length_cut_and_the_rest_continues(tmp_path, frame):
    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(silence_s=5, max_clip_s=1.0))
        speak(session, make_user(1, "a"), FRAMES_PER_SECOND + 30, frame)  # 1.6 s nonstop
        await session.stop("stop")
        return channel

    sent = [c for c, _ in run(scenario()).sent]
    assert sent == ["a: tr:50 frames", "a: tr:30 frames"]  # forced cut at exactly 1 s, rest at /stop


def test_short_clips_are_skipped(tmp_path, frame):
    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(min_clip_s=0.5))
        speak(session, make_user(1, "a"), 10, frame)  # 0.2 s
        await session.stop("stop")
        return session, channel

    session, channel = run(scenario())
    assert channel.sent == []
    assert session.stats == {"queued": 0, "skipped": 1, "lines": 0, "empty": 0, "failed": 0}


def test_user_leaving_flushes_only_their_buffer(tmp_path, frame):
    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(silence_s=5))
        speak(session, make_user(1, "a"), 30, frame)
        speak(session, make_user(2, "b"), 40, frame)
        session.sink.flush_user(2, "user-left")
        await asyncio.sleep(0.2)
        first = [c for c, _ in channel.sent]
        await session.stop("stop")
        return first, [c for c, _ in channel.sent]

    after_leave, after_stop = run(scenario())
    assert after_leave == ["b: en:40 frames"]
    assert after_stop == ["b: en:40 frames", "a: tr:30 frames"]


def test_parallel_speakers_get_separate_clips_in_queue_order(tmp_path, frame):
    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(silence_s=0.2))
        a, b = make_user(1, "a"), make_user(2, "b")
        for _ in range(30):
            session.sink.write(a, voice_data(frame))
            session.sink.write(b, voice_data(frame))
        await asyncio.sleep(0.5)
        await session.stop("stop")
        return channel

    sent = sorted(c for c, _ in run(scenario()).sent)
    assert sent == ["a: tr:30 frames", "b: en:30 frames"]


def test_failed_and_empty_transcripts_are_not_posted(tmp_path, frame):
    def flaky(pcm: bytes, language: str) -> str:
        if language == "en":
            raise RuntimeError("model broke")
        return ""

    async def scenario():
        session, channel = await make_session(tmp_path, LiveSettings(), transcribe=flaky)
        speak(session, make_user(1, "a"), 30, frame)
        speak(session, make_user(2, "b"), 30, frame)
        await session.stop("stop")
        return session, channel

    session, channel = run(scenario())
    assert channel.sent == []
    assert session.stats["failed"] == 1 and session.stats["empty"] == 1


def test_debug_audio_is_saved_only_when_enabled(tmp_path, frame):
    async def scenario(save: bool):
        session, _ = await make_session(tmp_path, LiveSettings(save_audio=save))
        speak(session, make_user(1, "Ayşe"), 30, frame)
        await session.stop("stop")
        return session

    assert run(scenario(False)).audio_dir is None
    saved = run(scenario(True)).audio_dir
    assert [p.name.split("_")[1] for p in saved.iterdir()] == ["Ayşe"]


def test_stop_is_idempotent_and_leaves_voice(tmp_path, frame):
    async def scenario():
        session, _ = await make_session(tmp_path, LiveSettings())
        await asyncio.gather(session.stop("stop"), session.stop("disconnected"))
        return session

    session = run(scenario())
    assert session.stop_reason == "stop"
    assert session.done.is_set()
    assert not session.vc.connected


def test_voice_callback_never_waits_for_the_model(tmp_path, frame):
    def slow(pcm: bytes, language: str) -> str:
        time.sleep(0.5)
        return "ok"

    async def scenario():
        session, _ = await make_session(tmp_path, LiveSettings(silence_s=0.05, min_clip_s=0))
        user = make_user(1, "a")
        worst = 0.0
        for _ in range(5):
            speak(session, user, 5, frame)
            start = time.perf_counter()
            session.sink.write(user, voice_data(frame))
            worst = max(worst, time.perf_counter() - start)
            await asyncio.sleep(0.1)  # let the timer cut, so clips pile up behind the slow model
        await session.stop("stop")
        return worst

    assert run(scenario()) < 0.05


@pytest.mark.parametrize("seconds,expected", [(15.0, 15 * BYTES_PER_SECOND), (1.01, BYTES_PER_SECOND)])
def test_max_clip_rounds_down_to_whole_frames(tmp_path, seconds, expected):
    async def scenario():
        session, _ = await make_session(tmp_path, LiveSettings(max_clip_s=seconds))
        await session.stop("stop")
        return session.max_bytes

    assert run(scenario()) == expected
