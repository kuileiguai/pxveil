"""Shared fixtures: a real WAV generator, so tests exercise ffmpeg for real."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest

from wake_trainer.jobs import Job


def write_wav(path: Path, seconds: float = 1.0, rate: int = 16000, tone: float = 440.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * tone * index / rate)))
        for index in range(int(seconds * rate))
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return path


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    return tmp_path / "work"


@pytest.fixture
def job(workdir: Path) -> Job:
    return Job.create(workdir, {"wake_word": "你好小哈", "audio": "unused.zip"})


@pytest.fixture
def wav(tmp_path: Path):
    def factory(name: str, seconds: float = 1.0, tone: float = 440.0) -> Path:
        return write_wav(tmp_path / name, seconds=seconds, tone=tone)

    return factory