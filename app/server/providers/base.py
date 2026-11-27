"""Types every adapter shares.

Adapters must not leak vendor shapes upward. Whatever a service returns becomes
an `AsrResult`; whatever it fails with becomes a `ProviderError` whose message
is already fit to show an operator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ProviderError(RuntimeError):
    """A provider failed in a way worth telling the operator about."""


@dataclass
class AsrResult:
    text: str = ""
    # Language the service detected or was told, when it reports one.
    language: str | None = None
    # Seconds of audio processed, when the service reports it.
    duration: float | None = None
    # Per-sentence results when the service returns them (speaker diarization).
    sentences: list[dict] = field(default_factory=list)
    provider: str = ""
    elapsed: float = 0.0
    raw: dict | None = None


@dataclass
class Clip:
    path: Path
    duration: float
    sample_rate: int


# Where synthesised clips are cached. Set once by the app at startup so adapters
# do not have to import `app` (which imports this package).
AUDIO_DIR: Path | None = None


def configure(audio_dir: Path) -> None:
    global AUDIO_DIR
    AUDIO_DIR = Path(audio_dir)


def audio_dir() -> Path:
    if AUDIO_DIR is None:
        raise RuntimeError("providers.configure() 还没调用")
    return AUDIO_DIR


def option(record: dict, key: str, default: str = "") -> str:
    """Read a vendor-specific field from either the record or its `options`.

    The console renders every vendor field as a flat form input, but only the
    common ones (baseUrl / apiKey / model) have a column. Vendor extras such as
    AppID and GroupId land in `options` on save; a hand-written config may put
    them at the top level. Both must work, so every adapter goes through here.
    """
    value = record.get(key)
    if value in (None, ""):
        value = (record.get("options") or {}).get(key)
    text_value = str(value).strip() if value is not None else ""
    return text_value or default


@dataclass
class Param:
    """One knob the console may offer, in the unit this vendor really takes.

    `unit` is not decoration: it decides who applies the value. A vendor that
    accepts `ratio` / `semitone` / `db` natively gets it in the request; anything
    it cannot do is left to the dataset's ffmpeg pass, so a clip is never
    speed-shifted twice.
    """

    key: str
    label: str
    unit: str
    min: float
    max: float
    step: float
    default: float
    hint: str = ""
    options: list[list[str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "unit": self.unit,
            "min": self.min,
            "max": self.max,
            "step": self.step,
            "default": self.default,
            "hint": self.hint,
            "options": self.options,
        }

    def clamp(self, value: Any) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return self.default
        return max(self.min, min(self.max, number))


@dataclass
class TestSchema:
    """What a vendor's test panel looks like.

    The console renders straight from this, so adding a vendor never means
    touching a view: declare the knobs it actually honours and the panel follows.
    """

    params: list[Param] = field(default_factory=list)
    voices: bool = False
    language: bool = False
    hotwords: bool = False
    context: bool = False
    chat: bool = False
    hint: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "params": [item.as_dict() for item in self.params],
            "voices": self.voices,
            "language": self.language,
            "hotwords": self.hotwords,
            "context": self.context,
            "chat": self.chat,
            "hint": self.hint,
        }

    def param(self, key: str) -> Param | None:
        return next((item for item in self.params if item.key == key), None)

    def handles(self, key: str) -> bool:
        """Whether this vendor applies `key` itself, in its own request."""
        item = self.param(key)
        return item is not None and item.unit not in ("", "none")
