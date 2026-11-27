"""Edge TTS as a provider: online, free, noticeably better than SAPI."""

from __future__ import annotations

from typing import Any

from ... import tts
from ..base import Clip

_ENGINE: tts.EdgeEngine | None = None


def _engine() -> tts.EdgeEngine:
    global _ENGINE
    if _ENGINE is None:
        from ..base import audio_dir

        _ENGINE = tts.EdgeEngine(audio_dir())
    return _ENGINE


def available(record: dict[str, Any]) -> bool:
    return tts.HAVE_EDGE


def voices(record: dict[str, Any]) -> list[dict[str, str]]:
    return _engine().voices()


def synth(
    record: dict[str, Any],
    text_value: str,
    *,
    voice: str | None = None,
    rate: str | None = None,
    emotion: str | None = None,
    speed: float | None = None,
    pitch: float | None = None,
    volume: float | None = None,
) -> Clip | None:
    # Edge has no emotion control; style comes from the voice itself.
    clip = _engine().synth(
        text_value,
        voice=voice,
        rate=_percent(speed, rate),
        volume=_signed_percent(volume),
        pitch=_hertz(pitch),
    )
    if clip is None:
        return None
    return Clip(clip.path, clip.duration, clip.sample_rate)


def _percent(speed: float | None, rate: str | None) -> str | None:
    """SSML wants `+10%`; the console sends a 1.1 ratio. `rate` stays the fallback."""
    if speed is None:
        return rate
    delta = round((max(0.5, min(2.0, float(speed))) - 1.0) * 100)
    return f"{delta:+d}%"


def _signed_percent(volume: float | None) -> str | None:
    if volume is None:
        return None
    return f"{round(max(-50.0, min(50.0, float(volume)))):+d}%"


def _hertz(pitch: float | None) -> str | None:
    if pitch is None:
        return None
    return f"{round(max(-50.0, min(50.0, float(pitch)))):+d}Hz"


def probe(record: dict[str, Any]) -> str:
    if not available(record):
        raise RuntimeError("没有安装 edge-tts")
    names = [item.get("name") for item in voices(record) if str(item.get("id", "")).startswith("zh-CN")]
    return f"可用，中文 {len(names)} 个音色"
