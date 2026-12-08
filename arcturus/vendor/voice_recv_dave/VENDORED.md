# Vendored: voice-recv-dave

These files are a verbatim copy of third-party code. Do not edit them here.

- Source: https://github.com/omarthailand2231/voice-recv-dave
- Commit: `bd6e5e956d0ce626e6f7da234890891cba3e9b87` (2026-11-24, package version 0.1.0)
- License: MIT (see `LICENSE` in this folder)
- Copied into `arcturus/vendor/voice_recv_dave/` (moved there from the repo root on 2026-12-08;
  file contents unchanged, hashes below still match): `__init__.py`, `_helpers.py`, `_mix.py`, `_patch.py`, and `LICENSE`.
  Tests, examples and CI files from the repo were not copied.
- Reviewed 2026-12-08: no network, subprocess, eval/exec, env or file access
  (other than `TimeMixSink`'s own WAV writer, which this bot doesn't use).

SHA-256 at copy time:

```
3e2d317653d3c9a60e2377040c495ea3e59cec920b05704ed52d15ec0451605b  __init__.py
47c019b166c4219713cdab9a13cbb830286b115c5c4ae3c49d898b643a72c7f1  _helpers.py
306cc57f81365638b1f38bf698a4c171fe5b55c892e14cc597b6cfb02e6cb07c  _mix.py
2ed27098f0ea1b725f8a8512811d45cf146e2d8c4b23e3ad55764e2cd990e5f4  _patch.py
1610ed0ba68db503d2f101c04b14580b028e0d90fb34cf90adba95b60b6f1a9f  LICENSE
```

Known issue with upstream docs: its README/pyproject require `davey>=0.2.0`, but
davey 0.2.0 is incompatible with discord.py 2.7.1 (the DAVE session never becomes
ready). This project pins davey 0.1.7 instead; the vendored code works with it
(upstream test suite passes).

How to update: see "Updating voice_recv_dave" in the project README.
