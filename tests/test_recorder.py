import wave

from arcturus.voice.recorder import PerSpeakerWaveSink, report
from tests.conftest import make_user, voice_data


def test_one_wav_per_speaker_in_the_right_format(tmp_path, frame):
    sink = PerSpeakerWaveSink(tmp_path, "20261208-010203")
    alice, bob = make_user(1, "alice"), make_user(2, "bob")
    for _ in range(50):
        sink.write(alice, voice_data(frame))
    sink.write(bob, voice_data(frame))
    sink.write(None, voice_data(frame))  # speaker not known yet: dropped
    sink.cleanup()
    sink.write(alice, voice_data(frame))  # after close: ignored

    assert sink.unattributed_packets == 1
    assert sink.tracks[1].packets == 50
    with wave.open(str(tmp_path / "alice_20261208-010203.wav")) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (48000, 2, 2)
        assert w.getnframes() / w.getframerate() == 1.0
    assert (tmp_path / "bob_20261208-010203.wav").exists()


def test_unsafe_usernames_get_safe_file_names(tmp_path, frame):
    sink = PerSpeakerWaveSink(tmp_path, "x")
    sink.write(make_user(3, 'con:*?"<>|/'), voice_data(frame))
    sink.write(make_user(4, "şşş"), voice_data(frame))
    sink.cleanup()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["con_x.wav", "user4_x.wav"]


def test_silent_and_short_files_are_reported(tmp_path, frame):
    sink = PerSpeakerWaveSink(tmp_path, "x")
    for _ in range(10):
        sink.write(make_user(1, "quiet"), voice_data(bytes(len(frame))))
    sink.write(make_user(2, "brief"), voice_data(frame))
    sink.cleanup()
    text = report(sink)
    assert "all frames silent" in text
    assert "shorter than 10s" in text


def test_nobody_spoke(tmp_path):
    sink = PerSpeakerWaveSink(tmp_path, "x")
    sink.cleanup()
    assert report(sink).startswith("Nobody spoke")
