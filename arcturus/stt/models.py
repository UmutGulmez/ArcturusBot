"""Model files: where they come from, and downloading + verifying them into models/.

Every file comes from a pinned Hugging Face commit and is checked against a
pinned SHA-256. Files that are already present and correct are skipped.
"""

from __future__ import annotations

import hashlib
import logging
import sys
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NamedTuple

from arcturus.config import MODELS_DIR

KULAK_REPO = "ufakai/ufakzeka-kulak"
KULAK_REV = "886194bb06f71460169cd741e1fd8ed515fd9d1c"
WHISPER_REPO = "csukuangfj/sherpa-onnx-whisper-base.en"
WHISPER_REV = "59eea950fc76df2453efb57e6c0fd334548e8ffe"

CHUNK = 1 << 20

log = logging.getLogger(__name__)


class ModelFile(NamedTuple):
    language: str
    repo: str
    revision: str
    remote: str  # path inside the Hugging Face repo
    folder: str  # folder under models/
    name: str  # local file name
    sha256: str
    size: int  # bytes; for the progress display and the size shown to the user (0 = small/unknown)

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.remote}"


ProgressFn = Callable[["ModelFile", int, int], None]

# fmt: off
FILES: list[ModelFile] = [
    # Turkish: ufakzeka-kulak, int8 TDT files for sherpa-onnx (hashes from the repo's SHA256SUMS).
    ModelFile("tr", KULAK_REPO, KULAK_REV, "sherpa-onnx-tdt/encoder.int8.onnx", "kulak-tdt-int8",
              "encoder.int8.onnx", "8b19aa33674fc55ef6a37f01569be19e1b7fed5057ec1bea483c19d3ef07e4ea", 37776818),
    ModelFile("tr", KULAK_REPO, KULAK_REV, "sherpa-onnx-tdt/decoder.int8.onnx", "kulak-tdt-int8",
              "decoder.int8.onnx", "ef9ae1cc76112970f959da1351b702436ace8a3c94e7631952ba54cb4c806919", 3955864),
    ModelFile("tr", KULAK_REPO, KULAK_REV, "sherpa-onnx-tdt/joiner.int8.onnx", "kulak-tdt-int8",
              "joiner.int8.onnx", "526499204410eb962dac609aed2140dbeff8d5f7e98037c187d735031ef80664", 1247562),
    ModelFile("tr", KULAK_REPO, KULAK_REV, "sherpa-onnx-tdt/tokens.txt", "kulak-tdt-int8",
              "tokens.txt", "af3092629f214e420ee9a4b563663227cd1998cdd23e1a08a41d489142499c03", 10138),
    ModelFile("tr", KULAK_REPO, KULAK_REV, "LICENSE", "kulak-tdt-int8",
              "LICENSE", "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30", 0),
    ModelFile("tr", KULAK_REPO, KULAK_REV, "ATTRIBUTION.md", "kulak-tdt-int8",
              "ATTRIBUTION.md", "75c4c24277e818af05be751933a69d1317a4d43bbbe075dda996a7248221e3b6", 0),
    # English: Whisper base.en, int8, official sherpa-onnx export (hashes from Hugging Face LFS metadata;
    # tokens.txt is a plain git blob, its sha256 was computed from the blob matching git id 3480e077).
    ModelFile("en", WHISPER_REPO, WHISPER_REV, "base.en-encoder.int8.onnx", "whisper-base.en-int8",
              "base.en-encoder.int8.onnx", "ef6b936f4c9b1d90a3b68634b60c4ed8576b26172b33c2535ec0e933c9edb823",
              29120534),
    ModelFile("en", WHISPER_REPO, WHISPER_REV, "base.en-decoder.int8.onnx", "whisper-base.en-int8",
              "base.en-decoder.int8.onnx", "f7162ad6db2dbef16cfaeaa7f945b9d7dd9c1b8d472f6aca82f2273d185e4d41",
              130669978),
    ModelFile("en", WHISPER_REPO, WHISPER_REV, "base.en-tokens.txt", "whisper-base.en-int8",
              "base.en-tokens.txt", "306cd27f03c1a714eca7108e03d66b7dc042abe8c258b44c199a7ed9838dd930", 835554),
]
# fmt: on


def files_for(languages: Iterable[str]) -> list[ModelFile]:
    wanted = set(languages)
    return [f for f in FILES if f.language in wanted]


def download_size_mb(language: str) -> int:
    return round(sum(f.size for f in files_for([language])) / 1e6)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _download(url: str, dest: Path, expected: str, on_progress: Callable[[int, int], None] | None = None) -> None:
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "model-downloader"})
    with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while block := response.read(CHUNK):
            out.write(block)
            h.update(block)
            done += len(block)
            if on_progress is not None:
                on_progress(done, total)
            elif total > CHUNK:
                print(f"\r  {done / 1e6:7.1f} / {total / 1e6:.1f} MB", end="", flush=True)
    if on_progress is None and total > CHUNK:
        print()
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {dest.name}: got {h.hexdigest()}, expected {expected}")
    tmp.replace(dest)


def ensure(
    languages: Iterable[str],
    models_dir: Path = MODELS_DIR,
    on_progress: ProgressFn | None = None,
) -> bool:
    """Make sure the model files for `languages` are present and verified. Returns True on success.

    Without `on_progress` it prints plain progress lines (for tools/download_models.py).
    With it, it prints nothing and calls `on_progress(file, done_bytes, total_bytes)` while
    downloading; failures are logged.
    """
    failed = 0
    for f in files_for(languages):
        dest = models_dir / f.folder / f.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and sha256_of(dest) == f.sha256:
            continue
        if on_progress is None:
            print(f"Downloading {f.folder}/{f.name}")
        report = (lambda done, total, f=f: on_progress(f, done, total)) if on_progress else None
        try:
            _download(f.url, dest, f.sha256, report)
        except Exception as e:  # keep going so one failure doesn't hide the others
            failed += 1
            log.warning("could not download %s/%s: %s", f.folder, f.name, e)
            if on_progress is None:
                print(f"FAILED {f.folder}/{f.name}: {e}", file=sys.stderr)
    return failed == 0
