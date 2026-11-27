"""Windows SAPI as a provider: offline, instant, mediocre quality.

The COM work lives in `server/tts.py` (SAPI objects belong to the thread that
made them); this module only adapts a provider record onto it.
"""

from __future__ import annotations

from typing import Any

from ... import tts
from ..base import Clip

_ENGINE: tts.SapiEngine | None = None


def _engine(record: dict[str, Any]) -> tts.SapiEngine:
    global _ENGINE
    if _ENGINE is None:
        from ..base import audio_dir

        _ENGINE = tts.SapiEngine(audio_dir(), rate=int((record.get("options") or {}).get("rate") or 0))
    return _ENGINE


def available(record: dict[str, Any]) -> bool:
    return tts.HAVE_SAPI


def voices(record: dict[str, Any]) -> list[dict[str, str]]:
    return tts.list_sapi_voices()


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
    clip = _engine(record).synth(
        text_value,
        voice=voice,
        rate=_rate_step(speed, rate),
        volume=None if volume is None else int(max(0, min(100, round(float(volume))))),
    )
    if clip is None:
        return None
    return Clip(clip.path, clip.duration, clip.sample_rate)


def _rate_step(speed: float | None, rate: str | None) -> int | None:
    """SAPI takes a -10..10 dial, not a ratio or a percentage."""
    if speed is not None:
        return int(max(-10, min(10, round(float(speed)))))
    if rate in (None, ""):
        return None
    try:
        return int(max(-10, min(10, round(float(str(rate).replace("%", "").replace("+", ""))))))
    except (TypeError, ValueError):
        return None


def probe(record: dict[str, Any]) -> str:
    if not available(record):
        raise RuntimeError("这台机器没有 SAPI（需要 Windows + pywin32）")
    names = [item.get("name") for item in voices(record)]
    return f"可用，{len(names)} 个语音" + (f"：{names[0]}" if names else "")
