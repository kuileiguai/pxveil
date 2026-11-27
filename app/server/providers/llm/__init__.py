"""Large language model adapters.

One module per vendor. Every module exposes `available(record)` and
`stream(record, messages, ...)`, yielding text pieces as they arrive.
"""
