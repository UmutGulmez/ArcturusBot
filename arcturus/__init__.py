"""Arcturus: a Discord bot that records voice channels and transcribes them locally.

Package map (see docs/ARCHITECTURE.md for the full picture):

    app            start-up: arguments, logging, onboarding, run the client
    config         every path and .env setting
    onboarding     first-start questions (token in the OS credential store, English model)
    selftest       --self-test: checks that a build is complete
    storage        small JSON stores (per-user languages, settings)
    util           helpers with no Discord or audio dependencies
    messages       Discord message constants
    voice/         joining voice, DAVE, the /record recorder
    stt/           audio conversion, model files, the transcriber
    live/          live transcription: buffers, worker thread, session
    discord_bot/   the Discord client and slash commands
    vendor/        unmodified third-party code (voice_recv_dave)
"""

__version__ = "0.1.0"
