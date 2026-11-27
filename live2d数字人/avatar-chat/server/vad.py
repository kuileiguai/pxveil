"""A1 端点检测：silero VAD，本地常驻，CPU 实时。

Roadmap A1。判断「用户开始说了」和「用户说完了」，让对话不像对讲机。
浏览器只负责采集 PCM，断句在这里做——这样将来换成原生采集进程（桌宠壳、
终端麦克风阵列）时，同一套逻辑不用重写。

模型是 2MB 的 silero ONNX，通过 sherpa-onnx 运行，不依赖 torch。
模型缺失时 `available()` 为假，按住说话仍然可用（那条路径不需要 VAD）。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
# silero 在 16k 下按 512 样点（32ms）一帧判定。
WINDOW = 512

_MODEL_LOCK = threading.Lock()
_MODEL_ERROR = ""


def model_path() -> Path:
    # var/models next to var/audio; resolved from the package so this works
    # before the app has configured the provider layer (admin probes, tests).
    return Path(__file__).resolve().parent.parent / "var" / "models" / "silero_vad.onnx"


def available() -> bool:
    return model_path().is_file()


def _load(threshold: float) -> Any:
    """A fresh model for one stream. ~10ms after the first load; the ONNX
    weights are memory-mapped by the runtime, so this is cheap."""
    global _MODEL_ERROR
    key = round(float(threshold), 3)
    with _MODEL_LOCK:
        try:
            import sherpa_onnx

            config = sherpa_onnx.VadModelConfig()
            config.silero_vad.model = str(model_path())
            config.silero_vad.threshold = key
            config.sample_rate = SAMPLE_RATE
            config.num_threads = 1
            config.provider = "cpu"
            return sherpa_onnx.VadModel.create(config)
        except Exception as error:  # missing model, missing wheel, bad file
            _MODEL_ERROR = str(error)
            return None


def error() -> str:
    return _MODEL_ERROR


@dataclass
class Segment:
    """One finished utterance, as 16-bit mono PCM."""

    pcm: bytes
    speech_ms: int
    forced: bool = False  # hit the length cap rather than a natural pause


@dataclass
class Segmenter:
    """Streaming speech/silence state machine over VAD frames.

    Hysteresis on both edges: a few noisy frames must not open a segment, and a
    breath mid-sentence must not close one. `preroll_ms` of audio is kept before
    the trigger so the first syllable is not clipped.
    """

    threshold: float = 0.5
    min_speech_ms: int = 200
    min_silence_ms: int = 600
    max_speech_ms: int = 15000
    preroll_ms: int = 300
    sample_rate: int = SAMPLE_RATE

    _model: Any = field(default=None, init=False, repr=False)
    _pending: bytearray = field(default_factory=bytearray, init=False)
    _preroll: bytearray = field(default_factory=bytearray, init=False)
    _body: bytearray = field(default_factory=bytearray, init=False)
    _speech_frames: int = 0
    _silence_frames: int = 0
    _in_speech: bool = False
    _frame_ms: float = field(default=0.0, init=False)
    _level: float = 0.0

    def __post_init__(self) -> None:
        self._model = _load(self.threshold)
        self._frame_ms = WINDOW / self.sample_rate * 1000.0

    @property
    def ready(self) -> bool:
        return self._model is not None

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    @property
    def level(self) -> float:
        """Last frame's peak, 0..1 — the page draws a mic meter from it."""
        return self._level

    def reset(self) -> None:
        self._pending.clear()
        self._preroll.clear()
        self._body.clear()
        self._speech_frames = 0
        self._silence_frames = 0
        self._in_speech = False
        if self._model is not None:
            self._model.reset()

    def accept(self, pcm: bytes) -> list[dict[str, Any]]:
        """Feed 16-bit mono PCM. Returns `start` / `end` events in order."""
        if self._model is None:
            return []
        import numpy as np

        self._pending.extend(pcm)
        events: list[dict[str, Any]] = []
        window_bytes = WINDOW * 2
        speech_needed = max(1, round(self.min_speech_ms / self._frame_ms))
        silence_needed = max(1, round(self.min_silence_ms / self._frame_ms))
        max_bytes = int(self.max_speech_ms / 1000 * self.sample_rate) * 2
        preroll_bytes = int(self.preroll_ms / 1000 * self.sample_rate) * 2

        while len(self._pending) >= window_bytes:
            chunk = bytes(self._pending[:window_bytes])
            del self._pending[:window_bytes]
            samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
            self._level = float(np.max(np.abs(samples))) if samples.size else 0.0
            speaking = bool(self._model.is_speech(samples))

            if not self._in_speech:
                self._preroll.extend(chunk)
                if len(self._preroll) > preroll_bytes:
                    del self._preroll[: len(self._preroll) - preroll_bytes]
                self._speech_frames = self._speech_frames + 1 if speaking else 0
                if self._speech_frames >= speech_needed:
                    self._in_speech = True
                    self._silence_frames = 0
                    # The trigger fired a few frames late; the pre-roll carries
                    # the onset that those frames already contained.
                    self._body = bytearray(self._preroll)
                    self._preroll.clear()
                    events.append({"kind": "start", "ms": self.speech_ms})
                continue

            self._body.extend(chunk)
            self._silence_frames = 0 if speaking else self._silence_frames + 1
            if self._silence_frames >= silence_needed:
                events.append(self._close(forced=False))
            elif len(self._body) >= max_bytes:
                events.append(self._close(forced=True))
        return events

    def flush(self) -> Segment | None:
        """End the segment now — push-to-talk release, or the user hit stop."""
        if not self._in_speech or not self._body:
            self.reset()
            return None
        segment = Segment(bytes(self._body), self.speech_ms)
        self.reset()
        return segment

    def _close(self, forced: bool) -> dict[str, Any]:
        segment = Segment(bytes(self._body), self.speech_ms, forced)
        self._body = bytearray()
        self._preroll.clear()
        self._speech_frames = 0
        self._silence_frames = 0
        self._in_speech = False
        return {"kind": "end", "segment": segment}

    @property
    def speech_ms(self) -> int:
        return int(len(self._body) / 2 / self.sample_rate * 1000)


__all__ = ["Segmenter", "Segment", "available", "error", "model_path", "SAMPLE_RATE", "WINDOW"]