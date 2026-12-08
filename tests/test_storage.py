import json

from arcturus.storage import UserLanguages


def test_default_is_turkish(tmp_path):
    assert UserLanguages(tmp_path / "languages.json").get(1) == "tr"


def test_choice_persists(tmp_path):
    path = tmp_path / "data" / "languages.json"
    UserLanguages(path).set(42, "en")
    assert UserLanguages(path).get(42) == "en"


def test_unknown_languages_in_the_file_are_ignored(tmp_path):
    path = tmp_path / "languages.json"
    path.write_text(json.dumps({"1": "en", "2": "de"}))
    store = UserLanguages(path)
    assert store.get(1) == "en"
    assert store.get(2) == "tr"


def test_corrupt_file_starts_with_defaults(tmp_path):
    path = tmp_path / "languages.json"
    path.write_text("{not json")
    assert UserLanguages(path).get(1) == "tr"
