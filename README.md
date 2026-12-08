# Voice receive + speech-to-text bot

A Discord bot that receives voice, including in DAVE (end-to-end encrypted)
calls, and transcribes it locally. `/record` joins your voice channel, records
10 seconds, saves one WAV per speaker in `recordings/`, leaves, replies with
the file names, and posts each speaker's transcript (Turkish or English, set
per user with `/language`).

Output: 48 kHz, stereo, 16-bit PCM WAV, named `<username>_<YYYYmmdd-HHMMSS>.wav`.

## 1. Discord Developer Portal setup

1. Go to https://discord.com/developers/applications and click **New Application**.
2. **Bot** tab:
   - Click **Reset Token** and copy the token. The bot asks for it on first start (see below). Don't share it.
   - Privileged Gateway Intents: none needed. Leave them off.
3. **OAuth2 → URL Generator**:
   - Scopes: `bot` and `applications.commands`
   - Bot permissions: **View Channels**, **Send Messages**, **Attach Files**, **Connect**
     (permissions integer `1084416`)
   - Open the generated URL and add the bot to your server.

The bot must not be **server-deafened**: Discord sends no audio to a deafened bot.

## 2. Get the app

**Option A: the Windows app (no Python needed).** Build it on GitHub (see
"Building the Windows app" below), download the `ArcturusBot-windows-x64-N` zip
from the workflow run, unzip it anywhere, and double-click `ArcturusBot.exe`.

**Option B: run from source.** You need **Python 3.12** (3.11–3.13 work; davey has no Windows wheel for 3.10 or older).
Install it from python.org and tick "Add python.exe to PATH".

In PowerShell, in this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Optional: copy `.env.example` to `.env` and set `GUILD_ID=` to your server ID
(right-click the server → Copy Server ID, with Developer Mode on), so commands
appear right away instead of after global sync. The token does **not** go in `.env`.

If PowerShell blocks `Activate.ps1`, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

The Opus library needed for decoding ships inside discord.py on Windows; nothing
extra to install.

### Install on macOS (for testing)

```bash
brew install python@3.12 opus
cd /path/to/bot
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Run with `python bot.py`. On macOS the bot loads Opus from Homebrew
(`/opt/homebrew/lib` or `/usr/local/lib`); on Windows it uses the copy bundled
with discord.py.

## 3. Run

```powershell
.\.venv\Scripts\Activate.ps1
python bot.py          # or double-click ArcturusBot.exe
```

**First start** asks two things in the console window:
1. **The bot token** (input is hidden). It's stored in the system credential store
   (Windows Credential Manager / macOS Keychain) for the current user, never in the
   program folder or `.env`. Later starts don't ask again.
2. **Whether to install English** speech-to-text (about 160 MB). The Turkish model
   (about 43 MB) is always downloaded. The answer is saved in `data/settings.json`.

Models download into `models/` next to the app and are checked by SHA-256.

The console shows a short, friendly start-up (✔ lines, spinners, a progress bar for
downloads) and then **Ready!**. Details go to `bot.log`; add `--verbose` to see them in the
console too. If start-up fails in the packaged app, the window waits for Enter so the
message can be read. Colors and animation switch off when there's no terminal or
`NO_COLOR` is set.

| Start option | What it does |
|---|---|
| `--reset-token` | Forget the stored token and ask for a new one |
| `--setup` | Ask again whether to install English |
| `--self-test` | Check that the app is complete (no token or network needed), then exit |
| `--verbose` | Show the full log in the console (it's always in `bot.log`) |
| `--version` | Print the app version and exit |

For example: `ArcturusBot.exe --setup` or `python bot.py --reset-token`.
If Discord rejects the token, the bot removes it and asks for a new one on the next start.

Then join a voice channel, run `/record`, and talk for 10 seconds.

Logs go to the console and to `bot.log` next to `bot.py`. They show:
- DAVE state after connecting, when the session becomes ready, and at the end
  (protocol version, ready, privacy code)
- the first packet from each speaker
- each saved file's duration and packet count (and how many frames were silent)
- `voice_recv_dave` counters: `ok` / `fail` DAVE decrypts, `undecodable` Opus frames, etc.

**Short files are normal.** Discord sends no packets while someone is silent, so
a file contains only the time that person was talking and can be well under
10 seconds. A file whose frames are *all* silent, or many `fail` decrypts, points
to a DAVE problem; send me `bot.log`.

**The real test:** play the WAVs. The test passes only if you hear clear speech.

## 4. Speech-to-text

Models run locally on the CPU through sherpa-onnx. The bot downloads them on
start-up (Turkish always, English if you chose it). From source you can also run
`python tools/download_models.py [--lang tr|en|all]`. Files come from pinned Hugging Face
commits and every file's SHA-256 is checked:

| Language | Model | Files |
|---|---|---|
| `tr` | [ufakai/ufakzeka-kulak](https://huggingface.co/ufakai/ufakzeka-kulak) (Apache-2.0), int8 TDT | `models/kulak-tdt-int8/` |
| `en` | Whisper base.en, int8, official sherpa-onnx export ([csukuangfj/sherpa-onnx-whisper-base.en](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base.en)) | `models/whisper-base.en-int8/` |

**In Discord:**
- `/language tr` or `/language en` sets the language your speech is transcribed in (default `tr`).
  It's stored per user in `data/languages.json`. If English isn't installed on the computer
  running the bot, `/language en` says so.
- After `/record`, the bot posts each speaker's transcript, in that speaker's language.

**From the command line:**

```powershell
python tools/transcribe_file.py recordings\name_20261208-011232.wav --lang tr
```

It prints the text, the audio duration, the model load time and the processing time.
A bare file name is also looked up in `recordings/`.

**How audio is prepared** (`arcturus/stt/audio.py`, `arcturus/stt/transcriber.py`): 48 kHz stereo 16-bit → float32 →
average the two channels → `scipy.signal.resample_poly` 1:3 → 16 kHz mono.
For `tr`, the samples are then multiplied by **8**, the input gain the kulak model card
specifies for its sherpa-onnx files. Whisper gets no gain.

**Settings** (`.env`): `STT_THREADS` (CPU threads per model, default 2) and
`STT_PAD_MS` (silence added around each clip, default 0; for experiments only).

**Why sherpa-onnx is pinned to 1.13.8:** the kulak card validated its files and the
gain of 8 on 1.13.8. sherpa-onnx 2.0.0 changed the NeMo feature front end that the
gain works around ([PR 3999](https://github.com/k2-fsa/sherpa-onnx/pull/3999)), and the
model hasn't been measured on 2.0. Don't upgrade without re-checking accuracy.

**What to expect:** kulak writes numbers as words and is much weaker on casual
conversation than on read speech (normalised WER 0.38 vs 0.09 in its card).
Audio cut tightly around the speech can come out without capitals or punctuation.

## 5. Live transcription

- `/start` joins your voice channel, announces that it is being transcribed (in the
  channel where you ran it and in the voice channel's chat), and posts each sentence
  as `name: text` in the channel where `/start` was used, with mentions disabled.
- `/stop` transcribes what's still buffered, leaves, and posts a summary with the
  transcript `.txt` attached (if anything was transcribed). Without the Attach Files
  permission the summary is still posted, with a note.
- Each line is also appended to `transcripts/<voice channel>_<start time>.txt` as
  `[HH:MM:SS] name: text` (time the sentence started).
- Each person's language comes from `/language` (default `tr`).
- `/record` and `/start` can't run at the same time; the second one says why.

How sentences are cut (all settings in `.env`):

| Setting | Default | Meaning |
|---|---|---|
| `LIVE_SILENCE_MS` | 700 | End a sentence after this long with no packets from that person |
| `LIVE_MAX_CLIP_S` | 15 | Force a cut after this much continuous speech |
| `LIVE_MIN_CLIP_S` | 0.5 | Drop clips shorter than this (coughs, clicks) |
| `LIVE_SAVE_AUDIO` | 0 | Debug: `1` saves each clip as a WAV in `recordings/live/` |

Audio is **not** saved in live mode unless `LIVE_SAVE_AUDIO=1`.

If someone leaves the voice channel mid-sentence, their buffer is transcribed right
away. If the bot is disconnected or moved by someone else, the session ends as if
`/stop` was used.

Design: the voice callback only appends audio to a per-user buffer. A 100 ms timer on
the event loop ends sentences after the silence gap (Discord sends no packets during
silence, so the callback alone can't tell). Finished clips go into a queue for **one**
transcription thread; results are posted back in order. Neither the voice callback nor
the Discord event loop waits for the model. Each sentence's clip length, processing
time, queue delay and cut reason are logged in `bot.log`.

## Building the Windows app

The repo has a GitHub Actions workflow (`.github/workflows/build-windows.yml`) that
builds the app on a Windows machine. It **only runs when you start it**:
GitHub → **Actions** → **Build Windows app** → **Run workflow**, which asks for:

| Field | Meaning |
|---|---|
| **version** | e.g. `0.2.0`. Leave empty to use the version in `arcturus/__init__.py`. |
| **publish as release** | Off: build only. On: also publish a GitHub release. |

Every run: checks the version (and that it isn't released yet, if publishing), runs the
linter and tests, writes the version into the app, builds with PyInstaller
(`packaging/ArcturusBot.spec`, one-folder, no UPX), runs `ArcturusBot.exe --self-test`
and checks `ArcturusBot.exe --version`, reports the size, and uploads the app as an
**artifact** (download it from the run page; kept 7 days).

With **publish as release** on, a second job then creates tag `vX.Y.Z` and a release
named "ArcturusBot vX.Y.Z" with `ArcturusBot-windows-x64-vX.Y.Z.zip` attached and notes
generated from the commits. Releases are permanent and listed under **Releases**; in a
private repo only people with access can see them. Only this job may write to the repo.

Tip: when you release a new version, also set it in `arcturus/__init__.py` and
`pyproject.toml` (a test checks they match), so the code and the tag agree.

Models are not bundled; the app downloads them on first start. A build takes roughly
5–8 minutes of the account's Actions allowance (private repo); the release job about 1 more.

## Project layout

```
bot.py                      launcher: python bot.py (also the packaged app's entry point)
arcturus/                   the application package
  app.py                    start-up: arguments, logging, onboarding, run the client
  config.py                 every path and .env setting
  onboarding.py             first-start questions: token (credential store), English model
  selftest.py               --self-test
  storage.py, util.py, messages.py, logging_setup.py
  voice/                    joining voice, DAVE, the /record recorder
  stt/                      audio conversion, model files, the transcriber
  live/                     live mode: buffers (sink), worker thread, session
  discord_bot/              the client and the slash commands (commands/)
  vendor/voice_recv_dave/   vendored third-party code, unmodified (see below)
tools/                      download_models.py, transcribe_file.py
tests/                      pytest suite (no network, Discord, token or models needed)
packaging/                  PyInstaller build recipe (ArcturusBot.spec), stamp_version.py
docs/ARCHITECTURE.md        how the pieces fit together, threads, design decisions
.github/workflows/          manual Windows build
pyproject.toml              project metadata, ruff and pytest settings
requirements.txt            pinned runtime dependencies
requirements-dev.txt        + pytest, ruff
requirements-build.txt      PyInstaller
.env.example                template for optional settings (no token)

recordings/  models/  data/  transcripts/  bot.log     created at runtime (git-ignored)
```

Paths are resolved relative to the app folder (the repository root, or next to the
`.exe` once packaged), not the current working directory (see `arcturus/config.py`).

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest            # ~2 s; fakes stand in for Discord and the models
ruff check . && ruff format .
```

- Code style and lint rules are in `pyproject.toml`; `arcturus/vendor/` is excluded.
- Before changing pinned versions, read "Why each dependency" below.
- Behavior that tests can't cover (a real voice call) still needs a manual check:
  `/record`, `/start` and `/stop` in Discord.

Build the app locally (on the OS you're building for):

```bash
pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean packaging/ArcturusBot.spec
./dist/ArcturusBot/ArcturusBot --self-test      # ArcturusBot.exe on Windows
```

## Why each dependency

- **discord.py[voice] 2.7.1**: Discord gateway, slash commands, voice connection.
  It also runs the DAVE key exchange (via davey) and holds the session used for decryption.
- **discord-ext-voice-recv 0.5.2a179**: discord.py can't receive audio; this adds it.
  It doesn't handle DAVE on its own (it was last released before DAVE was enforced).
- **davey 0.1.7**: the DAVE protocol implementation. **Do not upgrade to 0.2.0**
  while on discord.py 2.7.1: davey 0.2.0 made `prepare_transition()` /
  `execute_transition()` mandatory, discord.py 2.7.1 never calls them, and the
  DAVE session never becomes ready (log shows `'ready': False` and nothing
  decrypts). voice-recv-dave's README recommends 0.2.0; that advice is wrong
  for this discord.py version. (The 0.1.6 decrypt bug, davey#20, was a broken
  build; 0.1.7 was rebuilt after the fix.)
- **PyNaCl 1.5.0**: voice transport encryption.
- **python-dotenv**: reads optional settings from `.env`.
- **keyring**: stores the bot token in the OS credential store.
- **sherpa-onnx 1.13.8**: runs both speech-to-text models on the CPU (ONNX Runtime).
- **numpy**: audio arrays.
- **scipy**: `resample_poly`, a proper anti-aliased 48 kHz → 16 kHz resampler.
- **arcturus/vendor/voice_recv_dave/** (vendored): decrypts received DAVE frames using discord.py's
  own session, and keeps the reader alive on bad frames.

Versions are pinned exactly because `voice_recv_dave` patches private internals of
these versions. Upgrade them only together, and re-test a recording afterwards.

## Where arcturus/vendor/voice_recv_dave/ came from

`arcturus/vendor/voice_recv_dave/` is an unmodified copy of
https://github.com/omarthailand2231/voice-recv-dave at commit
`bd6e5e956d0ce626e6f7da234890891cba3e9b87` (MIT license, kept in
`arcturus/vendor/voice_recv_dave/LICENSE`). `arcturus/vendor/voice_recv_dave/VENDORED.md` lists the commit and the
SHA-256 of each file. It's vendored instead of pip-installed so you run exactly the
reviewed code, Windows needs no git, and PyInstaller bundles it like any local module.

### Updating voice_recv_dave

1. Check whether it's still needed: if `discord-ext-voice-recv` has released DAVE
   receive support itself, the decrypt layer may be unnecessary.
2. Read the new commits in the upstream repo (it's small; review the full diff).
3. Copy the new files over the old ones:
   ```powershell
   git clone https://github.com/omarthailand2231/voice-recv-dave $env:TEMP\vrd
   git -C $env:TEMP\vrd checkout <commit>
   copy $env:TEMP\vrd\voice_recv_dave\*.py arcturus\vendor\voice_recv_dave\
   copy $env:TEMP\vrd\LICENSE arcturus\vendor\voice_recv_dave\LICENSE
   ```
4. Update the commit and hashes in `arcturus/vendor/voice_recv_dave/VENDORED.md`
   (`Get-FileHash arcturus\vendor\voice_recv_dave\* -Algorithm SHA256`).
5. Check its `pyproject.toml` for new minimum versions and update `requirements.txt` to match.
   Note: its pyproject asks for `davey>=0.2.0`; we deliberately pin 0.1.7 (see above).
6. Do a live `/record` and listen to the WAVs.
