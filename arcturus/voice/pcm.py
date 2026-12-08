"""The PCM format voice_recv hands us, straight from discord.py's Opus decoder:
48 kHz, 2 channels, 16-bit, in 20 ms frames."""

from discord.opus import Decoder as OpusDecoder

CHANNELS = OpusDecoder.CHANNELS
SAMPLE_WIDTH = OpusDecoder.SAMPLE_SIZE // OpusDecoder.CHANNELS  # bytes per sample
SAMPLE_RATE = OpusDecoder.SAMPLING_RATE
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH
FRAME_BYTES = OpusDecoder.FRAME_SIZE  # one 20 ms frame
