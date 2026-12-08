"""Start-up questions, without touching the real credential store or the network."""

import pytest

from arcturus import onboarding

TOKEN = "MTU3OTY0NzIzMzc3ODAwMDA1Mw.FAKE00.abcdefghijklmnopqrstuvwxyz0123456789ABCD"


@pytest.fixture
def keyring_memory(monkeypatch):
    store = {}
    monkeypatch.setattr(onboarding.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(onboarding.keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(onboarding.keyring, "delete_password", lambda s, u: store.pop((s, u), None))
    return store


@pytest.fixture
def no_downloads(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(onboarding.models, "ensure", lambda langs, **kw: calls.append(list(langs)) or True)
    monkeypatch.setattr(onboarding, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(onboarding, "interactive", lambda: True)
    return calls


def answers(monkeypatch, *replies):
    it = iter(replies)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(it))


def test_token_format_check():
    assert onboarding.looks_like_token(TOKEN)
    assert not onboarding.looks_like_token("not a token")
    assert not onboarding.looks_like_token(TOKEN.replace(".", "", 1))


def test_token_is_asked_once_then_stored(monkeypatch, keyring_memory):
    monkeypatch.setattr(onboarding, "interactive", lambda: True)
    typed = iter(["nope", f'"{TOKEN}"'])
    monkeypatch.setattr(onboarding.ui.getpass, "getpass", lambda prompt="": next(typed))
    assert onboarding.get_token() == TOKEN
    monkeypatch.setattr(onboarding.ui.getpass, "getpass", lambda prompt="": pytest.fail("asked again"))
    assert onboarding.get_token() == TOKEN
    onboarding.forget_token()
    assert onboarding.stored_token() == ""


def test_without_a_terminal_a_missing_token_is_an_error(monkeypatch, keyring_memory):
    monkeypatch.setattr(onboarding, "interactive", lambda: False)
    with pytest.raises(onboarding.SetupError):
        onboarding.get_token()


def test_english_question_is_remembered(monkeypatch, no_downloads):
    answers(monkeypatch, "maybe", "n")
    assert onboarding.setup_models() == ["tr"]
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("asked again"))
    assert onboarding.setup_models() == ["tr"]
    answers(monkeypatch, "evet")
    assert onboarding.setup_models(ask_again=True) == ["tr", "en"]
    assert no_downloads[-2:] == [["tr"], ["en"]]


def test_without_a_terminal_english_stays_off(monkeypatch, no_downloads):
    monkeypatch.setattr(onboarding, "interactive", lambda: False)
    assert onboarding.setup_models() == ["tr"]


def test_failed_turkish_download_stops_start_up(monkeypatch, no_downloads):
    answers(monkeypatch, "n")
    monkeypatch.setattr(onboarding.models, "ensure", lambda langs, **kw: False)
    with pytest.raises(onboarding.SetupError):
        onboarding.setup_models()
