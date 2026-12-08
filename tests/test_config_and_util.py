from arcturus.config import LiveSettings, Settings, SttSettings
from arcturus.util import read_json, safe_filename, write_json_atomic


def test_defaults_when_nothing_is_set(monkeypatch):
    for name in (
        "GUILD_ID",
        "STT_THREADS",
        "STT_PAD_MS",
        "LIVE_SILENCE_MS",
        "LIVE_MAX_CLIP_S",
        "LIVE_MIN_CLIP_S",
        "LIVE_SAVE_AUDIO",
    ):
        monkeypatch.delenv(name, raising=False)
    s = Settings.from_env()
    assert s.guild_id is None
    assert s.stt == SttSettings(threads=2, pad_ms=0)
    assert s.live == LiveSettings(silence_s=0.7, max_clip_s=15.0, min_clip_s=0.5, save_audio=False)


def test_values_from_env(monkeypatch):
    monkeypatch.setenv("GUILD_ID", "123")
    monkeypatch.setenv("STT_THREADS", "4")
    monkeypatch.setenv("LIVE_SILENCE_MS", "500")
    monkeypatch.setenv("LIVE_SAVE_AUDIO", "1")
    s = Settings.from_env()
    assert s.guild_id == 123
    assert s.stt.threads == 4
    assert s.live.silence_s == 0.5
    assert s.live.save_audio is True


def test_bad_values_fall_back_to_defaults(monkeypatch):
    monkeypatch.setenv("GUILD_ID", "my server")
    monkeypatch.setenv("STT_THREADS", "lots")
    monkeypatch.setenv("LIVE_MIN_CLIP_S", "-1")
    monkeypatch.setenv("LIVE_MAX_CLIP_S", "0")
    s = Settings.from_env()
    assert s.guild_id is None
    assert s.stt.threads == 2
    assert s.live.min_clip_s == 0.5
    assert s.live.max_clip_s == 1.0  # clamped to at least 1 s


def test_safe_filename():
    assert safe_filename('con:*?"<>|/') == "con"
    assert safe_filename("Ayşe Yılmaz") == "Ay_e_Y_lmaz"
    assert safe_filename("Ayşe Yılmaz", unicode=True) == "Ayşe_Yılmaz"
    assert safe_filename("...", fallback="channel") == "channel"


def test_json_roundtrip(tmp_path):
    path = tmp_path / "sub" / "x.json"
    assert read_json(path) is None
    write_json_atomic(path, {"b": 1, "a": "ş"})
    assert read_json(path) == {"a": "ş", "b": 1}
    assert not path.with_suffix(".tmp").exists()
