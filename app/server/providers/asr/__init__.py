"""Speech recognition adapters.

One module per vendor. Every module exposes the same four functions the
registry calls: `available(record)`, `transcribe(record, audio_path, ...)`,
plus the vendor metadata declared in `providers.VENDORS`.
"""
