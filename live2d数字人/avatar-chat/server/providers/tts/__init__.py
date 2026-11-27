"""Speech synthesis adapters.

One module per vendor. Every module exposes `available(record)` and
`synthesize/synth(record, text, ...)`, returning a `Clip` or `None`.
"""
