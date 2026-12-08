"""Download the speech-to-text models into models/ (next to the app).

Every file comes from a pinned Hugging Face commit and is checked against a
pinned SHA-256. Files that are already present and correct are skipped.

The bot calls ensure() at startup (Turkish always, English only if enabled).
It also works on its own:

    python download_models.py            # Turkish + English
    python download_models.py --lang tr  # one language
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path
from typing import Iterable, List, NamedTuple

from paths import MODELS_DIR

KULAK_REPO = "ufakai/ufakzeka-kulak"
KULAK_REV = "886194bb06f71460169cd741e1fd8ed515fd9d1c"
WHISPER_REPO = "csukuangfj/sherpa-onnx-whisper-base.en"
WHISPER_REV = "59eea950fc76df2453efb57e6c0fd334548e8ffe"


class ModelFile(NamedTuple):
    language: str
    repo: str
    revision: str
    remote: str  # path inside the Hugging Face repo
    folder: str  # folder under models/
    name: str    # local file name
    sha256: str
    size: int    # bytes, for the progress display and the size shown to the user


FILES: List[ModelFile] = [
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

CHUNK = 1 << 20


def files_for(languages: Iterable[str]) -> List[ModelFile]:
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


def _download(url: str, dest: Path, expected: str) -> None:
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "model-downloader"})
    with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            block = response.read(CHUNK)
            if not block:
                break
            out.write(block)
            h.update(block)
            done += len(block)
            if total > CHUNK:
                print(f"\r  {done / 1e6:7.1f} / {total / 1e6:.1f} MB", end="", flush=True)
    if total > CHUNK:
        print()
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 mismatch for {dest.name}: got {h.hexdigest()}, expected {expected}")
    tmp.replace(dest)


def ensure(languages: Iterable[str]) -> bool:
    """Make sure the model files for `languages` are present and verified. Returns True on success."""
    failed = 0
    for f in files_for(languages):
        dest = MODELS_DIR / f.folder / f.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and sha256_of(dest) == f.sha256:
            continue
        print(f"Downloading {f.folder}/{f.name}")
        url = f"https://huggingface.co/{f.repo}/resolve/{f.revision}/{f.remote}"
        try:
            _download(url, dest, f.sha256)
        except Exception as e:  # keep going so one failure doesn't hide the others
            failed += 1
            print(f"FAILED {f.folder}/{f.name}: {e}", file=sys.stderr)
    return failed == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Download and verify the speech-to-text models.")
    parser.add_argument("--lang", choices=["tr", "en", "all"], default="all")
    args = parser.parse_args()
    languages = ["tr", "en"] if args.lang == "all" else [args.lang]
    print(f"Models folder: {MODELS_DIR}")
    if not ensure(languages):
        print("Some files failed. Run the script again.", file=sys.stderr)
        return 1
    print("All requested model files are present and verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
