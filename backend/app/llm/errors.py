"""Typed failures an LLM client raises instead of returning error prose.

A client that returns "Error generating response." on failure hands its
caller a string that reads like a reply: TTS speaks it, chat shows it and an
eval scores it. Raising one of these lets each caller choose its own fallback.

`ModelTimeout` is also a `TimeoutError`, so a caller that already handles a
timeout keeps doing so.
"""


class ModelError(Exception):
    """The model did not produce a reply."""


class ModelUnavailable(ModelError):
    """The model could not be reached, or it exited with an error."""


class ModelTimeout(ModelError, TimeoutError):
    """The model did not finish before the client's deadline."""
