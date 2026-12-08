"""Live transcription (/start, /stop).

Threads involved:
- voice_recv's packet-router thread calls LiveSink.write() for every 20 ms frame.
  It only appends bytes under a short lock; nothing slow happens there.
- The asyncio event loop runs a 100 ms "segmenter" task that ends sentences after
  LIVE_SILENCE_MS without packets (Discord sends nothing during silence, so the
  voice callback alone can't notice a sentence ended), and a poster task that
  sends finished lines to Discord in order.
- One TranscriptionWorker thread takes clips from a queue.Queue and runs the
  model, so neither the voice callback nor the event loop ever waits for it.

Modules: clip (data passed between threads), sink, worker, session.
"""

from arcturus.live.session import LiveSession
from arcturus.live.worker import TranscriptionWorker

__all__ = ["LiveSession", "TranscriptionWorker"]
