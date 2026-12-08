"""The transcriber's own logic, with sherpa-onnx's recognizer replaced by a fake."""

from types import SimpleNamespace

import numpy as np
import pytest

from arcturus.config import SttSettings
from arcturus.stt import models, transcriber


class FakeRecognizer:
    def __init__(self) -> None:
        self.samples = None

    def create_stream(self):
        stream = SimpleNamespace(result=SimpleNamespace(text="  hello  "))
        stream.accept_waveform = lambda rate, samples: setattr(self, "samples", (rate, samples))
        return stream

    def decode_stream(self, stream) -> None:
        pass


@pytest.fixture
def fake(monkeypatch):
    rec = FakeRecognizer()
    monkeypatch.setattr(transcriber, "get_recognizer", lambda language: rec)
    transcriber.configure(SttSettings())
    yield rec
    transcriber.configure(SttSettings())


PCM = np.full(48000 * 2, 1000, dtype=np.int16).tobytes()  # 1 s of 48 kHz stereo


def test_turkish_gets_gain_8_and_english_none(fake):
    transcriber.transcribe(PCM, "en")
    _, en = fake.samples
    transcriber.transcribe(PCM, "tr")
    rate, tr = fake.samples
    assert rate == 16000
    assert tr.dtype == np.float32
    np.testing.assert_allclose(tr, en * 8, rtol=1e-6)


def test_text_is_stripped(fake):
    assert transcriber.transcribe(PCM, "tr") == "hello"


def test_empty_audio_returns_empty_text(fake):
    assert transcriber.transcribe(b"", "tr") == ""
    assert fake.samples is None


def test_padding_setting_adds_silence_on_both_sides(fake):
    transcriber.configure(SttSettings(pad_ms=250))
    transcriber.transcribe(PCM, "en")
    _, samples = fake.samples
    assert len(samples) == 16000 + 2 * 4000


def test_unknown_language_is_rejected():
    with pytest.raises(ValueError):
        transcriber.get_recognizer("de")


def test_the_files_the_transcriber_loads_are_all_in_the_download_manifest():
    manifest = {(f.folder, f.name) for f in models.FILES}
    for folder, names in (
        (transcriber.KULAK_DIR.name, transcriber.KULAK_FILES),
        (transcriber.WHISPER_DIR.name, transcriber.WHISPER_FILES),
    ):
        for name in names:
            assert (folder, name) in manifest
