# Architecture

How the bot is put together, and why. For setup and usage, see the README.

## Layers

```
bot.py ─► arcturus.app            start-up: args, logging, onboarding, run the client
            │
            ├─ onboarding          token (OS credential store), English choice, model download
            ├─ config              paths + .env settings (Settings, SttSettings, LiveSettings)
            │
            └─ discord_bot         Discord-facing layer
                 ├─ client         ArcturusBot: shared state, voice-state events, end_live()
                 ├─ speech         optional STT glue (/record transcripts, model preload)
                 └─ commands/      record, language, live (/start, /stop)
                        │
          ┌─────────────┼──────────────┐
          ▼             ▼              ▼
        voice/        live/          stt/
        connection    sink           audio        (pure: PCM → 16 kHz mono float32)
        recorder      worker         models       (manifest, download, SHA-256)
        pcm           session        transcriber  (sherpa-onnx, kulak gain 8, Whisper)
          │
          ▼
        vendor/voice_recv_dave   (unmodified third-party: DAVE decrypt for voice_recv)
```

Lower layers never import upper ones: `stt/` knows nothing about Discord, `live/` receives
its transcribe function and output folders as parameters, and only `discord_bot/` touches
slash commands. That is what lets `tests/` exercise almost everything with fakes.

## Threads in live mode

| Thread | Runs | Must never |
|---|---|---|
| voice_recv packet router | `LiveSink.write()` for each 20 ms frame: append to the user's buffer | block (it's in the audio path) |
| asyncio event loop | Discord, the 100 ms silence timer (`flush_idle`), posting lines in order | wait for the model |
| `stt-worker` (one) | `transcribe()` for each queued clip, transcript file writes | — |

Hand-offs: sink → `LiveSession.submit()` → `queue.Queue` → worker → `handle_result()` →
`loop.call_soon_threadsafe()` → poster task → `channel.send()`.

Discord sends no packets during silence, so the voice callback alone can't tell that a
sentence ended; the timer on the event loop does. The 15 s cut happens in the callback,
as soon as the buffer is full.

## Decisions worth knowing before changing things

- **Pinned versions.** `vendor/voice_recv_dave` patches private internals of
  discord-ext-voice-recv 0.5.2a179 and discord.py 2.7.1. davey must stay 0.1.x: davey 0.2.0
  needs `prepare_transition()`/`execute_transition()`, which discord.py 2.7.1 never calls, so
  the DAVE session never becomes ready. sherpa-onnx stays 1.13.8: the kulak model card
  validated gain 8 there, and 2.0 changed the NeMo feature front end the gain compensates for.
- **Gain 8 is Turkish-only** (`stt/transcriber.py`), per the kulak model card. Whisper gets none.
- **No digital-silence padding** by default (`STT_PAD_MS=0`): with sherpa-onnx 1.13.8, all-zero
  frames are the very-quiet input its front end handles worst.
- **One voice activity at a time.** `/record` and `/start` share `ArcturusBot.voice_lock`;
  voice_recv allows one listener per connection anyway.
- **The token never touches the program folder.** It lives in the OS credential store under
  service `ArcturusBot`; `.env` holds only optional settings.
- **Models are downloaded, not bundled.** Pinned Hugging Face commits, SHA-256 checked
  (`stt/models.py`). Keeps the packaged app small and lets English be optional.
- **STT is an optional feature at import time.** If sherpa-onnx/numpy/scipy fail to import,
  `/record` still works (`discord_bot/speech.py`).
- **Paths are app-folder relative** (`config.py`), so the packaged app works from any folder.

## Tests

`python -m pytest` runs in about two seconds with no network, Discord, token or models:
fakes stand in for the voice client, channels, keyring and the recognizer. What tests can't
cover is a real voice call (DAVE handshake, real packets); check `/record`, `/start` and
`/stop` in Discord after changes to `voice/`, `live/` or the pinned versions.
