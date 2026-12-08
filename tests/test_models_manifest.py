import re

from arcturus.stt import LANGUAGES, models


def test_every_file_is_pinned_and_hashed():
    for f in models.FILES:
        assert f.language in LANGUAGES
        assert re.fullmatch(r"[0-9a-f]{40}", f.revision), f.name
        assert re.fullmatch(r"[0-9a-f]{64}", f.sha256), f.name
        assert f.url.startswith("https://huggingface.co/") and f.revision in f.url


def test_no_duplicate_destinations():
    destinations = [(f.folder, f.name) for f in models.FILES]
    assert len(destinations) == len(set(destinations))


def test_download_sizes_shown_to_the_user():
    assert models.download_size_mb("tr") == 43
    assert models.download_size_mb("en") == 161


def test_ensure_skips_files_that_are_already_verified(tmp_path, monkeypatch):
    f = models.files_for(["tr"])[-1]  # a small file
    dest = tmp_path / f.folder / f.name
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"x")
    monkeypatch.setattr(models, "FILES", [f._replace(sha256=models.sha256_of(dest))])
    monkeypatch.setattr(models, "_download", lambda *a: (_ for _ in ()).throw(AssertionError("downloaded")))
    assert models.ensure(["tr"], models_dir=tmp_path)
